"""
Sprint 3: Mitigations, on the IEEE 13-node AND 123-node feeders
==============================================================

EC601 Product Design in ECE - Emiliano Valencia-Donohue

Question this script answers: when a bus can't take as much solar as someone
wants to connect, which fix gets the most extra solar on, and where?

For every PV bus on each feeder it finds the hosting capacity five times:
    none          the Sprint 2 baseline
    fixed_pf      inverter at 0.95 power factor, absorbing reactive power
    volt_var      inverter on the IEEE 1547-2018 Category B volt-VAR curve
    export_limit  inverter output capped at 70% of the panel rating
    storage       battery at the PV site charging at 50% of the PV rating

Everything is computed by brute force, so these results are the ground truth
the agent's mitigation recommendations will be graded against.

How to run (from this folder):
    python3 sprint3_mitigations.py                  both feeders (about 10-15 min)
    python3 sprint3_mitigations.py --feeder ieee13  13-node only (under a minute)
    python3 sprint3_mitigations.py --quick          123-node: three-phase buses only
    python3 sprint3_mitigations.py --plot-only      redraw figures from saved CSVs

Outputs (in outputs/):
    mitigations_<feeder>.csv         hosting capacity per bus per mitigation
    best_mitigation_<feeder>.csv     cheapest mitigation that adds >= 10%, per bus
    fig6_mitigations_ieee13.png      table-style heatmap, every bus x mitigation
    fig7_mitigation_summary.png      what each mitigation does, by limit type
    fig8_ieee123_map.png             123-node feeder map of baseline hosting capacity
"""

# =============================================================================
# SECTION 0 - Imports, settings, command-line options
# =============================================================================
import argparse
import time
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D

import feeder_tools as ft
import ieee123_data

OUT = Path(__file__).resolve().parent / "outputs"
OUT.mkdir(exist_ok=True)

parser = argparse.ArgumentParser(description="Sprint 3 mitigation study")
parser.add_argument("--feeder", choices=["ieee13", "ieee123", "both"], default="both")
parser.add_argument("--quick", action="store_true",
                    help="123-node: study three-phase buses only")
parser.add_argument("--plot-only", action="store_true",
                    help="skip the simulations; redraw figures from saved CSVs")
args = parser.parse_args()
FEEDER_LIST = ["ieee13", "ieee123"] if args.feeder == "both" else [args.feeder]

# Mitigations in order of cost to the solar owner (cheapest first).
MITIGATION_ORDER = ["none", "fixed_pf", "volt_var", "export_limit", "storage"]
MITIGATION_LABELS = {"none": "None", "fixed_pf": "Fixed PF\n0.95",
                     "volt_var": "Volt-VAR", "export_limit": "Export\nlimit 70%",
                     "storage": "Battery\n50%"}

# Search ceiling for each feeder (kW of PV). The 123-node feeder head can carry
# about 3.8 MW (530 A at 4.16 kV), so 5 MW is above anything it can host.
# Export limiting and batteries let MORE panels connect than the wires can
# carry, so their search goes twice as high.
MAX_KW = {"ieee13": 8000, "ieee123": 5000}
MAX_KW_MULT = {"export_limit": 2, "storage": 2}

# A mitigation counts as "effective" at a bus if it raises hosting capacity by
# at least this much. Used to pick the cheapest effective fix at each bus.
EFFECTIVE_GAIN_PCT = 10

# Colors (same meanings as Sprint 2: blue = overvoltage, orange = thermal)
LIMIT_COLORS = {"overvoltage": "#2a78d6", "thermal": "#eb6834"}
INK, INK_MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"
plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": INK_MUTED, "axes.labelcolor": INK,
    "xtick.color": INK_MUTED, "ytick.color": INK_MUTED,
    "axes.spines.top": False, "axes.spines.right": False,
})


