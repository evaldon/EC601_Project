"""
Sprint 1: IEEE 13-node feeder power flow, validation, and a first hosting-capacity number
=========================================================================================

EC601 Product Design in ECE - Emiliano Valencia-Donohue

This script does the three "Build" items from Sprint 1:

    PART 1  Load the IEEE 13-node test feeder into OpenDSS, solve a power flow,
            and plot the per-phase voltage at every bus.
    PART 2  Validate the model: compare the OpenDSS voltages against the IEEE
            published solution for this feeder.
    PART 3  Add a solar (PV) system at one bus and grow it until some voltage on
            the feeder exceeds 1.05 per unit (the ANSI C84.1 Range A upper limit).
            The largest PV size that does NOT cause a violation is the
            (voltage-limited) hosting capacity at that bus.

How to run
----------
    pip install "opendssdirect.py[extras]" matplotlib pandas
    python sprint1_power_flow.py

Outputs (written next to this script):
    IEEE13Nodeckt.dss            the feeder model the script builds and loads
    fig1_voltage_profile.png     Part 1 plot
    fig2_ieee_validation.png     Part 2 plot
    fig3_hosting_capacity.png    Part 3 plot
    validation_table.csv         Part 2 numbers, bus by bus
    hosting_capacity_sweep.csv   Part 3 numbers, step by step
"""

# =============================================================================
# SECTION 0 - Imports and settings
# -----------------------------------------------------------------------------
# opendssdirect is the Python interface to the OpenDSS simulation engine.
# Everything we ask OpenDSS to do goes through the `dss` object.
# pandas holds results in tables; matplotlib draws the figures.
# The UPPERCASE variables are the knobs you are most likely to change.
# =============================================================================
from pathlib import Path

import matplotlib.pyplot as plt
import opendssdirect as dss
import pandas as pd

HERE = Path(__file__).resolve().parent      # folder this script lives in

V_MIN_PU = 0.95        # ANSI C84.1 Range A lower limit (per unit)
V_MAX_PU = 1.05        # ANSI C84.1 Range A upper limit (per unit)

PV_BUS = "675"         # where we connect the solar system (try 632, 671, 680, 633)
HC_LOAD_MULT = 0.25    # load level for the hosting-capacity study (25% of peak)
COARSE_STEP_KW = 100   # first pass: grow PV in 100 kW steps
FINE_STEP_KW = 10      # second pass: refine to 10 kW
MAX_PV_KW = 6000       # stop searching here no matter what

# Phase colors used in every figure (A = blue, B = orange, C = aqua)
PHASE_COLORS = {1: "#2a78d6", 2: "#eb6834", 3: "#1baf7a"}
PHASE_NAMES = {1: "Phase A", 2: "Phase B", 3: "Phase C"}
INK, INK_MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"

plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": INK_MUTED, "axes.labelcolor": INK,
    "xtick.color": INK_MUTED, "ytick.color": INK_MUTED,
    "axes.spines.top": False, "axes.spines.right": False,
})


