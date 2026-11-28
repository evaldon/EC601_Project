"""
feeder_tools.py - The tool layer
================================

These are the functions in the "Tool layer" box of the project block diagram.
Three things use them:

    sprint2_brute_force.py / sprint3_mitigations.py   ground-truth studies
    demo_violation_check.py                           the live demo
    the AI agent                                      will call these as its tools

What's new in Sprint 3
----------------------
  * Works on more than one feeder. Every study function takes feeder="ieee13"
    (the default, so Sprint 2 scripts run unchanged) or feeder="ieee123".
  * Four mitigations, i.e. ways to fit more solar without rebuilding the grid:
        fixed_pf      inverter runs at 0.95 power factor, absorbing reactive power
        volt_var      inverter absorbs/injects reactive power based on voltage
                      (IEEE 1547-2018 Category B default curve)
        export_limit  inverter output capped at 70% of the panels' rating
        storage       a battery at the PV site charges from the solar
    run_pv_case() and find_hosting_capacity() take mitigation="..." to apply one.
  * get_der_output() reports what the PV and battery are actually doing,
    so we can confirm each mitigation behaves as intended.

Design rules (they matter later, when the agent calls these):
  * Each function does one job and returns plain Python data, never just prints.
  * Bad input raises a clear error message instead of failing silently.
  * Results are summarized ("these are the violations"), not raw.

Function overview
-----------------
load_feeder(load_mult, lock_ieee_taps, feeder)   build a feeder in OpenDSS
solve()                                          run the power flow
get_node_voltages()                              voltage at every node (pu)
get_element_loadings()                           current in every line/transformer (% of rating)
get_feeder_summary()                             size of the loaded feeder (buses, loads, kW)
get_feeder_edges()                               which buses connect (for maps)
list_pv_buses()                                  buses where PV can be studied
get_bus_info(bus)                                phases and voltage level at a bus
add_pv(bus, kw, pf, pct_pmpp)                    connect a PV system
add_volt_var()                                   give the PV a volt-VAR controller
add_storage(bus, kw, hours)                      connect a charging battery
get_der_output()                                 PV / battery kW and kvar
check_limits()                                   voltage + thermal check, list of violations
run_pv_case(bus, kw, load_mult, mitigation, feeder)      one complete study case
find_hosting_capacity(bus, ..., mitigation, feeder)      largest PV with no violation
validate_against_ieee(feeder)                    compare with IEEE's published voltages
"""

import math
from pathlib import Path

import opendssdirect as dss
import pandas as pd

import ieee13_data
import ieee123_data

# =============================================================================
# SECTION 1 - Limits and study settings
# -----------------------------------------------------------------------------
# V_MIN_PU / V_MAX_PU: ANSI C84.1 Range A, the normal acceptable voltage range.
# THERMAL_LIMIT_PCT:   current may not exceed 100% of an element's normal rating.
# STUDY_LOAD_MULT:     hosting-capacity studies run at 25% of peak load, because
#                      overvoltage from solar is worst on a sunny, low-demand day.
# INVERTER_KVA_RATIO:  inverters are sized 10% above the panel rating (common
#                      practice). The extra 10% is what lets an inverter absorb
#                      reactive power without cutting back its real power.
# =============================================================================
V_MIN_PU = 0.95
V_MAX_PU = 1.05
THERMAL_LIMIT_PCT = 100.0
STUDY_LOAD_MULT = 0.25
INVERTER_KVA_RATIO = 1.1


# =============================================================================
# SECTION 2 - Mitigation settings
# -----------------------------------------------------------------------------
# Listed in rough order of cost to the solar owner: the first two only change
# inverter settings (nearly free), export limiting throws away some solar
# energy, and a battery is a major purchase.
#
# Why reactive power fixes overvoltage: on a distribution line, voltage rise
# is roughly  dV ~ (P*R + Q*X) / V. Solar pushes P out, which raises voltage.
# If the inverter also ABSORBS reactive power (Q negative), the Q*X term pulls
# voltage back down. The catch: absorbing Q adds current, so it does nothing
# for (or slightly worsens) a THERMAL limit.
# =============================================================================
MITIGATIONS = {
    "none": "No mitigation (unity power factor)",
    "fixed_pf": "Fixed power factor 0.95, absorbing reactive power",
    "volt_var": "Volt-VAR, IEEE 1547-2018 Category B default curve",
    "export_limit": "Output capped at 70% of PV rating",
    "storage": "Battery at PV site, charging at 50% of PV rating (4-hour)",
}