# =============================================================================
# SECTION 1 - Sanity check each feeder at peak load
# -----------------------------------------------------------------------------
# Before trusting any study on a feeder, confirm the model loaded completely
# and behaves sensibly in the IEEE base case: total load matches, the power
# flow converges, voltages are in a believable range.
# =============================================================================
def peak_check(feeder):
    ft.load_feeder(load_mult=1.0, feeder=feeder)
    s = ft.get_feeder_summary()
    r = ft.check_limits(converged=ft.solve())
    print(f"  {s['buses']} buses ({s['pv_buses']} PV buses), {s['loads']} loads, "
          f"{s['peak_load_kw']:,.0f} kW / {s['peak_load_kvar']:,.0f} kvar at peak")
    if feeder == "ieee123" and abs(s["peak_load_kw"] - ieee123_data.EXPECTED_LOAD_KW) > 1:
        print(f"  WARNING: expected {ieee123_data.EXPECTED_LOAD_KW:,.0f} kW of load; "
              "the model may not have loaded completely")
    if "max_v_pu" in r:
        print(f"  Peak load: voltages {r['min_v_pu']:.3f}-{r['max_v_pu']:.3f} pu, "
              f"highest loading {r['max_loading_pct']:.0f}% on {r['max_loading_element']}")
    if r["violations"]:
        kinds = pd.Series([v["type"] for v in r["violations"]]).value_counts().to_dict()
        print(f"  Note: {len(r['violations'])} violations at PEAK load {kinds}. These are "
              "properties of the IEEE case itself; studies run at 25% load.")


# =============================================================================
# SECTION 2 - The sweep: every bus x every mitigation
# -----------------------------------------------------------------------------
# find_hosting_capacity() (feeder_tools.py) does the work for one bus and one
# mitigation. This loop calls it for every combination, prints progress with
# a time estimate, and stores one row per (bus, mitigation).
# =============================================================================
def run_sweep(feeder):
    ft.load_feeder(feeder=feeder)
    buses = ft.list_pv_buses()
    phases = {b: len(ft.get_bus_info(b)["phases"]) for b in buses}
    if args.quick and feeder == "ieee123":
        buses = [b for b in buses if phases[b] == 3]
    total = len(buses) * len(MITIGATION_ORDER)
    print(f"  {len(buses)} buses x {len(MITIGATION_ORDER)} mitigations = {total} searches")

    rows, t0, done = [], time.time(), 0
    for bus in buses:
        for m in MITIGATION_ORDER:
            r = ft.find_hosting_capacity(
                bus, feeder=feeder, mitigation=m,
                max_kw=MAX_KW[feeder] * MAX_KW_MULT.get(m, 1))
            r["phases"] = phases[bus]
            rows.append(r)
            done += 1
        eta = (time.time() - t0) / done * (total - done)
        base = next(x for x in rows if x["bus"] == bus and x["mitigation"] == "none")
        print(f"  bus {bus:>5} ({phases[bus]}-ph) baseline {base['hc_kw']:>5} kW "
              f"[{base['limit']}]   {done}/{total} done, ~{eta / 60:.1f} min left")

    df = pd.DataFrame(rows)
    df.to_csv(OUT / f"mitigations_{feeder}.csv", index=False)
    print(f"  {df['n_simulations'].sum():,} power flows in {(time.time() - t0) / 60:.1f} min. "
          f"Saved outputs/mitigations_{feeder}.csv")
    return df


# =============================================================================
# SECTION 3 - Compare each mitigation with the baseline
# -----------------------------------------------------------------------------
# Reshape to one row per bus, one column per mitigation, then compute the
# % change from the baseline. Also pick each bus's "cheapest effective" fix:
# the first mitigation in cost order that adds at least 10%. This becomes the
# answer key for user story 4 ("recommend the least invasive mitigation").
# =============================================================================
def compare(df, feeder):
    hc = df.pivot(index="bus", columns="mitigation", values="hc_kw")[MITIGATION_ORDER]
    base = df[df["mitigation"] == "none"].set_index("bus")
    pct = hc.div(hc["none"].replace(0, np.nan), axis=0).sub(1).mul(100)

    best = []
    for bus in hc.index:
        pick = next((m for m in MITIGATION_ORDER[1:]
                     if pct.loc[bus, m] >= EFFECTIVE_GAIN_PCT), "none effective")
        best.append({"bus": bus, "phases": base.loc[bus, "phases"],
                     "baseline_kw": hc.loc[bus, "none"],
                     "baseline_limit": base.loc[bus, "limit"],
                     "cheapest_effective": pick,
                     "hc_with_it_kw": hc.loc[bus, pick] if pick in hc else None,
                     **{f"{m}_kw": hc.loc[bus, m] for m in MITIGATION_ORDER[1:]}})
    best = pd.DataFrame(best).sort_values("baseline_kw", ascending=False)
    best.to_csv(OUT / f"best_mitigation_{feeder}.csv", index=False)

    print(f"\n  Cheapest mitigation adding >= {EFFECTIVE_GAIN_PCT}% "
          f"(count of buses), by what limited the bus:")
    print(pd.crosstab(best["baseline_limit"], best["cheapest_effective"]).to_string())
    print(f"  Saved outputs/best_mitigation_{feeder}.csv")
    return hc, pct, base