# =============================================================================
# SECTION 1 - The IEEE 13-node feeder, written in the OpenDSS language
# -----------------------------------------------------------------------------
# OpenDSS describes a circuit as a text file of "New <Element>" commands.
# This is the standard IEEE 13-node model that ships with OpenDSS
# (IEEETestCases/13Bus/IEEE13Nodeckt.dss), included here so the script runs
# on its own. Reading it top to bottom:
#
#   circuit      a 115 kV "infinite bus" (the transmission system)
#   Sub          5 MVA substation transformer, 115 kV -> 4.16 kV
#   Reg1-3       three single-phase voltage regulators at the feeder head.
#                Each RegControl moves its regulator's tap to hold 122 V on a
#                120 V base at a "load center", estimated with line-drop
#                compensation (R=3, X=9).
#   XFM1         500 kVA in-line transformer, 4.16 kV -> 0.48 kV (bus 634)
#   linecodes    impedance matrices (ohms per mile) for each line construction.
#                3x3 matrices because the feeder is UNBALANCED: each phase has
#                different loads, and phases are coupled magnetically.
#   loads        spot loads on 1, 2, or 3 phases. Model=1 constant power,
#                Model=2 constant impedance, Model=5 constant current.
#   capacitors   fixed shunt capacitors that supply reactive power
#   lines        the wires connecting buses. "632.3.2" means bus 632, phases C and B.
#   switch       a closed switch between 671 and 692
#
# The last lines set the voltage bases so OpenDSS can report per-unit values.
# =============================================================================
IEEE13_DSS = r"""
Clear
Set DefaultBaseFrequency=60

New Circuit.IEEE13Nodeckt
~ basekv=115 pu=1.0001 phases=3 bus1=SourceBus
~ Angle=30
~ MVAsc3=20000 MVAsc1=21000

New Transformer.Sub Phases=3 Windings=2 XHL=(8 1000 /)
~ wdg=1 bus=SourceBus conn=delta kv=115  kva=5000 %r=(.5 1000 /)
~ wdg=2 bus=650       conn=wye   kv=4.16 kva=5000 %r=(.5 1000 /)

New Transformer.Reg1 phases=1 XHL=0.01 kVAs=[1666 1666]
~ Buses=[650.1 RG60.1] kVs=[2.4 2.4] %LoadLoss=0.01
New RegControl.Reg1 transformer=Reg1 winding=2 vreg=122 band=2 ptratio=20 ctprim=700 R=3 X=9
New Transformer.Reg2 phases=1 XHL=0.01 kVAs=[1666 1666]
~ Buses=[650.2 RG60.2] kVs=[2.4 2.4] %LoadLoss=0.01
New RegControl.Reg2 transformer=Reg2 winding=2 vreg=122 band=2 ptratio=20 ctprim=700 R=3 X=9
New Transformer.Reg3 phases=1 XHL=0.01 kVAs=[1666 1666]
~ Buses=[650.3 RG60.3] kVs=[2.4 2.4] %LoadLoss=0.01
New RegControl.Reg3 transformer=Reg3 winding=2 vreg=122 band=2 ptratio=20 ctprim=700 R=3 X=9

New Transformer.XFM1 Phases=3 Windings=2 XHL=2
~ wdg=1 bus=633 conn=Wye kv=4.16  kva=500 %r=.55 XHT=1
~ wdg=2 bus=634 conn=Wye kv=0.480 kva=500 %r=.55 XLT=1

New Linecode.mtx601 nphases=3 BaseFreq=60 units=mi
~ rmatrix=(0.3465 | 0.1560 0.3375 | 0.1580 0.1535 0.3414)
~ xmatrix=(1.0179 | 0.5017 1.0478 | 0.4236 0.3849 1.0348)
New Linecode.mtx602 nphases=3 BaseFreq=60 units=mi
~ rmatrix=(0.7526 | 0.1580 0.7475 | 0.1560 0.1535 0.7436)
~ xmatrix=(1.1814 | 0.4236 1.1983 | 0.5017 0.3849 1.2112)
New Linecode.mtx603 nphases=2 BaseFreq=60 units=mi
~ rmatrix=(1.3238 | 0.2066 1.3294)
~ xmatrix=(1.3569 | 0.4591 1.3471)
New Linecode.mtx604 nphases=2 BaseFreq=60 units=mi
~ rmatrix=(1.3238 | 0.2066 1.3294)
~ xmatrix=(1.3569 | 0.4591 1.3471)
New Linecode.mtx605 nphases=1 BaseFreq=60 units=mi
~ rmatrix=(1.3292)
~ xmatrix=(1.3475)
New Linecode.mtx606 nphases=3 BaseFreq=60 units=mi
~ rmatrix=[0.791721 | 0.318476 0.781649 | 0.28345 0.318476 0.791721]
~ xmatrix=[0.438352 | 0.0276838 0.396697 | -0.0184204 0.0276838 0.438352]
~ cmatrix=[383.948 | 0 383.948 | 0 0 383.948]
New Linecode.mtx607 nphases=1 BaseFreq=60 units=mi
~ rmatrix=(1.3425)
~ xmatrix=(0.5124)
~ cmatrix=[236]

New Load.671   Bus1=671.1.2.3 Phases=3 Conn=Delta Model=1 kV=4.16  kW=1155 kvar=660
New Load.634a  Bus1=634.1     Phases=1 Conn=Wye   Model=1 kV=0.277 kW=160  kvar=110
New Load.634b  Bus1=634.2     Phases=1 Conn=Wye   Model=1 kV=0.277 kW=120  kvar=90
New Load.634c  Bus1=634.3     Phases=1 Conn=Wye   Model=1 kV=0.277 kW=120  kvar=90
New Load.645   Bus1=645.2     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=170  kvar=125
New Load.646   Bus1=646.2.3   Phases=1 Conn=Delta Model=2 kV=4.16  kW=230  kvar=132
New Load.692   Bus1=692.3.1   Phases=1 Conn=Delta Model=5 kV=4.16  kW=170  kvar=151
New Load.675a  Bus1=675.1     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=485  kvar=190
New Load.675b  Bus1=675.2     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=68   kvar=60
New Load.675c  Bus1=675.3     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=290  kvar=212
New Load.611   Bus1=611.3     Phases=1 Conn=Wye   Model=5 kV=2.4   kW=170  kvar=80
New Load.652   Bus1=652.1     Phases=1 Conn=Wye   Model=2 kV=2.4   kW=128  kvar=86
New Load.670a  Bus1=670.1     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=17   kvar=10
New Load.670b  Bus1=670.2     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=66   kvar=38
New Load.670c  Bus1=670.3     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=117  kvar=68

New Capacitor.Cap1 Bus1=675   phases=3 kVAR=600 kV=4.16
New Capacitor.Cap2 Bus1=611.3 phases=1 kVAR=100 kV=2.4

New Line.650632 Phases=3 Bus1=RG60.1.2.3 Bus2=632.1.2.3 LineCode=mtx601 Length=2000 units=ft
New Line.632670 Phases=3 Bus1=632.1.2.3  Bus2=670.1.2.3 LineCode=mtx601 Length=667  units=ft
New Line.670671 Phases=3 Bus1=670.1.2.3  Bus2=671.1.2.3 LineCode=mtx601 Length=1333 units=ft
New Line.671680 Phases=3 Bus1=671.1.2.3  Bus2=680.1.2.3 LineCode=mtx601 Length=1000 units=ft
New Line.632633 Phases=3 Bus1=632.1.2.3  Bus2=633.1.2.3 LineCode=mtx602 Length=500  units=ft
New Line.632645 Phases=2 Bus1=632.3.2    Bus2=645.3.2   LineCode=mtx603 Length=500  units=ft
New Line.645646 Phases=2 Bus1=645.3.2    Bus2=646.3.2   LineCode=mtx603 Length=300  units=ft
New Line.692675 Phases=3 Bus1=692.1.2.3  Bus2=675.1.2.3 LineCode=mtx606 Length=500  units=ft
New Line.671684 Phases=2 Bus1=671.1.3    Bus2=684.1.3   LineCode=mtx604 Length=300  units=ft
New Line.684611 Phases=1 Bus1=684.3      Bus2=611.3     LineCode=mtx605 Length=300  units=ft
New Line.684652 Phases=1 Bus1=684.1      Bus2=652.1     LineCode=mtx607 Length=800  units=ft

New Line.671692 Phases=3 Bus1=671 Bus2=692 Switch=y r1=1e-4 r0=1e-4 x1=0.000 x0=0.000 c1=0.000 c0=0.000

Set VoltageBases=[115, 4.16, .48]
CalcVoltageBases
"""