FIXED_PF = 0.95                 # absorbing ("negative" pf in OpenDSS)

# IEEE 1547-2018 Category B default volt-VAR curve.
# x = voltage (pu), y = reactive power as a fraction of the inverter's kVA.
# Positive y = inject (raises voltage), negative y = absorb (lowers voltage).
# Between 0.98 and 1.02 pu the inverter does nothing (the "deadband").
VOLT_VAR_CURVE = {"v_pu": [0.92, 0.98, 1.02, 1.08],
                  "q_frac": [0.44, 0.00, 0.00, -0.44]}

EXPORT_LIMIT_PCT = 70           # inverter output cap, % of panel rating
STORAGE_FRACTION = 0.5          # battery power = 50% of PV rating
STORAGE_HOURS = 4               # battery energy = 4 hours at full power


# =============================================================================
# SECTION 3 - The feeders we can study
# -----------------------------------------------------------------------------
# Each feeder is described by the same set of fields, so every function below
# works on either one. To add a feeder later (e.g. the IEEE 34-node), write a
# data module and add an entry here.
#
#   compile           how to load the model into OpenDSS
#   setup             OpenDSS commands to run after loading
#   line_ratings      amps by line name (13-node)
#   linecode_ratings  amps by line configuration (123-node)
#   switch_rating     amps for any switch not rated by name
#   ieee_taps         IEEE's published regulator taps, for validation
#   non_pv_buses      substation, regulator, and dummy buses
#   reference_pu      IEEE published voltages (13-node only)
# =============================================================================
_IEEE13_FILE = Path(__file__).resolve().parent / "IEEE13Nodeckt.dss"


def _compile_ieee13():
    _IEEE13_FILE.write_text(ieee13_data.IEEE13_DSS)
    dss.Text.Command(f'Compile "{_IEEE13_FILE}"')


def _compile_ieee123():
    dss.Text.Command(f'Compile "{ieee123_data.MASTER_FILE}"')


FEEDERS = {
    "ieee13": {
        "compile": _compile_ieee13,
        "setup": ["Set MaxControlIter=100"],
        "line_ratings": ieee13_data.LINE_RATINGS_A,
        "linecode_ratings": {},
        "switch_rating": None,
        "ieee_taps": ieee13_data.IEEE_REFERENCE_TAPS,
        "non_pv_buses": {"sourcebus", "650", "rg60", "670"},
        "reference_pu": ieee13_data.IEEE_REFERENCE_PU,
    },
    "ieee123": {
        "compile": _compile_ieee123,
        "setup": ieee123_data.SETUP_COMMANDS,
        "line_ratings": {},
        "linecode_ratings": ieee123_data.LINECODE_RATINGS_A,
        "switch_rating": ieee123_data.SWITCH_RATING_A,
        "ieee_taps": ieee123_data.IEEE_TAPS,
        "non_pv_buses": ieee123_data.NON_PV_BUSES,
        "reference_pu": None,
    },
}

_active = {"feeder": "ieee13"}      # which feeder is loaded in OpenDSS right now


def _feeder_config(feeder):
    if feeder not in FEEDERS:
        raise ValueError(f"Unknown feeder '{feeder}'. Choose from: {', '.join(FEEDERS)}")
    return FEEDERS[feeder]


