"""
Sprint 2: Brute-force hosting capacity at every bus of the IEEE 13-node feeder
==============================================================================

EC601 Product Design in ECE - Emiliano Valencia-Donohue

For every bus where solar could connect, find the largest PV system that
causes no voltage AND no thermal violation, and record which limit stopped it.

Why "brute force": it simply tries PV sizes step by step at every bus. It is
slow but certain, which makes its answers the ground truth the AI agent will
be graded against in Sprints 3-4.

How to run (from this folder):
    python3 sprint2_brute_force.py

Outputs (in the outputs/ folder):
    hosting_capacity_by_bus.csv   one row per bus: capacity, limit, location
    fig4_hc_by_bus.png            bar chart, colored by limiting constraint
    fig5_feeder_map.png           feeder one-line map, colored the same way
"""

# =============================================================================
# SECTION 0 - Imports and settings
# =============================================================================
import time
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.lines import Line2D

import feeder_tools as ft
from ieee13_data import BUS_LAYOUT, FEEDER_EDGES

OUT = Path(__file__).resolve().parent / "outputs"
OUT.mkdir(exist_ok=True)

# One color per limiting constraint, used in both figures.
LIMIT_COLORS = {
    "overvoltage": "#2a78d6",      # blue
    "thermal": "#eb6834",          # orange
    "non-convergence": "#6250d6",  # violet
    "undervoltage": "#1baf7a",     # aqua
    "none": "#a3a29c",             # gray: no limit found up to the search cap
}
LIMIT_LABELS = {
    "overvoltage": "Limited by overvoltage (> 1.05 pu)",
    "thermal": "Limited by thermal overload (> 100% of rating)",
    "non-convergence": "Power flow did not converge",
    "undervoltage": "Limited by undervoltage (< 0.95 pu)",
    "none": "No limit found up to search cap",
}
INK, INK_MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"
plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": INK_MUTED, "axes.labelcolor": INK,
    "xtick.color": INK_MUTED, "ytick.color": INK_MUTED,
    "axes.spines.top": False, "axes.spines.right": False,
})


# =============================================================================
# SECTION 1 - Run the sweep
# -----------------------------------------------------------------------------
# find_hosting_capacity() does all the work for one bus (see feeder_tools.py).
# Here we just call it for every PV bus and collect the answers in a table.
# Each bus takes a few dozen power flows, so the whole feeder takes about a
# minute.
# =============================================================================
print("=" * 72)
print(f"Brute-force hosting capacity, IEEE 13-node feeder, "
      f"{ft.STUDY_LOAD_MULT:.0%} of peak load")
print(f"Limits: voltage {ft.V_MIN_PU}-{ft.V_MAX_PU} pu, "
      f"thermal {ft.THERMAL_LIMIT_PCT:.0f}% of rating")
print("=" * 72)

ft.load_feeder()
buses = ft.list_pv_buses()
phase_count = {b: len(ft.get_bus_info(b)["phases"]) for b in buses}

results = []
t0 = time.time()
for bus in buses:
    r = ft.find_hosting_capacity(bus)
    r["phases"] = phase_count[bus]
    results.append(r)
    print(f"  bus {bus:>4} ({r['phases']}-ph): {r['hc_kw']:>5} kW   "
          f"limit: {r['limit']:<12} at {r['limit_element']:<16} "
          f"({r['n_simulations']} power flows)")
elapsed = time.time() - t0

table = pd.DataFrame(results)[[
    "bus", "phases", "hc_kw", "limit", "limit_element",
    "max_v_pu_at_hc", "max_loading_pct_at_hc", "n_simulations", "note",
]].sort_values("hc_kw", ascending=False)
table.to_csv(OUT / "hosting_capacity_by_bus.csv", index=False)

total_sims = table["n_simulations"].sum()
print(f"\n{len(table)} buses, {total_sims} power flows, {elapsed:.0f} s")
print("Limiting constraint count:", table["limit"].value_counts().to_dict())
print("Saved outputs/hosting_capacity_by_bus.csv")