# =============================================================================
# SECTION 2 - IEEE published solution (the "answer key" for Part 2)
# -----------------------------------------------------------------------------
# Per-phase voltage magnitudes (per unit) from the IEEE PES 13 Node Test Feeder
# radial power-flow results (Kersting, IEEE Distribution System Analysis
# Subcommittee). None = that phase does not exist at that bus.
# Bus 670 is left out because it is a modeling convenience (the distributed
# load on line 632-671 lumped at one point), not a node in the IEEE results.
#
# Note: one widely circulated copy of this table lists 675 phase B as 1.0420,
# which duplicates bus 632. The original IEEE value is 1.0553, which is also
# the physically sensible one (phase B at 675 sits just past 692, at 1.0529).
# =============================================================================
IEEE_REFERENCE_PU = {
    "650":  {1: 1.0000, 2: 1.0000, 3: 1.0000},
    "rg60": {1: 1.0625, 2: 1.0500, 3: 1.0687},
    "632":  {1: 1.0210, 2: 1.0420, 3: 1.0174},
    "633":  {1: 1.0180, 2: 1.0401, 3: 1.0148},
    "634":  {1: 0.9940, 2: 1.0218, 3: 0.9960},
    "645":  {1: None,   2: 1.0329, 3: 1.0155},
    "646":  {1: None,   2: 1.0311, 3: 1.0134},
    "671":  {1: 0.9900, 2: 1.0529, 3: 0.9778},
    "680":  {1: 0.9900, 2: 1.0529, 3: 0.9778},
    "684":  {1: 0.9881, 2: None,   3: 0.9758},
    "611":  {1: None,   2: None,   3: 0.9738},
    "652":  {1: 0.9825, 2: None,   3: None},
    "692":  {1: 0.9900, 2: 1.0529, 3: 0.9777},
    "675":  {1: 0.9835, 2: 1.0553, 3: 0.9758},
}
IEEE_REFERENCE_TAPS = {"reg1": 10, "reg2": 8, "reg3": 11}
BUS_ORDER = list(IEEE_REFERENCE_PU)          # plotting order, source to ends