# =============================================================================
# SECTION 4 - Building and solving a feeder
# =============================================================================
def load_feeder(load_mult=1.0, lock_ieee_taps=False, feeder="ieee13"):
    """Build a fresh copy of a feeder in OpenDSS.

    load_mult       scales every load (1.0 = IEEE peak case, 0.25 = 25% of peak)
    lock_ieee_taps  True fixes the regulators at IEEE's published taps and turns
                    their automatic control off. Only for validation; studies
                    leave the regulators working, as in real operation.
    feeder          "ieee13" or "ieee123"

    Every call starts from scratch, so one study can't leak into the next
    (no leftover PV, battery, or regulator taps).
    """
    cfg = _feeder_config(feeder)
    cfg["compile"]()
    for cmd in cfg["setup"]:
        dss.Text.Command(cmd)
    dss.Text.Command(f"Set LoadMult={load_mult}")
    _apply_line_ratings(cfg)

    if lock_ieee_taps:
        for reg, tap in cfg["ieee_taps"].items():
            ratio = 1 + 0.00625 * tap          # each tap step = 0.625%
            dss.Text.Command(f"Transformer.{reg}.Taps=[1.0 {ratio}]")
        dss.Text.Command("Set ControlMode=OFF")
    _active["feeder"] = feeder


def _is_switch():
    """True if the active line is a switch (works on older OpenDSSDirect.py too)."""
    try:
        return bool(dss.Lines.IsSwitch())
    except AttributeError:
        return dss.Lines.Name().lower().startswith("sw")


def _apply_line_ratings(cfg):
    """Give every line its real thermal rating instead of OpenDSS's 400 A default.

    Priority: a rating by line name, then the switch rating, then the rating
    of the line's configuration (line code).
    """
    i = dss.Lines.First()
    while i > 0:
        name = dss.Lines.Name().lower()
        amps = cfg["line_ratings"].get(name)
        if amps is None and _is_switch():
            amps = cfg["switch_rating"]
        if amps is None:
            amps = cfg["linecode_ratings"].get(dss.Lines.LineCode().lower())
        if amps:
            dss.Lines.NormAmps(amps)
        i = dss.Lines.Next()


def solve():
    """Run the power flow. Returns True if OpenDSS found a converged solution.

    If the regulators or inverter controls cannot settle, OpenDSS may raise an
    error instead of reporting non-convergence; both count as "did not converge".
    """
    try:
        dss.Solution.Solve()
    except Exception:
        return False
    return bool(dss.Solution.Converged())


# =============================================================================
# SECTION 5 - Reading results
# =============================================================================
def get_node_voltages():
    """Per-unit voltage at every node: DataFrame with columns bus, phase, v_pu.

    A "node" is one phase at one bus, e.g. bus 671 phase B. Nodes with no
    voltage base (the dummy "_open" buses, which are disconnected) are skipped.
    """
    rows = []
    for name, v in zip(dss.Circuit.AllNodeNames(), dss.Circuit.AllBusMagPu()):
        bus, phase = name.lower().split(".")
        if bus == "sourcebus" or bus.endswith("_open"):
            continue
        rows.append({"bus": bus, "phase": int(phase), "v_pu": v})
    return pd.DataFrame(rows)


def get_element_loadings():
    """Current in every line and transformer as a % of its normal rating.

    Returns a DataFrame: element, kind ("line"/"transformer"), amps, rating_a,
    loading_pct. Uses the highest phase current at the element's first terminal.
    """
    rows = []
    i = dss.PDElements.First()
    while i > 0:
        full_name = dss.PDElements.Name().lower()          # e.g. "line.650632"
        kind, name = full_name.split(".", 1)
        if kind in ("line", "transformer"):
            n_phases = dss.CktElement.NumPhases()
            mags = dss.CktElement.CurrentsMagAng()[0:2 * n_phases:2]
            rating = dss.CktElement.NormalAmps()
            amps = max(mags) if mags else 0.0
            rows.append({
                "element": name,
                "kind": kind,
                "amps": amps,
                "rating_a": rating,
                "loading_pct": 100 * amps / rating if rating > 0 else 0.0,
            })
        i = dss.PDElements.Next()
    return pd.DataFrame(rows)