# =============================================================================
# SECTION 2 - Figure 4: hosting capacity by bus
# -----------------------------------------------------------------------------
# One bar per bus, longest at the top. Color = which limit stopped it.
# The text after each bar names the exact node or line that hit the limit.
# =============================================================================
fig, ax = plt.subplots(figsize=(10, 0.45 * len(table) + 1.6))
plot = table.iloc[::-1]                       # largest at the top
ylabels = [f"{b}  ({p}-ph)" for b, p in zip(plot["bus"], plot["phases"])]
ax.barh(ylabels, plot["hc_kw"], height=0.62,
        color=[LIMIT_COLORS[x] for x in plot["limit"]],
        edgecolor="white", linewidth=2, zorder=3)
xmax = table["hc_kw"].max()
for y, (kw, el) in enumerate(zip(plot["hc_kw"], plot["limit_element"])):
    ax.text(kw + xmax * 0.01, y, f"{kw:,} kW   {el}", va="center",
            fontsize=9, color=INK_MUTED)
ax.set_xlim(0, xmax * 1.45)
ax.set_xlabel("Hosting capacity (kW of PV before the first violation)")
ax.grid(axis="x", color=GRID, linewidth=0.8)
ax.set_axisbelow(True)
ax.tick_params(axis="y", length=0)
present = [k for k in LIMIT_COLORS if k in set(table["limit"])]
ax.legend(handles=[Line2D([], [], marker="s", linestyle="", markersize=10,
                          color=LIMIT_COLORS[k], label=LIMIT_LABELS[k]) for k in present],
          loc="lower right", frameon=False, fontsize=9)
ax.set_title(f"Hosting capacity at every bus, IEEE 13-node feeder "
             f"({ft.STUDY_LOAD_MULT:.0%} of peak load)", loc="left", color=INK)
fig.tight_layout()
fig.savefig(OUT / "fig4_hc_by_bus.png", dpi=200)
plt.close(fig)
print("Saved outputs/fig4_hc_by_bus.png")


# =============================================================================
# SECTION 3 - Figure 5: feeder map
# -----------------------------------------------------------------------------
# The same results drawn on the feeder's one-line diagram, so you can SEE
# where solar fits: substation at the top, feeder ends at the bottom and
# sides. Each PV bus is colored by its limiting constraint and labeled with
# its hosting capacity in MW. Gray squares are buses that aren't PV sites.
# =============================================================================
fig, ax = plt.subplots(figsize=(9, 8))
edge_style = {"line": "-", "switch": ":", "transformer": "--", "regulator": "-"}
for a, b, kind in FEEDER_EDGES:
    (x1, y1), (x2, y2) = BUS_LAYOUT[a], BUS_LAYOUT[b]
    ax.plot([x1, x2], [y1, y2], color=INK_MUTED, linewidth=1.6,
            linestyle=edge_style[kind], zorder=1)
    if kind in ("switch", "transformer"):
        ax.text((x1 + x2) / 2 + 0.08, (y1 + y2) / 2 + 0.08, kind,
                fontsize=8, color=INK_MUTED)

by_bus = table.set_index("bus")
for bus, (x, y) in BUS_LAYOUT.items():
    if bus in by_bus.index:
        r = by_bus.loc[bus]
        ax.scatter(x, y, s=520, color=LIMIT_COLORS[r["limit"]],
                   edgecolor="white", linewidth=2, zorder=3)
        ax.text(x + 0.14, y - 0.2, f"{bus}\n{r['hc_kw'] / 1000:.2f} MW",
                ha="left", va="top", fontsize=9.5, color=INK, linespacing=1.1)
    else:
        ax.scatter(x, y, s=140, marker="s", color="#d3d1c7", zorder=3)
        name = {"650": "650  substation", "rg60": "RG60  regulator output",
                "670": "670  (modeling point)"}.get(bus, bus)
        ax.text(x + 0.18, y, name, va="center", fontsize=9, color=INK_MUTED)
ax.set_xlim(-0.6, 5.1)
ax.set_ylim(0.2, 6.5)
ax.axis("off")
ax.legend(handles=[Line2D([], [], marker="o", linestyle="", markersize=11,
                          color=LIMIT_COLORS[k], label=LIMIT_LABELS[k]) for k in present],
          loc="upper right", frameon=False, fontsize=9)
ax.set_title("Where can solar connect? Hosting capacity on the IEEE 13-node feeder",
             loc="left", color=INK)
fig.tight_layout()
fig.savefig(OUT / "fig5_feeder_map.png", dpi=200)
plt.close(fig)
print("Saved outputs/fig5_feeder_map.png")
print("\nDone.")