# =============================================================================
# SECTION 3 - Helper functions
# -----------------------------------------------------------------------------
# Small, single-purpose functions. These are the seeds of the "tool layer" in
# the project's block diagram: later, the agent will call functions like these.
# =============================================================================
def build_feeder(load_mult=1.0, lock_ieee_taps=False):
    """Write the feeder to a .dss file, load it into OpenDSS, set the load level.

    load_mult scales every load: 1.0 = the IEEE peak case, 0.25 = 25% of peak.

    lock_ieee_taps=True fixes the regulators at the IEEE tap positions and
    turns their automatic control off. Why this is needed for validation:
    a regulator only keeps voltage inside a band (122 V +/- 1 V here), and one
    tap step is 0.625% (0.75 V), so more than one tap position can satisfy
    the band. OpenDSS's control settles on 9/6/9; IEEE's solution uses
    10/8/11. To compare like with like, we use IEEE's taps.
    Tap ratio = 1 + 0.00625 * tap, e.g. tap 10 -> 1.0625.
    """
    dss_file = HERE / "IEEE13Nodeckt.dss"
    dss_file.write_text(IEEE13_DSS)
    dss.Text.Command(f'Compile "{dss_file}"')
    dss.Text.Command(f"Set LoadMult={load_mult}")
    dss.Text.Command("Set MaxControlIter=100")   # let regulators settle
    if lock_ieee_taps:
        for reg, tap in IEEE_REFERENCE_TAPS.items():
            ratio = 1 + 0.00625 * tap
            dss.Text.Command(f"Transformer.{reg}.Taps=[1.0 {ratio}]")
        dss.Text.Command("Set ControlMode=OFF")  # keep the taps where we put them


def solve():
    """Run the power flow. Regulators adjust their taps inside this call.

    Returns True if OpenDSS found a converged solution.
    """
    dss.Solution.Solve()
    return dss.Solution.Converged()