def get_feeder_summary():
    """Size of the loaded feeder: name, buses, PV buses, loads, nominal load kW/kvar.

    Load kW is the nominal (peak) value from the model, before LoadMult.
    """
    kw = kvar = 0.0
    n_loads = 0
    i = dss.Loads.First()
    while i > 0:
        kw += dss.Loads.kW()
        kvar += dss.Loads.kvar()
        n_loads += 1
        i = dss.Loads.Next()
    return {"feeder": _active["feeder"], "buses": len(dss.Circuit.AllBusNames()),
            "pv_buses": len(list_pv_buses()), "loads": n_loads,
            "peak_load_kw": kw, "peak_load_kvar": kvar}


def get_feeder_edges():
    """Every line/transformer as (from_bus, to_bus, kind). Used to draw feeder maps."""
    edges = []
    i = dss.PDElements.First()
    while i > 0:
        kind = dss.PDElements.Name().lower().split(".")[0]
        if kind in ("line", "transformer"):
            buses = [b.split(".")[0].lower() for b in dss.CktElement.BusNames()]
            if len(buses) >= 2 and buses[0] != buses[1]:
                edges.append((buses[0], buses[1], kind))
        i = dss.PDElements.Next()
    return edges


# =============================================================================
# SECTION 6 - Adding solar, batteries, and inverter controls
# =============================================================================
def list_pv_buses():
    """All buses where a PV system can be studied on the loaded feeder."""
    skip = FEEDERS[_active["feeder"]]["non_pv_buses"]
    return [b for b in (n.lower() for n in dss.Circuit.AllBusNames()) if b not in skip]


def get_bus_info(bus):
    """Phases present at a bus and its voltage level.

    Returns {"bus", "phases" (e.g. [1, 2, 3] or [3]), "kv_ln" (line-to-neutral kV)}.
    Raises ValueError for a bus that doesn't exist on the loaded feeder.
    """
    bus = str(bus).lower()
    if bus not in (b.lower() for b in dss.Circuit.AllBusNames()):
        valid = list_pv_buses()
        shown = ", ".join(valid[:15]) + (" ..." if len(valid) > 15 else "")
        raise ValueError(f"Bus '{bus}' not found on feeder {_active['feeder']}. "
                         f"Valid PV buses include: {shown}")
    dss.Circuit.SetActiveBus(bus)
    return {"bus": bus, "phases": sorted(dss.Bus.Nodes()), "kv_ln": dss.Bus.kVBase()}


def _connection(bus):
    """OpenDSS connection details for a device at `bus`: (phases, bus1, kV).

    The device connects to every phase present at the bus. OpenDSS wants
    line-to-line kV for 2- and 3-phase devices, line-to-neutral for 1-phase.
    """
    info = get_bus_info(bus)
    n = len(info["phases"])
    kv = info["kv_ln"] if n == 1 else info["kv_ln"] * math.sqrt(3)
    nodes = ".".join(str(p) for p in info["phases"])
    return n, f"{info['bus']}.{nodes}", kv


def add_pv(bus, kw, name="pv1", pf=1.0, pct_pmpp=100):
    """Connect a PV system with panels rated `kw`, in full sun, at `bus`.

    pf        power factor. 1.0 = real power only. Negative = absorb reactive
              power (OpenDSS's sign convention), e.g. -0.95.
    pct_pmpp  cap on output as % of panel rating (export limiting). 100 = no cap.

    The inverter is rated INVERTER_KVA_RATIO x kw so it has room for reactive
    power. WattPriority=yes means that if the inverter ever runs out of room,
    it gives up reactive power, never real power.
    """
    if kw <= 0:
        raise ValueError(f"PV size must be positive, got {kw} kW")
    n, bus1, kv = _connection(bus)
    dss.Text.Command(
        f"New PVSystem.{name} phases={n} bus1={bus1} kV={kv:.4f} "
        f"kVA={kw * INVERTER_KVA_RATIO:.1f} Pmpp={kw} irradiance=1 pf={pf} "
        f"%Pmpp={pct_pmpp} %cutin=0.1 %cutout=0.1 WattPriority=yes"
    )


