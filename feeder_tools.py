"""
feeder_tools.py - The tool layer
================================

These are the functions in the "Tool layer" box of the project block diagram.
Sprint 1 did all of this inline in one long script; here each step is a
separate, tested function. Three things use them:

    sprint2_brute_force.py     hosting capacity at every bus (ground truth)
    demo_violation_check.py    the live demo
    the AI agent (Sprint 3)    will call these same functions as its tools

Design rules (they matter later, when the agent calls these):
  * Each function does one job and returns plain Python data
    (numbers, dicts, lists, DataFrames), never just prints.
  * Bad input raises a clear error message instead of failing silently.
  * Results come out summarized ("these are the violations") rather than raw,
    so a person or an agent does not have to scan 35 voltages to find a problem.

Function overview
-----------------
load_feeder(load_mult, lock_ieee_taps)   build the IEEE 13-node feeder in OpenDSS
solve()                                  run the power flow
get_node_voltages()                      voltage at every node (pu)
get_element_loadings()                   current in every line/transformer (% of rating)
list_pv_buses()                          buses where PV can be studied
get_bus_info(bus)                        phases and voltage level at a bus
add_pv(bus, kw)                          connect a PV system
check_limits()                           voltage + thermal check, list of violations
run_pv_case(bus, kw, load_mult)          build + add PV + solve + check, in one call
find_hosting_capacity(bus, ...)          largest PV with no violation at a bus
validate_against_ieee()                  compare the model with IEEE's published answer
"""

import math
from pathlib import Path

import opendssdirect as dss
import pandas as pd

from ieee13_data import (
    IEEE13_DSS,
    IEEE_REFERENCE_PU,
    IEEE_REFERENCE_TAPS,
    LINE_RATINGS_A,
)

# =============================================================================
# Limits and study settings
# -----------------------------------------------------------------------------
# V_MIN_PU / V_MAX_PU: ANSI C84.1 Range A, the normal acceptable voltage range.
# THERMAL_LIMIT_PCT:   current may not exceed 100% of an element's normal rating.
# STUDY_LOAD_MULT:     hosting-capacity studies run at 25% of peak load, because
#                      overvoltage from solar is worst on a sunny, low-demand day.
# =============================================================================
V_MIN_PU = 0.95
V_MAX_PU = 1.05
THERMAL_LIMIT_PCT = 100.0
STUDY_LOAD_MULT = 0.25

_DSS_FILE = Path(__file__).resolve().parent / "IEEE13Nodeckt.dss"

# Buses that are not real PV interconnection points:
# 650 / rg60 are the substation and regulator outputs; 670 is a modeling point
# where IEEE's spread-out load on line 632-671 is lumped together.
_NON_PV_BUSES = {"sourcebus", "650", "rg60", "670"}


# =============================================================================
# Building and solving the feeder
# =============================================================================
def load_feeder(load_mult=1.0, lock_ieee_taps=False):
    """Build a fresh IEEE 13-node feeder in OpenDSS.

    load_mult       scales every load (1.0 = IEEE peak case, 0.25 = 25% of peak)
    lock_ieee_taps  True fixes the regulators at IEEE's taps (10/8/11) and turns
                    their automatic control off. Only needed for validation;
                    studies leave the regulators working, as in real operation.

    Every call starts from scratch, so one study can't leak into the next
    (no leftover PV, no leftover regulator taps).
    """
    _DSS_FILE.write_text(IEEE13_DSS)
    dss.Text.Command(f'Compile "{_DSS_FILE}"')
    dss.Text.Command(f"Set LoadMult={load_mult}")
    dss.Text.Command("Set MaxControlIter=100")

    # Thermal ratings: replace OpenDSS's 400 A default with real conductor ratings.
    for line, amps in LINE_RATINGS_A.items():
        dss.Text.Command(f"Line.{line}.normamps={amps}")

    if lock_ieee_taps:
        for reg, tap in IEEE_REFERENCE_TAPS.items():
            ratio = 1 + 0.00625 * tap          # each tap step = 0.625%
            dss.Text.Command(f"Transformer.{reg}.Taps=[1.0 {ratio}]")
        dss.Text.Command("Set ControlMode=OFF")


def solve():
    """Run the power flow. Returns True if OpenDSS found a converged solution.

    If the regulators cannot settle, OpenDSS may raise an error instead of
    just reporting non-convergence; both are treated as "did not converge".
    """
    try:
        dss.Solution.Solve()
    except Exception:
        return False
    return bool(dss.Solution.Converged())


# =============================================================================
# Reading results
# =============================================================================
def get_node_voltages():
    """Per-unit voltage at every node: DataFrame with columns bus, phase, v_pu.

    A "node" is one phase at one bus, e.g. bus 671 phase B. The 115 kV source
    bus is left out: it is the transmission system, not the feeder.
    """
    rows = []
    for name, v in zip(dss.Circuit.AllNodeNames(), dss.Circuit.AllBusMagPu()):
        bus, phase = name.lower().split(".")
        if bus == "sourcebus":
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


# =============================================================================
# Adding solar
# =============================================================================
def list_pv_buses():
    """All buses where a PV system can be studied (excludes substation/modeling buses)."""
    return [b for b in (n.lower() for n in dss.Circuit.AllBusNames())
            if b not in _NON_PV_BUSES]