def node_voltages_pu():
    """Return per-unit voltage at every node as a DataFrame (bus, phase, v_pu).

    OpenDSS names each node "bus.phase", e.g. "671.2" = bus 671, phase B.
    The 115 kV source bus is excluded: it is the transmission system, not the feeder.
    """
    names = dss.Circuit.AllNodeNames()
    mags = dss.Circuit.AllBusMagPu()
    rows = []
    for name, v in zip(names, mags):
        bus, phase = name.split(".")
        if bus.lower() == "sourcebus":
            continue
        rows.append({"bus": bus.lower(), "phase": int(phase), "v_pu": v})
    return pd.DataFrame(rows)


def regulator_taps():
    """Return the tap position of each voltage regulator (-16 to +16)."""
    taps = {}
    i = dss.RegControls.First()
    while i > 0:
        taps[dss.RegControls.Name().lower()] = dss.RegControls.TapNumber()
        i = dss.RegControls.Next()
    return taps


def max_line_loading_pct():
    """Return (worst loading in % of normal amp rating, name of that line).

    Sprint 1 only enforces the VOLTAGE limit. This is printed for information
    so we can see whether a thermal limit would have been hit first (Sprint 2).
    """
    worst, worst_name = 0.0, None
    i = dss.Lines.First()
    while i > 0:
        rating = dss.CktElement.NormalAmps()
        n_cond = dss.CktElement.NumConductors()
        mags = dss.CktElement.CurrentsMagAng()[0:2 * n_cond:2]   # terminal 1
        if rating > 0 and mags:
            pct = 100 * max(mags) / rating
            if pct > worst:
                worst, worst_name = pct, dss.Lines.Name()
        i = dss.Lines.Next()
    return worst, worst_name


def add_pv(bus, kw):
    """Connect a 3-phase PV system at `bus` producing `kw` at unity power factor.

    irradiance=1 means full sun. kVA (inverter rating) is set equal to Pmpp
    (panel rating), so the plant exports exactly `kw` of real power.
    """
    dss.Text.Command(
        f"New PVSystem.PV1 phases=3 bus1={bus} kV=4.16 "
        f"kVA={kw} Pmpp={kw} irradiance=1 pf=1 %cutin=0.1 %cutout=0.1"
    )


def run_pv_case(kw):
    """Build the feeder at the study load level, add `kw` of PV, and solve.

    Rebuilding from scratch every time keeps each case independent
    (regulator taps don't carry over from the previous case).
    Returns a dict with the results we care about.
    """
    build_feeder(load_mult=HC_LOAD_MULT)
    if kw > 0:
        add_pv(PV_BUS, kw)
    converged = solve()
    v = node_voltages_pu()
    worst = v.loc[v["v_pu"].idxmax()]
    loading, line = max_line_loading_pct()
    return {
        "pv_kw": kw,
        "converged": converged,
        "max_v_pu": worst["v_pu"],
        "max_v_node": f'{worst["bus"]}.{worst["phase"]}',
        "max_line_loading_pct": loading,
        "max_loaded_line": line,
        "voltage_ok": converged and worst["v_pu"] <= V_MAX_PU,
    }


# =============================================================================
# PART 1 - Baseline power flow and voltage profile
# -----------------------------------------------------------------------------
# Solve the feeder exactly as IEEE defines it (peak load, no solar) and plot
# the voltage on each phase of each bus, with the ANSI Range A band drawn in.
# Things to point out in the presentation:
#   * Voltages differ by phase: the feeder is unbalanced.
#   * Voltage generally falls from the substation toward the feeder ends.
#   * The regulators boost the feeder head (bus rg60) above 1.0 pu so the far
#     end stays above 0.95 pu at peak load.
# =============================================================================
print("=" * 70)
print("PART 1  Baseline power flow, IEEE 13-node feeder at peak load")
print("=" * 70)
print("OpenDSS version:", dss.Basic.Version().split("\n")[0])

# First, let OpenDSS's own regulator control pick the taps, just to see them.
build_feeder(load_mult=1.0)
solve()
print(f"Taps chosen by OpenDSS regulator control: {regulator_taps()}")
print(f"Taps used in the IEEE published solution: {IEEE_REFERENCE_TAPS}")
print("Both satisfy the 122 V +/- 1 V band; the IEEE taps are used below so the")
print("comparison with the IEEE answer is like-for-like.\n")