def add_volt_var(curve=VOLT_VAR_CURVE):
    """Put every PV system on the volt-VAR curve (IEEE 1547-2018 Category B by default).

    Two OpenDSS objects:
      XYcurve     the curve itself (voltage in, reactive power out)
      InvControl  the controller that reads each inverter's voltage and sets
                  its reactive power from the curve. It is solved iteratively,
                  inside the same power flow as the regulators.
    RefReactivePower=VARMAX means the curve's y-values are fractions of the
    inverter's maximum kvar, which OpenDSS sets equal to its kVA rating.
    """
    xs = " ".join(str(x) for x in curve["v_pu"])
    ys = " ".join(str(y) for y in curve["q_frac"])
    dss.Text.Command(f"New XYcurve.vv_curve npts={len(curve['v_pu'])} "
                     f"Xarray=[{xs}] Yarray=[{ys}]")
    dss.Text.Command("New InvControl.vv mode=VOLTVAR voltage_curvex_ref=rated "
                     "vvc_curve1=vv_curve RefReactivePower=VARMAX")


def add_storage(bus, kw, hours=STORAGE_HOURS, name="bess1"):
    """Connect a battery at `bus` that is charging at its full `kw` rating.

    In a single snapshot study, the battery is caught mid-charge: it soaks up
    `kw` of the solar output, so less power flows back up the feeder.
    %stored=50 means it is half full, so it has room to keep charging.
    """
    if kw <= 0:
        raise ValueError(f"Battery size must be positive, got {kw} kW")
    n, bus1, kv = _connection(bus)
    dss.Text.Command(
        f"New Storage.{name} phases={n} bus1={bus1} kV={kv:.4f} "
        f"kWrated={kw:.1f} kVA={kw:.1f} kWhrated={kw * hours:.1f} "
        f"%stored=50 %reserve=20 DispMode=EXTERNAL State=CHARGING %Charge=100"
    )


def add_pv_with_mitigation(bus, kw, mitigation="none"):
    """Connect `kw` of PV at `bus` with one of the MITIGATIONS applied."""
    if mitigation not in MITIGATIONS:
        raise ValueError(f"Unknown mitigation '{mitigation}'. "
                         f"Choose from: {', '.join(MITIGATIONS)}")
    if mitigation == "fixed_pf":
        add_pv(bus, kw, pf=-FIXED_PF)
    elif mitigation == "export_limit":
        add_pv(bus, kw, pct_pmpp=EXPORT_LIMIT_PCT)
    else:
        add_pv(bus, kw)
    if mitigation == "volt_var":
        add_volt_var()
    if mitigation == "storage":
        add_storage(bus, STORAGE_FRACTION * kw)


def get_der_output():
    """What the PV systems and batteries are doing in the solved case.

    Returns {"pv_kw_out", "pv_kvar", "storage_kw"} with an INJECTION-positive
    sign convention: pv_kw_out > 0 is solar being produced, pv_kvar < 0 is the
    inverter absorbing reactive power, storage_kw < 0 is the battery charging.
    (OpenDSS reports power flowing INTO a device, so the signs are flipped here.)
    "pv_kw_out" is what the PV actually produces; "pv_kw" elsewhere is the
    panel rating we asked for. With export limiting they differ.
    """
    out = {"pv_kw_out": 0.0, "pv_kvar": 0.0, "storage_kw": 0.0}
    for el in dss.Circuit.AllElementNames():
        kind = el.lower().split(".")[0]
        if kind not in ("pvsystem", "storage"):
            continue
        dss.Circuit.SetActiveElement(el)
        p = dss.CktElement.Powers()
        kw, kvar = -sum(p[0::2]), -sum(p[1::2])
        if kind == "pvsystem":
            out["pv_kw_out"] += kw
            out["pv_kvar"] += kvar
        else:
            out["storage_kw"] += kw
    return out