# =============================================================================
# SECTION 4 - Figure 6: every bus x every mitigation (13-node)
# -----------------------------------------------------------------------------
# A table with color. Each cell shows the hosting capacity in kW; its color
# shows the % change from the baseline column: green = more solar fits,
# red = LESS solar fits, gray = no change. Rows are sorted by baseline.
# The (V)/(T) after each bus says what limited it with no mitigation.
# =============================================================================
def fig6_heatmap(hc, pct, base):
    order = hc["none"].sort_values(ascending=False).index
    hc, pct = hc.loc[order], pct.loc[order].fillna(0)
    cmap = LinearSegmentedColormap.from_list(
        "div", ["#c43b3a", "#f3c7c3", "#f1efe8", "#a8e0c9", "#0f8a63"])
    fig, ax = plt.subplots(figsize=(10, 0.5 * len(hc) + 2))
    ax.imshow(pct.clip(-100, 100).values, cmap=cmap, vmin=-100, vmax=100, aspect="auto")
    for i, bus in enumerate(hc.index):
        for j, m in enumerate(MITIGATION_ORDER):
            p = pct.loc[bus, m]
            text = f"{hc.loc[bus, m]:,.0f}" + ("" if m == "none" else f"\n{p:+.0f}%")
            ax.text(j, i, text, ha="center", va="center", fontsize=8.5,
                    color="white" if abs(p) > 65 else INK, linespacing=1.1)
    ax.set_xticks(range(len(MITIGATION_ORDER)))
    ax.set_xticklabels([MITIGATION_LABELS[m] for m in MITIGATION_ORDER])
    ax.xaxis.tick_top()
    ax.set_yticks(range(len(hc)))
    tag = {"overvoltage": "V", "undervoltage": "U", "thermal": "T",
           "non-convergence": "N", "none": "-"}
    ax.set_yticklabels([f"{b}  ({tag.get(base.loc[b, 'limit'], '?')})" for b in hc.index])
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_xticks(np.arange(-0.5, len(MITIGATION_ORDER)), minor=True)
    ax.set_yticks(np.arange(-0.5, len(hc)), minor=True)
    ax.grid(which="minor", color="white", linewidth=2)
    ax.tick_params(which="minor", length=0)
    ax.set_title("Hosting capacity (kW) with each mitigation, IEEE 13-node feeder\n"
                 "(V) = voltage-limited, (T) = thermal-limited with no mitigation. "
                 "Green = more solar fits, red = less.",
                 loc="left", color=INK, fontsize=11, pad=12)
    fig.tight_layout()
    fig.savefig(OUT / "fig6_mitigations_ieee13.png", dpi=200)
    plt.close(fig)
    print("Saved outputs/fig6_mitigations_ieee13.png")


# =============================================================================
# SECTION 5 - Figure 7: what each mitigation does, by limit type
# -----------------------------------------------------------------------------
# The key insight in one chart. Buses are split by what limited them with no
# mitigation. Each bar is the MEDIAN % change in hosting capacity across those
# buses. Expect: reactive-power fixes (PF, volt-VAR) help voltage-limited
# buses but not thermal-limited ones; export limits and batteries help both.
# One panel per feeder, same y-axis so they can be compared.
# =============================================================================
def fig7_summary(results):
    fig, axes = plt.subplots(1, len(results), figsize=(6.2 * len(results), 5.2),
                             sharey=True, squeeze=False)
    mits = MITIGATION_ORDER[1:]
    x = np.arange(len(mits))
    for ax, (feeder, (hc, pct, base)) in zip(axes[0], results.items()):
        handles = []
        for k, (limit, color) in enumerate(LIMIT_COLORS.items()):
            buses = base.index[base["limit"] == limit]
            if len(buses) == 0:
                continue
            med = pct.loc[buses, mits].median()
            bars = ax.bar(x + (k - 0.5) * 0.38, med.values, width=0.36, color=color,
                          edgecolor="white", linewidth=1.5, zorder=3)
            for b, v in zip(bars, med.values):
                ax.text(b.get_x() + b.get_width() / 2, v + (2 if v >= 0 else -2),
                        f"{v:+.0f}%", ha="center", va="bottom" if v >= 0 else "top",
                        fontsize=9, color=INK_MUTED)
            handles.append(Line2D([], [], marker="s", linestyle="", markersize=10,
                                  color=color, label=f"{limit.capitalize()}-limited "
                                                     f"buses (n={len(buses)})"))
        ax.axhline(0, color=INK_MUTED, linewidth=1)
        ax.set_xticks(x)
        ax.set_xticklabels([MITIGATION_LABELS[m] for m in mits])
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(axis="x", length=0)
        ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.0),
                  frameon=False, fontsize=9)
        ax.set_title(f"IEEE {feeder[4:]}-node feeder", loc="left", color=INK, pad=48)
    axes[0][0].set_ylabel("Change in hosting capacity\n(median across buses)")
    axes[0][0].yaxis.set_major_formatter(lambda v, _: f"{v:+.0f}%")
    fig.suptitle("Which mitigation helps depends on what limits the bus",
                 x=0.01, ha="left", color=INK, fontsize=13)
    fig.tight_layout()
    fig.savefig(OUT / "fig7_mitigation_summary.png", dpi=200)
    plt.close(fig)
    print("Saved outputs/fig7_mitigation_summary.png")