# The baseline case used for Parts 1 and 2: IEEE peak load, IEEE taps.
build_feeder(load_mult=1.0, lock_ieee_taps=True)
if not solve():
    raise RuntimeError("Baseline power flow did not converge - check the model.")

baseline = node_voltages_pu()
baseline = baseline[baseline["bus"].isin(BUS_ORDER)]
print(f"Converged. {len(baseline)} node voltages computed.")
print(f"Total feeder load: {dss.Circuit.TotalPower()[0] * -1:.0f} kW "
      f"(OpenDSS reports power into the circuit as negative)")

fig, ax = plt.subplots(figsize=(11, 4.8))
bar_w = 0.26
for phase in (1, 2, 3):
    sub = baseline[baseline["phase"] == phase].set_index("bus")
    xs = [BUS_ORDER.index(b) + (phase - 2) * (bar_w + 0.02) for b in sub.index]
    ax.scatter(xs, sub["v_pu"], s=46, color=PHASE_COLORS[phase],
               edgecolor="white", linewidth=1.5, zorder=3, label=PHASE_NAMES[phase])
for lim in (V_MIN_PU, V_MAX_PU):
    ax.axhline(lim, color=INK_MUTED, linestyle="--", linewidth=1, zorder=1)
limit_tf = ax.get_yaxis_transform()       # x in axes fraction, y in data units
ax.text(1.01, V_MAX_PU, "ANSI upper\n1.05 pu", transform=limit_tf,
        ha="left", va="center", color=INK_MUTED, fontsize=9)
ax.text(1.01, V_MIN_PU, "ANSI lower\n0.95 pu", transform=limit_tf,
        ha="left", va="center", color=INK_MUTED, fontsize=9)
ax.set_xticks(range(len(BUS_ORDER)))
ax.set_xticklabels([b.upper() if b == "rg60" else b for b in BUS_ORDER])
ax.set_xlabel("Bus")
ax.set_ylabel("Voltage (per unit)")
ax.set_ylim(0.94, 1.08)
ax.grid(axis="y", color=GRID, linewidth=0.8)
ax.set_axisbelow(True)
ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), frameon=False, ncol=3,
          handletextpad=0.2)
ax.set_title("IEEE 13-node feeder, baseline voltage profile at peak load",
             loc="left", color=INK, pad=28)
fig.tight_layout()
fig.savefig(HERE / "fig1_voltage_profile.png", dpi=200)
plt.close(fig)
print("Saved fig1_voltage_profile.png")


# =============================================================================
# PART 2 - Validate against the IEEE published solution
# -----------------------------------------------------------------------------
# A simulation is only useful if it is right. Here we line up every OpenDSS
# node voltage next to the IEEE answer and compute the percent error.
# Pass criterion (from user story 1): every node within 1%.
# Small differences (hundredths of a percent) are normal: they come from how
# each program models regulators, transformers, and load types.
# =============================================================================
print()
print("=" * 70)
print("PART 2  Validation against IEEE published results")
print("=" * 70)

rows = []
for bus, phases in IEEE_REFERENCE_PU.items():
    for phase, v_ieee in phases.items():
        if v_ieee is None:
            continue
        match = baseline[(baseline["bus"] == bus) & (baseline["phase"] == phase)]
        if match.empty:
            print(f"  WARNING: node {bus}.{phase} missing from OpenDSS results")
            continue
        v_dss = match["v_pu"].iloc[0]
        rows.append({
            "bus": bus, "phase": "ABC"[phase - 1],
            "v_ieee_pu": v_ieee, "v_opendss_pu": round(v_dss, 4),
            "error_pct": round(100 * (v_dss - v_ieee) / v_ieee, 3),
        })
validation = pd.DataFrame(rows)
validation.to_csv(HERE / "validation_table.csv", index=False)