def get_bus_info(bus):
    """Phases present at a bus and its voltage level.

    Returns {"bus", "phases" (e.g. [1, 2, 3] or [3]), "kv_ln" (line-to-neutral kV)}.
    Raises ValueError for a bus that doesn't exist.
    """
    bus = str(bus).lower()
    if bus not in (b.lower() for b in dss.Circuit.AllBusNames()):
        raise ValueError(f"Bus '{bus}' not found. Valid PV buses: {', '.join(list_pv_buses())}")
    dss.Circuit.SetActiveBus(bus)
    return {"bus": bus, "phases": sorted(dss.Bus.Nodes()), "kv_ln": dss.Bus.kVBase()}


def add_pv(bus, kw, name="pv1"):
    """Connect a PV system of `kw` (full sun, unity power factor) at `bus`.

    It connects to every phase present at the bus, so the same function works
    for three-phase buses (632, 675...), two-phase (645, 684...), and
    single-phase (611, 652). OpenDSS wants line-to-line kV for 2- and 3-phase
    devices and line-to-neutral kV for single-phase ones.
    """
    if kw <= 0:
        raise ValueError(f"PV size must be positive, got {kw} kW")
    info = get_bus_info(bus)
    n = len(info["phases"])
    kv = info["kv_ln"] if n == 1 else info["kv_ln"] * math.sqrt(3)
    nodes = ".".join(str(p) for p in info["phases"])
    dss.Text.Command(
        f"New PVSystem.{name} phases={n} bus1={info['bus']}.{nodes} kV={kv:.4f} "
        f"kVA={kw} Pmpp={kw} irradiance=1 pf=1 %cutin=0.1 %cutout=0.1"
    )


# =============================================================================
# Checking limits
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


def run_pv_case(bus, kw, load_mult=STUDY_LOAD_MULT):
    """One complete study case: fresh feeder, add `kw` of PV at `bus`, solve, check.

    kw = 0 runs the feeder with no PV (the baseline).
    Returns the check_limits() dict plus bus, pv_kw, load_mult.
    """
    load_feeder(load_mult=load_mult)
    if kw > 0:
        add_pv(bus, kw)
    result = check_limits(converged=solve())
    result.update({"bus": str(bus).lower(), "pv_kw": kw, "load_mult": load_mult})
    return result


# =============================================================================
# Hosting capacity
# =============================================================================
def find_hosting_capacity(bus, load_mult=STUDY_LOAD_MULT,
                          coarse_kw=100, fine_kw=10, max_kw=8000):
    """Largest PV size at `bus` that causes no voltage or thermal violation.

    Method (same as Sprint 1, now checking thermal limits too):
      1. Coarse pass: 100, 200, 300 ... kW until the first violation.
      2. Fine pass: 10 kW steps between the last pass and the first failure.
    A step-by-step sweep is used instead of a faster bisection search because
    the regulators make voltage rise in a sawtooth (see Sprint 1, Figure 3),
    and bisection can jump over a violation on a sawtooth.

    Returns a dict:
        bus, hc_kw                   the hosting capacity
        limit                        what stopped it: "overvoltage", "thermal", ...
                                     or "none" if no violation up to max_kw
        limit_element                where (node or line)
        max_v_pu_at_hc, max_loading_pct_at_hc   how close the feeder is at hc_kw
        n_simulations                power flows run (useful for agent comparison)
    """
    get_bus_info(bus)                                   # fail fast on a bad bus
    baseline = run_pv_case(bus, 0, load_mult)
    n_sims = 1
    if not baseline["ok"]:
        first = baseline["violations"][0]
        return {"bus": str(bus).lower(), "hc_kw": 0, "limit": first["type"],
                "limit_element": first["element"], "max_v_pu_at_hc": baseline.get("max_v_pu"),
                "max_loading_pct_at_hc": baseline.get("max_loading_pct"),
                "n_simulations": n_sims, "note": "violation with no PV"}

    last_ok, first_fail = baseline, None
    kw = coarse_kw
    while kw <= max_kw:
        case = run_pv_case(bus, kw, load_mult)
        n_sims += 1
        if not case["ok"]:
            first_fail = case
            break
        last_ok = case
        kw += coarse_kw

    if first_fail is not None:
        for kw in range(last_ok["pv_kw"] + fine_kw, first_fail["pv_kw"], fine_kw):
            case = run_pv_case(bus, kw, load_mult)
            n_sims += 1
            if not case["ok"]:
                first_fail = case
                break
            last_ok = case

    first = first_fail["violations"][0] if first_fail else None
    return {
        "bus": str(bus).lower(),
        "hc_kw": last_ok["pv_kw"],
        "limit": first["type"] if first else "none",
        "limit_element": first["element"] if first else "",
        "max_v_pu_at_hc": last_ok["max_v_pu"],
        "max_loading_pct_at_hc": last_ok["max_loading_pct"],
        "n_simulations": n_sims,
        "note": "" if first else f"no violation up to {max_kw} kW",
    }


# =============================================================================
# Validation
# =============================================================================
def validate_against_ieee():
    """Compare the model (peak load, IEEE taps) with IEEE's published voltages.

    Returns a DataFrame: bus, phase, v_ieee_pu, v_opendss_pu, error_pct.
    """
    load_feeder(load_mult=1.0, lock_ieee_taps=True)
    if not solve():
        raise RuntimeError("Validation case did not converge")
    v = get_node_voltages().set_index(["bus", "phase"])["v_pu"]
    rows = []
    for bus, phases in IEEE_REFERENCE_PU.items():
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