# =============================================================================
# SECTION 6 - Figure 8: map of the 123-node feeder
# -----------------------------------------------------------------------------
# Drawn from the official bus coordinates. Darker = more solar fits.
# Circles = voltage-limited, squares = thermal-limited. Gray dots are buses
# that weren't studied (substation, regulators, or skipped in --quick mode).
# =============================================================================
def fig8_map(hc, base):
    coords = ieee123_data.load_bus_coords()
    ft.load_feeder(feeder="ieee123")
    fig, ax = plt.subplots(figsize=(10, 9))
    for a, b, kind in ft.get_feeder_edges():
        if a in coords and b in coords:
            (x1, y1), (x2, y2) = coords[a], coords[b]
            ax.plot([x1, x2], [y1, y2], color="#b9b7ae", linewidth=1.2, zorder=1)

    cmap = LinearSegmentedColormap.from_list("seq", ["#e3e0fb", "#9085e9", "#3b2e9e"])
    vmax = hc["none"].max()
    studied = [b for b in hc.index if b in coords]
    for limit, marker in (("overvoltage", "o"), ("thermal", "s")):
        bs = [b for b in studied if base.loc[b, "limit"] == limit]
        if bs:
            ax.scatter([coords[b][0] for b in bs], [coords[b][1] for b in bs],
                       c=[hc.loc[b, "none"] for b in bs], cmap=cmap, vmin=0, vmax=vmax,
                       marker=marker, s=60, edgecolor="white", linewidth=0.8, zorder=3)
    others = [b for b in coords if b not in hc.index and not b.endswith("_open")]
    ax.scatter([coords[b][0] for b in others], [coords[b][1] for b in others],
               s=12, color="#c9c7bd", zorder=2)
    if "150" in coords:
        ax.annotate("substation (150)", coords["150"], xytext=(8, 8),
                    textcoords="offset points", fontsize=9, color=INK_MUTED)
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=plt.Normalize(0, vmax))
    cb = fig.colorbar(sm, ax=ax, shrink=0.6, pad=0.02)
    cb.set_label("Hosting capacity, no mitigation (kW)")
    cb.outline.set_visible(False)
    ax.legend(handles=[
        Line2D([], [], marker="o", linestyle="", color="#9085e9", markersize=8,
               label="Voltage-limited"),
        Line2D([], [], marker="s", linestyle="", color="#9085e9", markersize=8,
               label="Thermal-limited"),
        Line2D([], [], marker="o", linestyle="", color="#c9c7bd", markersize=5,
               label="Not studied")], loc="lower left", frameon=False, fontsize=9)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("Hosting capacity across the IEEE 123-node feeder (25% of peak load)",
                 loc="left", color=INK)
    fig.tight_layout()
    fig.savefig(OUT / "fig8_ieee123_map.png", dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("Saved outputs/fig8_ieee123_map.png")


# =============================================================================
# SECTION 7 - Run it
# =============================================================================
results = {}
for feeder in FEEDER_LIST:
    print("\n" + "=" * 72)
    print(f"{feeder.upper()}: hosting capacity with mitigations "
          f"({ft.STUDY_LOAD_MULT:.0%} of peak load)")
    print("=" * 72)
    if args.plot_only:
        df = pd.read_csv(OUT / f"mitigations_{feeder}.csv", dtype={"bus": str})
    else:
        peak_check(feeder)
        df = run_sweep(feeder)
    results[feeder] = compare(df, feeder)

print()
if "ieee13" in results:
    fig6_heatmap(*results["ieee13"])
fig7_summary(results)
if "ieee123" in results:
    hc123, _, base123 = results["ieee123"]
    fig8_map(hc123, base123)
print("\nDone.")