print(validation.to_string(index=False))
max_err = validation["error_pct"].abs().max()
mean_err = validation["error_pct"].abs().mean()
verdict = "PASS" if max_err <= 1.0 else "FAIL"
print(f"\nNodes compared: {len(validation)}")
print(f"Mean |error|: {mean_err:.3f}%   Max |error|: {max_err:.3f}%   -> {verdict} (limit 1%)")

fig, ax = plt.subplots(figsize=(6, 6))
for i, ph in enumerate("ABC", start=1):
    sub = validation[validation["phase"] == ph]
    ax.scatter(sub["v_ieee_pu"], sub["v_opendss_pu"], s=52, color=PHASE_COLORS[i],
               edgecolor="white", linewidth=1.5, zorder=3, label=PHASE_NAMES[i])
lo, hi = 0.96, 1.08
ax.plot([lo, hi], [lo, hi], color=INK_MUTED, linewidth=1, zorder=1,
        label="Perfect agreement")
ax.set_xlim(lo, hi)
ax.set_ylim(lo, hi)
ax.set_aspect("equal")
ax.set_xlabel("IEEE published voltage (pu)")
ax.set_ylabel("OpenDSS voltage (pu)")
ax.grid(color=GRID, linewidth=0.8)
ax.set_axisbelow(True)
ax.legend(loc="upper left", frameon=False)
ax.set_title(f"Model validation: max error {max_err:.2f}% over {len(validation)} nodes",
             loc="left", color=INK, fontsize=11)
fig.tight_layout()
fig.savefig(HERE / "fig2_ieee_validation.png", dpi=200)
plt.close(fig)
print("Saved fig2_ieee_validation.png and validation_table.csv")


# =============================================================================
# PART 3 - First hosting-capacity number (voltage limit only)
# -----------------------------------------------------------------------------
# Why low load? Solar causes OVERvoltage when it pushes power back toward the
# substation. That is worst on a sunny day when local load is small, so the
# study uses 25% of peak load (a common screening assumption; real utilities
# use measured minimum daytime load). In the IEEE peak case this feeder
# already sits above 1.05 pu on phase B with no solar at all, so a study there
# would report zero hosting capacity for a reason that has nothing to do with PV.
#
# Method:
#   1. Coarse pass: PV = 0, 100, 200, ... kW until the max feeder voltage
#      first exceeds 1.05 pu.
#   2. Fine pass: step 10 kW between the last passing and first failing size.
#   3. Hosting capacity = the largest size that passed.
#
# The regulators stay active (taps NOT locked), as in real operation: as PV
# grows, voltage rises until a regulator taps down to pull it back into its
# band. That is what makes the sawtooth drops in the hosting-capacity curve.
# =============================================================================
print()
print("=" * 70)
print(f"PART 3  Hosting capacity at bus {PV_BUS} "
      f"({HC_LOAD_MULT:.0%} of peak load, voltage limit {V_MAX_PU} pu)")
print("=" * 70)

base_case = run_pv_case(0)
if not base_case["voltage_ok"]:
    raise RuntimeError(
        f"Feeder already violates {V_MAX_PU} pu with no PV at this load level "
        f"({base_case['max_v_pu']:.4f} pu at {base_case['max_v_node']}). "
        "Hosting capacity is zero by definition here; try a different "
        "HC_LOAD_MULT or check the regulator settings."
    )
print(f"No PV: max voltage {base_case['max_v_pu']:.4f} pu at node {base_case['max_v_node']}")

# --- coarse pass ---
sweep = [base_case]
first_fail_kw = None
kw = COARSE_STEP_KW
while kw <= MAX_PV_KW:
    case = run_pv_case(kw)
    sweep.append(case)
    if not case["voltage_ok"]:
        first_fail_kw = kw
        break
    kw += COARSE_STEP_KW

if first_fail_kw is None:
    hosting_capacity_kw = MAX_PV_KW
    limit_case = sweep[-1]
    print(f"No voltage violation up to {MAX_PV_KW} kW. Raise MAX_PV_KW to search further.")