# =============================================================================
# SECTION 7 - Checking limits
# =============================================================================
def check_limits(converged=True):
    """Check the solved feeder against voltage and thermal limits.

    Returns a dict:
        ok             True if no violations at all
        voltage_ok     True if every node is within 0.95-1.05 pu
        thermal_ok     True if every line/transformer is at or below 100%
        max_v_pu, max_v_node, min_v_pu, min_v_node
        max_loading_pct, max_loading_element
        violations     list of {type, element, value, limit}, worst first
                       type is "overvoltage", "undervoltage", "thermal",
                       or "non-convergence"
    """
    if not converged:
        return {"ok": False, "voltage_ok": False, "thermal_ok": False,
                "violations": [{"type": "non-convergence", "element": "feeder",
                                "value": None, "limit": None}]}

    v = get_node_voltages()
    loads = get_element_loadings()
    violations = []

    for _, r in v.iterrows():
        node = f"{r['bus']}.{'ABC'[r['phase'] - 1]}"
        if r["v_pu"] > V_MAX_PU:
            violations.append({"type": "overvoltage", "element": node,
                               "value": round(r["v_pu"], 4), "limit": V_MAX_PU})
        elif r["v_pu"] < V_MIN_PU:
            violations.append({"type": "undervoltage", "element": node,
                               "value": round(r["v_pu"], 4), "limit": V_MIN_PU})

    for _, r in loads.iterrows():
        if r["loading_pct"] > THERMAL_LIMIT_PCT:
            violations.append({"type": "thermal", "element": f"{r['kind']} {r['element']}",
                               "value": round(r["loading_pct"], 1),
                               "limit": THERMAL_LIMIT_PCT})

    # Worst first: largest % beyond its limit
    def severity(x):
        return abs(x["value"] - x["limit"]) / x["limit"]
    violations.sort(key=severity, reverse=True)

    hi, lo = v.loc[v["v_pu"].idxmax()], v.loc[v["v_pu"].idxmin()]
    worst = loads.loc[loads["loading_pct"].idxmax()]
    types = {x["type"] for x in violations}
    return {
        "ok": not violations,
        "voltage_ok": not (types & {"overvoltage", "undervoltage"}),
        "thermal_ok": "thermal" not in types,
        "max_v_pu": hi["v_pu"], "max_v_node": f"{hi['bus']}.{'ABC'[hi['phase'] - 1]}",
        "min_v_pu": lo["v_pu"], "min_v_node": f"{lo['bus']}.{'ABC'[lo['phase'] - 1]}",
        "max_loading_pct": worst["loading_pct"],
        "max_loading_element": f"{worst['kind']} {worst['element']}",
        "violations": violations,
    }


# =============================================================================
# SECTION 8 - Study cases and hosting capacity
# =============================================================================
def run_pv_case(bus, kw, load_mult=STUDY_LOAD_MULT, mitigation="none", feeder="ieee13"):
    """One complete study case: fresh feeder, add PV (+ mitigation), solve, check.

    kw = 0 runs the feeder with no PV (the baseline).
    Returns the check_limits() dict plus bus, pv_kw (panel rating requested),
    load_mult, mitigation, feeder, and the PV/battery output from
    get_der_output() (pv_kw_out, pv_kvar, storage_kw).
    """
    load_feeder(load_mult=load_mult, feeder=feeder)
    if kw > 0:
        add_pv_with_mitigation(bus, kw, mitigation)
    converged = solve()
    result = check_limits(converged=converged)
    result.update({"bus": str(bus).lower(), "pv_kw": kw, "load_mult": load_mult,
                   "mitigation": mitigation, "feeder": feeder})
    result.update(get_der_output() if converged else
                  {"pv_kw_out": None, "pv_kvar": None, "storage_kw": None})
    return result