else:
    # --- fine pass ---
    last_pass_kw = first_fail_kw - COARSE_STEP_KW
    hosting_capacity_kw = last_pass_kw
    for kw in range(last_pass_kw + FINE_STEP_KW, first_fail_kw, FINE_STEP_KW):
        case = run_pv_case(kw)
        sweep.append(case)
        if not case["voltage_ok"]:
            break
        hosting_capacity_kw = kw
    limit_case = next(c for c in sweep if c["pv_kw"] == hosting_capacity_kw)
    fail_case = next(c for c in sorted(sweep, key=lambda c: c["pv_kw"])
                     if c["pv_kw"] > hosting_capacity_kw and not c["voltage_ok"])

sweep_df = pd.DataFrame(sweep).sort_values("pv_kw").reset_index(drop=True)
sweep_df.to_csv(HERE / "hosting_capacity_sweep.csv", index=False)

print(f"\nHOSTING CAPACITY at bus {PV_BUS}: {hosting_capacity_kw} kW")
print(f"  At {hosting_capacity_kw} kW: max voltage {limit_case['max_v_pu']:.4f} pu "
      f"at node {limit_case['max_v_node']}")
if first_fail_kw is not None:
    if fail_case["converged"]:
        print(f"  At {fail_case['pv_kw']} kW: max voltage {fail_case['max_v_pu']:.4f} pu "
              f"at node {fail_case['max_v_node']}  <- first violation")
    else:
        print(f"  At {fail_case['pv_kw']} kW the power flow did not converge "
              "(treated as a violation; investigate in Sprint 2)")
print(f"  Worst line loading at hosting capacity: "
      f"{limit_case['max_line_loading_pct']:.0f}% on line {limit_case['max_loaded_line']}")
if limit_case["max_line_loading_pct"] > 100:
    print("  NOTE: a line is above 100% of its rating, so the THERMAL limit would "
          "bind before the voltage limit. Add thermal checks in Sprint 2.")

coarse = sweep_df[sweep_df["pv_kw"] % COARSE_STEP_KW == 0]
fig, ax = plt.subplots(figsize=(9, 4.8))
ax.plot(sweep_df["pv_kw"], sweep_df["max_v_pu"], color=PHASE_COLORS[1],
        linewidth=2, zorder=2)
ax.scatter(coarse["pv_kw"], coarse["max_v_pu"], s=24, color=PHASE_COLORS[1],
           edgecolor="white", linewidth=1, zorder=3)
ax.axhline(V_MAX_PU, color=INK_MUTED, linestyle="--", linewidth=1, zorder=1)
ax.text(sweep_df["pv_kw"].min(), V_MAX_PU + 0.001, "ANSI Range A upper limit (1.05 pu)",
        va="bottom", color=INK_MUTED, fontsize=9)
ax.axvline(hosting_capacity_kw, color=INK, linewidth=1, zorder=1)
ax.annotate(f"Hosting capacity\n{hosting_capacity_kw} kW",
            xy=(hosting_capacity_kw, limit_case["max_v_pu"]),
            xytext=(-20, -140), textcoords="offset points", ha="right",
            color=INK, fontsize=10,
            arrowprops={"arrowstyle": "-", "color": INK_MUTED, "linewidth": 0.8})
ax.set_xlabel(f"PV size at bus {PV_BUS} (kW)")
ax.set_ylabel("Highest voltage anywhere on feeder (pu)")
ax.grid(color=GRID, linewidth=0.8)
ax.set_axisbelow(True)
ax.set_title(f"Voltage-limited hosting capacity at bus {PV_BUS} "
             f"({HC_LOAD_MULT:.0%} of peak load)", loc="left", color=INK)
fig.tight_layout()
fig.savefig(HERE / "fig3_hosting_capacity.png", dpi=200)
plt.close(fig)
print("Saved fig3_hosting_capacity.png and hosting_capacity_sweep.csv")

print("\nDone.")