def find_hosting_capacity(bus, load_mult=STUDY_LOAD_MULT, coarse_kw=100, fine_kw=10,
                          max_kw=8000, mitigation="none", feeder="ieee13"):
    """Largest PV size (panel rating) at `bus` that causes no voltage or thermal violation.

    Method:
      1. Coarse pass: 100, 200, 300 ... kW until the first violation.
      2. Fine pass: 10 kW steps between the last pass and the first failure.
    A step-by-step sweep is used instead of a faster bisection search because
    the regulators make voltage rise in a sawtooth (Sprint 1, Figure 3), and
    bisection can jump over a violation on a sawtooth.

    Returns a dict:
        feeder, bus, mitigation, hc_kw   the hosting capacity
        limit                        what stopped it: "overvoltage", "thermal", ...
                                     or "none" if no violation up to max_kw
        limit_element                where (node or line)
        max_v_pu_at_hc, max_loading_pct_at_hc   how close the feeder is at hc_kw
        pv_kvar_at_hc, storage_kw_at_hc         what the mitigation is doing
        n_simulations                power flows run (useful for agent comparison)
    """
    def case(kw):
        return run_pv_case(bus, kw, load_mult, mitigation, feeder)

    load_feeder(load_mult=load_mult, feeder=feeder)
    get_bus_info(bus)                                   # fail fast on a bad bus

    baseline = case(0)
    n_sims = 1
    last_ok, first_fail = baseline, None
    if not baseline["ok"]:
        first_fail = baseline
    else:
        kw = coarse_kw
        while kw <= max_kw:
            c = case(kw)
            n_sims += 1
            if not c["ok"]:
                first_fail = c
                break
            last_ok = c
            kw += coarse_kw
        if first_fail is not None:
            for kw in range(last_ok["pv_kw"] + fine_kw, first_fail["pv_kw"], fine_kw):
                c = case(kw)
                n_sims += 1
                if not c["ok"]:
                    first_fail = c
                    break
                last_ok = c

    first = first_fail["violations"][0] if first_fail else None
    note = ""
    if first_fail is baseline:
        note = "violation with no PV"
    elif first is None:
        note = f"no violation up to {max_kw} kW"
    return {
        "feeder": feeder,
        "bus": str(bus).lower(),
        "mitigation": mitigation,
        "hc_kw": last_ok["pv_kw"] if first_fail is not baseline else 0,
        "limit": first["type"] if first else "none",
        "limit_element": first["element"] if first else "",
        "max_v_pu_at_hc": last_ok.get("max_v_pu"),
        "max_loading_pct_at_hc": last_ok.get("max_loading_pct"),
        "pv_kw_out_at_hc": last_ok.get("pv_kw_out"),
        "pv_kvar_at_hc": last_ok.get("pv_kvar"),
        "storage_kw_at_hc": last_ok.get("storage_kw"),
        "n_simulations": n_sims,
        "note": note,
    }


# =============================================================================
# SECTION 9 - Validation
# =============================================================================
def validate_against_ieee(feeder="ieee13"):
    """Compare the model (peak load, IEEE taps) with IEEE's published voltages.

    Returns a DataFrame: bus, phase, v_ieee_pu, v_opendss_pu, error_pct.
    Only the 13-node feeder's published voltages are included in this project.
    """
    reference = _feeder_config(feeder)["reference_pu"]
    if reference is None:
        raise NotImplementedError(f"No IEEE reference voltages stored for {feeder}")
    load_feeder(load_mult=1.0, lock_ieee_taps=True, feeder=feeder)
    if not solve():
        raise RuntimeError("Validation case did not converge")
    v = get_node_voltages().set_index(["bus", "phase"])["v_pu"]
    rows = []
    for bus, phases in reference.items():
        for phase, v_ieee in phases.items():
            if v_ieee is None:
                continue
            v_dss = v.get((bus, phase))
            if v_dss is None:
                raise RuntimeError(f"Node {bus}.{phase} missing from OpenDSS results")
            rows.append({"bus": bus, "phase": "ABC"[phase - 1], "v_ieee_pu": v_ieee,
                         "v_opendss_pu": round(v_dss, 4),
                         "error_pct": round(100 * (v_dss - v_ieee) / v_ieee, 3)})
    return pd.DataFrame(rows)
