"""
Sprint 4: Time-series (QSTS) hosting capacity
=============================================

EC601 Product Design in ECE - Emiliano Valencia-Donohue

Question this script answers: do the snapshot results for export limiting and
batteries (Sprint 3, Figure 7) survive a whole day?

In the snapshot study the battery is always caught mid-charge, so it always
soaks up 50% of the PV, and the export limit's +43% comes straight from
1 / 0.7. Both are true by construction. Here every case is a full day of
15-minute steps (timeseries_tools.py): the battery can fill up before noon,
and the export limit's cost shows up as solar energy thrown away.

For every PV bus it finds the DAILY hosting capacity (no violation at any
daylight step) with each mitigation, and compares it with the snapshot.

How to run (from this folder):
    python sprint4_timeseries.py                       13-node, all buses (roughly 10-30 min)
    python sprint4_timeseries.py --buses 633 646 675   just these buses (a few minutes)
    python sprint4_timeseries.py --plot-only           redraw figures from saved CSVs
    python sprint4_timeseries.py --feeder ieee123 --buses 13 60 83   123-node buses (slow)

Needs outputs/mitigations_<feeder>.csv from sprint3_mitigations.py (the snapshot
results it compares against).

Outputs (in outputs/):
    timeseries_hc_<feeder>.csv            daily hosting capacity per bus per mitigation
    timeseries_vs_snapshot_<feeder>.csv   daily vs snapshot, side by side, with % gains
    timeseries_example_<feeder>.csv       every step of the example-bus days in the figures
    fig9_battery_day_<feeder>.png         one bus over a day: why the battery result changes
    fig10_export_limit_day_<feeder>.png   one bus over a day: what export limiting throws away
    fig11_snapshot_vs_timeseries_<feeder>.png   median gain per mitigation, snapshot vs day,
                                          split by voltage- vs thermal-limited buses
    timeseries_taps_<feeder>.csv          bus 646 voltage and regulator tap, day vs snapshots
    fig12_regulator_memory_<feeder>.png   why voltage-limited buses lose hosting capacity over a day
"""

# =============================================================================
# SECTION 0 - Imports, settings, command-line options
# =============================================================================
import argparse
import time
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import opendssdirect as dss
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

import feeder_tools as ft
import timeseries_tools as ts

OUT = Path(__file__).resolve().parent / "outputs"
OUT.mkdir(exist_ok=True)

parser = argparse.ArgumentParser(description="Sprint 4 time-series hosting capacity study")
parser.add_argument("--feeder", choices=["ieee13", "ieee123"], default="ieee13")
parser.add_argument("--buses", nargs="+", help="only study these buses")
parser.add_argument("--example-bus", default=None,
                    help="bus drawn in Figures 9-10 (default: 633 on the 13-node feeder)")
parser.add_argument("--plot-only", action="store_true",
                    help="skip the simulations; redraw figures from saved CSVs")
args = parser.parse_args()
FEEDER = args.feeder

# Search ceilings, as in Sprint 3: export limits and batteries let more panels
# connect than the wires can carry, so their search goes twice as high.
MAX_KW = {"ieee13": 8000, "ieee123": 5000}
MAX_KW_MULT = {"export_limit": 2, "battery_solar": 2, "battery_capped": 2,
               "battery_capped_empty": 2}

LABELS = {
    "fixed_pf": "Fixed PF 0.95",
    "volt_var": "Volt-VAR",
    "export_limit": "Export limit 70%",
    "battery_solar": "Battery: charges from\nall solar until full",
    "battery_capped": "Battery: charges only\nsolar above the cap",
    "battery_capped_empty": "Battery: above the cap,\nstarts the day empty",
}

# Colors: same family as Sprints 2-3.
INK, INK_MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"
C_SNAPSHOT, C_DAY = "#c9c7bd", "#2a78d6"
C_SUN, C_SOLAR_RULE, C_CAPPED_RULE = "#f2c14e", "#eb6834", "#2a78d6"
plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": INK_MUTED, "axes.labelcolor": INK,
    "xtick.color": INK_MUTED, "ytick.color": INK_MUTED,
    "axes.spines.top": False, "axes.spines.right": False,
})


# =============================================================================
# SECTION 1 - The study day, and a no-PV check
# -----------------------------------------------------------------------------
# Print the two profiles, then run the whole day (all 96 steps, night too)
# with no PV. If the feeder already violates a limit somewhere in the day,
# every hosting capacity would be meaningless, so we want to know first.
# =============================================================================
def day_check(feeder):
    sun, load = ts.solar_profile(), ts.load_profile()
    hours = ts.step_hours()
    lit = np.flatnonzero(sun > 0)
    dt = ts.STEP_MIN / 60
    print(f"  Study day: June 21, Boston, clear sky, {ts.STEP_MIN}-min steps")
    print(f"  Sun up {ts.clock(hours[lit[0]])}-{ts.clock(hours[lit[-1]])} "
          f"({len(lit)} daylight steps); {sun.sum() * dt:.2f} kWh per kW of panels")
    print(f"  Load: {load.min():.2f}-{load.max():.2f} x peak; "
          f"{load[hours == 12.0][0]:.2f} at 12:00 (the snapshot condition)")

    ft.load_feeder(load_mult=load[0], feeder=feeder)
    bad = []                                   # (time, worst violation, sun is up)
    vmin, vmax, imax = 9.0, 0.0, 0.0
    for t, m, s in zip(hours, load, sun):
        dss.Text.Command(f"Set LoadMult={m:.5f}")
        r = ft.check_limits(converged=ft.solve())
        if not r["ok"]:
            bad.append((ts.clock(t), r["violations"][0], s > 0))
        if "max_v_pu" in r:
            vmin, vmax = min(vmin, r["min_v_pu"]), max(vmax, r["max_v_pu"])
            imax = max(imax, r["max_loading_pct"])
    print(f"  No-PV day: voltages {vmin:.3f}-{vmax:.3f} pu, highest loading {imax:.0f}%")
    if bad:
        n_day = sum(b[2] for b in bad)
        print(f"  Note: {len(bad)} steps violate a limit with NO PV "
              f"({n_day} in daylight), first at {bad[0][0]}: {bad[0][1]}")
        if n_day:
            print("  WARNING: daylight violations with no PV make daily hosting capacity 0.")


# =============================================================================
# SECTION 2 - The sweep: every bus x every mitigation, over a day
# -----------------------------------------------------------------------------
# "none" runs first at each bus, because the capped batteries need its answer:
# they only charge the solar above what the bus can take with no mitigation.
# =============================================================================
def run_sweep(feeder):
    ft.load_feeder(feeder=feeder)
    buses = [b.lower() for b in args.buses] if args.buses else ft.list_pv_buses()
    total = len(buses) * len(ts.TS_MITIGATION_ORDER)
    print(f"  {len(buses)} buses x {len(ts.TS_MITIGATION_ORDER)} mitigations = {total} searches")

    rows, t0, done = [], time.time(), 0
    for bus in buses:
        cap = None
        for m in ts.TS_MITIGATION_ORDER:
            r = ts.find_daily_hc(bus, m, feeder=feeder,
                                 export_cap_kw=cap if m.startswith("battery_capped") else None,
                                 max_kw=MAX_KW[feeder] * MAX_KW_MULT.get(m, 1))
            if m == "none":
                cap = ts.export_cap_kw(r["daily_hc_kw"], r["fail_time"])
            rows.append(r)
            done += 1
        eta = (time.time() - t0) / done * (total - done)
        base = rows[-len(ts.TS_MITIGATION_ORDER)]
        print(f"  bus {bus:>5}  no mitigation {base['daily_hc_kw']:>5} kW "
              f"(limited at {base['fail_time']}, battery cap {cap} kW)  "
              f"{done}/{total} done, ~{eta / 60:.1f} min left")

    df = pd.DataFrame(rows)
    df.to_csv(OUT / f"timeseries_hc_{feeder}.csv", index=False)
    print(f"  {df['n_power_flows'].sum():,} power flows in {(time.time() - t0) / 60:.1f} min. "
          f"Saved outputs/timeseries_hc_{feeder}.csv")
    return df


# =============================================================================
# SECTION 3 - Compare with the snapshot
# -----------------------------------------------------------------------------
# One row per bus and mitigation: snapshot HC, daily HC, and each one's % gain
# over its OWN no-mitigation baseline (snapshot vs snapshot, day vs day).
# =============================================================================
def compare(daily, feeder):
    snap_file = OUT / f"mitigations_{feeder}.csv"
    if not snap_file.exists():
        raise SystemExit(f"Missing {snap_file.name}: run sprint3_mitigations.py first.")
    snap = pd.read_csv(snap_file, dtype={"bus": str})
    snap = snap.pivot(index="bus", columns="mitigation", values="hc_kw")

    daily = daily.copy()
    daily["bus"] = daily["bus"].astype(str)
    day_base = daily[daily["mitigation"] == "none"].set_index("bus")["daily_hc_kw"]
    rows = []
    for _, r in daily.iterrows():
        bus, m = r["bus"], r["mitigation"]
        s_m = ts.TS_MITIGATIONS[m]["snapshot"]
        s_hc, s_base = snap.loc[bus, s_m], snap.loc[bus, "none"]
        rows.append({
            "bus": bus, "mitigation": m, "snapshot_mitigation": s_m,
            "snapshot_hc_kw": s_hc, "daily_hc_kw": r["daily_hc_kw"],
            "snapshot_gain_pct": 100 * (s_hc / s_base - 1) if s_base else np.nan,
            "daily_gain_pct": (100 * (r["daily_hc_kw"] / day_base[bus] - 1)
                               if day_base[bus] else np.nan),
            "daily_limit": r["limit"], "daily_limit_element": r["limit_element"],
            "fail_time": r["fail_time"],
            "curtailed_pct_at_hc": r["curtailed_pct_at_hc"],
            "battery_full_time_at_hc": r["battery_full_time_at_hc"],
        })
    cmp_df = pd.DataFrame(rows)
    cmp_df.to_csv(OUT / f"timeseries_vs_snapshot_{feeder}.csv", index=False)

    base = cmp_df[cmp_df["mitigation"] == "none"]
    diff = 100 * (base["daily_hc_kw"] / base["snapshot_hc_kw"] - 1)
    print(f"\n  Check: no-mitigation daily HC vs snapshot HC, median {diff.median():+.1f}% "
          f"(range {diff.min():+.1f}% to {diff.max():+.1f}%).")
    print("  Should be near 0: 12:00 is the snapshot condition. Small differences come")
    print("  from regulator taps carried over from earlier in the day.")
    print("\n  Median gain over no mitigation (all buses):")
    print(f"  {'mitigation':<22}{'snapshot':>10}{'daily':>10}   other")
    for m in ts.TS_MITIGATION_ORDER[1:]:
        g = cmp_df[cmp_df["mitigation"] == m]
        extra = ""
        if m == "export_limit":
            extra = f"solar energy curtailed at HC: median {g['curtailed_pct_at_hc'].median():.0f}%"
        print(f"  {m:<22}{g['snapshot_gain_pct'].median():>+9.0f}%"
              f"{g['daily_gain_pct'].median():>+9.0f}%   {extra}")
    print(f"  Saved outputs/timeseries_vs_snapshot_{feeder}.csv")
    return cmp_df


# =============================================================================
# SECTION 4 - Example days for the figures
# -----------------------------------------------------------------------------
# At the example bus, simulate full days (no early stop):
#   * both battery rules at the SNAPSHOT battery hosting capacity, i.e. the
#     size the snapshot study says is fine;
#   * export limiting at its daily hosting capacity, to measure curtailment.
# =============================================================================
def example_days(feeder, daily, bus):
    snap = pd.read_csv(OUT / f"mitigations_{feeder}.csv", dtype={"bus": str})
    snap_batt = int(snap[(snap["bus"] == bus) & (snap["mitigation"] == "storage")]["hc_kw"].iloc[0])
    d = daily[daily["bus"].astype(str) == bus].set_index("mitigation")
    fail = d.loc["none", "fail_time"]
    cap = ts.export_cap_kw(int(d.loc["none", "daily_hc_kw"]),
                           fail if isinstance(fail, str) else None)
    exp_kw = int(d.loc["export_limit", "daily_hc_kw"])

    cases = [("battery_solar", snap_batt), ("battery_capped", snap_batt),
             ("export_limit", exp_kw)]
    frames = []
    for m, kw in cases:
        r = ts.run_day(bus, kw, m, feeder=feeder, export_cap_kw=cap)
        s = r["steps"].assign(case=m, bus=bus, pv_kw=kw, export_cap_kw=cap)
        frames.append(s)
        msg = "passes" if r["passes"] else (f"FAILS from {r['first_fail_time']} "
                                            f"({r['violation_hours']:.2f} h of violations)")
        extra = (f", battery full at {r['battery_full_time']}" if r["battery_full_time"]
                 else "")
        if m == "export_limit":
            extra = f", {r['curtailed_pct']:.1f}% of solar energy curtailed"
        print(f"  bus {bus}, {kw:,} kW, {m}: {msg}{extra}")
    steps = pd.concat(frames, ignore_index=True)
    steps.to_csv(OUT / f"timeseries_example_{feeder}.csv", index=False)
    print(f"  Saved outputs/timeseries_example_{feeder}.csv")
    return steps


# =============================================================================
# SECTION 5 - Figure 9: the battery over one day
# -----------------------------------------------------------------------------
# Top: solar available, and what actually goes into the feeder under each
# battery rule, against the dashed line of what the bus can take.
# Bottom: how full each battery is. Shaded = a limit is violated.
# =============================================================================
def _mark_violations(ax, s, y_col, color):
    """Draw a thick halo over the steps of a line where a limit is violated."""
    bad = s[y_col].where(~s["ok"].astype(bool))
    ax.plot(s["time_h"], bad, color=color, linewidth=9, alpha=0.3, solid_capstyle="round",
            zorder=2)


def fig9_battery_day(steps, feeder):
    sol = steps[steps["case"] == "battery_solar"]
    cap_case = steps[steps["case"] == "battery_capped"]
    bus, kw, cap = sol["bus"].iloc[0], int(sol["pv_kw"].iloc[0]), sol["export_cap_kw"].iloc[0]

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 7.2), sharex=True,
                                   gridspec_kw={"height_ratios": [2, 1]})
    _mark_violations(ax1, sol, "to_grid_kw", C_SOLAR_RULE)
    _mark_violations(ax1, cap_case, "to_grid_kw", C_CAPPED_RULE)
    _mark_violations(ax2, sol, "soc_pct", C_SOLAR_RULE)
    _mark_violations(ax2, cap_case, "soc_pct", C_CAPPED_RULE)

    ax1.fill_between(sol["time_h"], sol["pv_available_kw"], color=C_SUN, alpha=0.45,
                     linewidth=0, label=f"Solar available ({kw:,} kW of panels)")
    ax1.plot(sol["time_h"], sol["to_grid_kw"], color=C_SOLAR_RULE, linewidth=2.2,
             label="Into the feeder: battery charges from all solar until full")
    ax1.plot(cap_case["time_h"], cap_case["to_grid_kw"], color=C_CAPPED_RULE, linewidth=2.2,
             label="Into the feeder: battery charges only solar above the cap")
    ax1.axhline(cap, color=INK, linestyle="--", linewidth=1.2)
    ax1.text(sol["time_h"].iloc[-1] + 0.2, cap, f"Export cap\n{cap:,.0f} kW",
             va="center", fontsize=9, color=INK)
    ax1.set_ylabel("kW")
    ax1.grid(axis="y", color=GRID, linewidth=0.8)
    ax1.set_axisbelow(True)
    handles, _ = ax1.get_legend_handles_labels()
    handles.append(Line2D([], [], color=INK_MUTED, linewidth=9, alpha=0.3,
                          label="Thick halo = a limit is violated at that step"))
    ax1.legend(handles=handles, loc="upper left", frameon=False, fontsize=9)

    ax2.plot(sol["time_h"], sol["soc_pct"], color=C_SOLAR_RULE, linewidth=2.2)
    ax2.plot(cap_case["time_h"], cap_case["soc_pct"], color=C_CAPPED_RULE, linewidth=2.2)
    ax2.axhline(100, color=INK_MUTED, linewidth=0.8, linestyle=":")
    ax2.set_ylim(0, 105)
    ax2.set_ylabel("Battery full (%)")
    ax2.grid(axis="y", color=GRID, linewidth=0.8)
    ax2.set_axisbelow(True)
    ticks = np.arange(6, 20, 2)
    ax2.set_xlim(5.5, 20)
    ax2.set_xticks(ticks)
    ax2.set_xticklabels([f"{t:02d}:00" for t in ticks])
    ax2.set_xlabel("Solar time, June 21 (clear sky)")

    batt_kw = ft.STORAGE_FRACTION * kw
    fig.suptitle(f"Bus {bus}: {kw:,} kW of PV + {batt_kw:,.0f} kW / "
                 f"{batt_kw * ft.STORAGE_HOURS:,.0f} kWh battery, the size the snapshot study allows",
                 x=0.01, ha="left", color=INK, fontsize=12)
    fig.tight_layout()
    name = f"fig9_battery_day_{feeder}.png"
    fig.savefig(OUT / name, dpi=200)
    plt.close(fig)
    print(f"Saved outputs/{name}")


# =============================================================================
# SECTION 6 - Figure 10: what export limiting throws away
# =============================================================================
def fig10_export_day(steps, feeder):
    s = steps[steps["case"] == "export_limit"]
    bus, kw = s["bus"].iloc[0], int(s["pv_kw"].iloc[0])
    dt = ts.STEP_MIN / 60
    avail, out = s["pv_available_kw"].sum() * dt, s["pv_out_kw"].sum() * dt
    lost = avail - out

    fig, ax = plt.subplots(figsize=(10, 4.6))
    ax.fill_between(s["time_h"], s["pv_out_kw"], color=C_SUN, alpha=0.75, linewidth=0,
                    label=f"Delivered: {out:,.0f} kWh")
    ax.fill_between(s["time_h"], s["pv_out_kw"], s["pv_available_kw"], color=C_SOLAR_RULE,
                    alpha=0.55, linewidth=0,
                    label=f"Curtailed: {lost:,.0f} kWh ({100 * lost / avail:.0f}% of the day's solar)")
    ax.axhline(kw * ft.EXPORT_LIMIT_PCT / 100, color=INK, linestyle="--", linewidth=1.2)
    ax.text(s["time_h"].iloc[-1] + 0.2, kw * ft.EXPORT_LIMIT_PCT / 100,
            f"Export limit:\n{ft.EXPORT_LIMIT_PCT}% of {kw:,} kW", va="center",
            fontsize=9, color=INK)
    ax.set_xlim(5.5, 20)
    ticks = np.arange(6, 20, 2)
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{t:02d}:00" for t in ticks])
    ax.set_xlabel("Solar time, June 21 (clear sky)")
    ax.set_ylabel("kW")
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.legend(loc="upper left", frameon=False, fontsize=9)
    ax.set_title(f"Bus {bus}: {kw:,} kW of panels with a 70% export limit "
                 "(its daily hosting capacity)", loc="left", color=INK, fontsize=12)
    fig.tight_layout()
    name = f"fig10_export_limit_day_{feeder}.png"
    fig.savefig(OUT / name, dpi=200)
    plt.close(fig)
    print(f"Saved outputs/{name}")


# =============================================================================
# SECTION 7 - Figure 11: snapshot vs a whole day, by what limits the bus
# -----------------------------------------------------------------------------
# Same idea as Figure 7: buses are split by what limited them with NO
# mitigation, because reactive power only helps voltage-limited buses.
# Each method groups buses by ITS OWN baseline: snapshot bars use the snapshot
# limit (Sprint 3), day bars use the daily limit. Two buses (611, 652) are
# thermal-limited in the snapshot but voltage-limited over a day, so the
# groups differ in size; the n's are shown.
# Bars are the MEDIAN % gain over no mitigation within each group.
# =============================================================================
def fig11_compare(cmp_df, feeder):
    mits = ts.TS_MITIGATION_ORDER[1:]
    snap = pd.read_csv(OUT / f"mitigations_{feeder}.csv", dtype={"bus": str})
    snap_limit = snap[snap["mitigation"] == "none"].set_index("bus")["limit"]
    day_limit = cmp_df[cmp_df["mitigation"] == "none"].set_index("bus")["daily_limit"]
    groups = [("overvoltage", "Voltage-limited buses"), ("thermal", "Thermal-limited buses")]

    fig, axes = plt.subplots(1, 2, figsize=(13, 6.6), sharey=True)
    y = np.arange(len(mits))[::-1] * 1.0
    h = 0.36
    for ax, (lim, title) in zip(axes, groups):
        s_bus = snap_limit.index[snap_limit == lim]
        d_bus = day_limit.index[day_limit == lim]
        for yi, m in zip(y, mits):
            rows = cmp_df[cmp_df["mitigation"] == m].set_index("bus")
            sv = rows.loc[rows.index.intersection(s_bus), "snapshot_gain_pct"].median()
            dv = rows.loc[rows.index.intersection(d_bus), "daily_gain_pct"].median()
            ax.barh(yi + h / 2, sv, height=h, color=C_SNAPSHOT, zorder=3)
            ax.barh(yi - h / 2, dv, height=h, color=C_DAY, zorder=3)
            for val, yy in ((sv, yi + h / 2), (dv, yi - h / 2)):
                ax.text(val + (2 if val >= 0 else -2), yy, f"{val:+.0f}%", va="center",
                        ha="left" if val >= 0 else "right", fontsize=9, color=INK_MUTED)
        ax.axvline(0, color=INK_MUTED, linewidth=1)
        ax.set_xlim(-25, 125)
        ax.xaxis.set_major_formatter(lambda v, _: f"{v:+.0f}%")
        ax.grid(axis="x", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(axis="y", length=0)
        ax.set_xlabel("Change in hosting capacity vs no mitigation\n(median across buses)",
                      fontsize=9.5)
        ax.set_title(f"{title}\nsnapshot n={len(s_bus)}, whole day n={len(d_bus)}",
                     loc="left", color=INK, fontsize=11)
    axes[0].set_yticks(y)
    axes[0].set_yticklabels([LABELS[m] for m in mits], fontsize=10)
    curt = cmp_df[cmp_df["mitigation"] == "export_limit"]["curtailed_pct_at_hc"]
    fig.legend(handles=[Patch(color=C_SNAPSHOT, label="Snapshot (Sprint 3: one moment, full sun)"),
                        Patch(color=C_DAY, label="Whole day (15-min steps, no violation at any step)")],
               loc="upper left", bbox_to_anchor=(0.01, 0.965), ncol=2, frameon=False, fontsize=9)
    fig.suptitle(f"IEEE {feeder[4:]}-node: what each mitigation is worth over a whole day",
                 x=0.01, ha="left", color=INK, fontsize=13)
    fig.text(0.01, 0.005,
             f"Export limit: at its daily hosting capacity, {curt.median():.1f}% of the day's solar "
             f"energy is curtailed (every bus). Each method groups buses by its own no-mitigation limit.",
             fontsize=8.5, color=INK_MUTED)
    fig.tight_layout(rect=(0, 0.035, 1, 0.94))
    name = f"fig11_snapshot_vs_timeseries_{feeder}.png"
    fig.savefig(OUT / name, dpi=200)
    plt.close(fig)
    print(f"Saved outputs/{name}")


# =============================================================================
# SECTION 7b - Figure 12: the regulator remembers the morning (bus 646)
# -----------------------------------------------------------------------------
# Bus 646 with 10 kW more than its daily hosting capacity (the first size
# that fails over a day). The same day solved two ways:
#   whole day   one circuit, taps carried from step to step (QSTS)
#   snapshots   every 15-min step solved on a fresh circuit (Sprint 1-3 method)
# Top: voltage at 646.B. Bottom: tap of Reg2, the phase-B regulator.
# Why taps can differ: Reg2 holds its compensated voltage within a 2 V band
# (vreg=122 V, band=2 V on a 120 V base), but one tap step is only 0.75 V
# (0.625%). So two or three tap positions are all "in band" for the same
# conditions, and which one the regulator sits at depends on its history.
# =============================================================================
TAP_STORY = {"bus": "646", "node": "646.B", "regulator": "reg2"}


def tap_story(feeder, daily):
    if feeder != "ieee13":
        return None
    d = daily[(daily["bus"].astype(str) == TAP_STORY["bus"]) & (daily["mitigation"] == "none")]
    kw = int(d["daily_hc_kw"].iloc[0]) + 10
    day = ts.run_day(TAP_STORY["bus"], kw, feeder=feeder, watch_node=TAP_STORY["node"])["steps"]
    snaps = ts.snapshots_of_the_day(TAP_STORY["bus"], kw, TAP_STORY["node"], feeder=feeder)
    out = pd.concat([day[["time_h", "time", "v_watch_pu", "reg_taps", "ok"]].assign(method="whole day"),
                     snaps.assign(method="snapshots")], ignore_index=True)
    out["reg_tap"] = [ts.tap_of(t, TAP_STORY["regulator"]) for t in out["reg_taps"]]
    out = out.assign(bus=TAP_STORY["bus"], node=TAP_STORY["node"], pv_kw=kw)
    out.to_csv(OUT / f"timeseries_taps_{feeder}.csv", index=False)
    bad = out[(out["method"] == "whole day") & ~out["ok"].astype(bool)]
    print(f"  Bus {TAP_STORY['bus']}, {kw} kW: whole day fails at "
          f"{', '.join(bad['time']) or 'no step'}; snapshots fail at "
          f"{', '.join(out[(out['method'] == 'snapshots') & ~out['ok'].astype(bool)]['time']) or 'no step'}")
    print(f"  Saved outputs/timeseries_taps_{feeder}.csv")
    return out


def fig12_taps(taps, feeder):
    day = taps[taps["method"] == "whole day"]
    snp = taps[taps["method"] == "snapshots"]
    bus, node, kw = taps["bus"].iloc[0], taps["node"].iloc[0], int(taps["pv_kw"].iloc[0])

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6.4), sharex=True,
                                   gridspec_kw={"height_ratios": [2, 1]})
    ax1.plot(snp["time_h"], snp["v_watch_pu"], color=C_SNAPSHOT, linewidth=2.6,
             label="Snapshots: each moment solved from a fresh start")
    ax1.plot(day["time_h"], day["v_watch_pu"], color=C_DAY, linewidth=2.2,
             label="Whole day: taps carried over from the step before")
    bad = day[~day["ok"].astype(bool)]
    ax1.scatter(bad["time_h"], bad["v_watch_pu"], s=70, color=C_SOLAR_RULE, zorder=5,
                label="Violation (whole day)")
    ax1.axhline(ft.V_MAX_PU, color=INK, linestyle="--", linewidth=1.1)
    ax1.text(day["time_h"].iloc[-1] + 0.2, ft.V_MAX_PU, "ANSI limit\n1.05 pu", va="center",
             fontsize=9, color=INK)
    ax1.set_ylabel(f"Voltage at {node} (pu)")
    ax1.grid(axis="y", color=GRID, linewidth=0.8)
    ax1.set_axisbelow(True)
    ax1.set_ylim(top=ft.V_MAX_PU + 0.004)
    ax1.legend(loc="lower center", frameon=False, fontsize=9)

    ax2.step(snp["time_h"], snp["reg_tap"], where="mid", color=C_SNAPSHOT, linewidth=2.6)
    ax2.step(day["time_h"], day["reg_tap"], where="mid", color=C_DAY, linewidth=2.2)
    ax2.set_ylabel(f"{TAP_STORY['regulator'].capitalize()} tap\n(phase B)")
    if len(bad):                                    # label the tap gap at the first violation
        t0 = bad["time_h"].iloc[0]
        gap = int(day.set_index("time_h").loc[t0, "reg_tap"] - snp.set_index("time_h").loc[t0, "reg_tap"])
        dv = day.set_index("time_h").loc[t0, "v_watch_pu"] - snp.set_index("time_h").loc[t0, "v_watch_pu"]
        if gap > 0:
            ax2.text(t0 - 0.85, 2, f"{gap} taps apart\n= {dv:.3f} pu", ha="center", va="center",
                     fontsize=9, color=INK, linespacing=1.1)
    lo, hi = taps["reg_tap"].min(), taps["reg_tap"].max()
    ax2.set_yticks(range(int(lo), int(hi) + 1))
    ax2.set_ylim(lo - 0.5, hi + 0.5)
    ax2.grid(axis="y", color=GRID, linewidth=0.8)
    ax2.set_axisbelow(True)
    ticks = np.arange(6, 20, 2)
    ax2.set_xlim(5.5, 20)
    ax2.set_xticks(ticks)
    ax2.set_xticklabels([f"{t:02d}:00" for t in ticks])
    ax2.set_xlabel("Solar time, June 21 (clear sky)")
    fig.suptitle(f"Bus {bus}, {kw:,} kW of PV: the regulator remembers the morning",
                 x=0.01, ha="left", color=INK, fontsize=12)
    fig.tight_layout()
    name = f"fig12_regulator_memory_{feeder}.png"
    fig.savefig(OUT / name, dpi=200)
    plt.close(fig)
    print(f"Saved outputs/{name}")


# =============================================================================
# SECTION 8 - Main
# =============================================================================
if __name__ == "__main__":
    example_bus = (args.example_bus or ("633" if FEEDER == "ieee13" else None))
    taps_file = OUT / f"timeseries_taps_{FEEDER}.csv"
    if args.plot_only:
        daily = pd.read_csv(OUT / f"timeseries_hc_{FEEDER}.csv", dtype={"bus": str})
        steps = pd.read_csv(OUT / f"timeseries_example_{FEEDER}.csv", dtype={"bus": str})
        taps = (pd.read_csv(taps_file, dtype={"bus": str}) if taps_file.exists()
                else tap_story(FEEDER, daily))          # ~100 power flows if missing
    else:
        print(f"=== {FEEDER} ===")
        day_check(FEEDER)
        daily = run_sweep(FEEDER)
        if example_bus is None or example_bus not in set(daily["bus"].astype(str)):
            example_bus = str(daily["bus"].iloc[0])
        print(f"\n  Example days at bus {example_bus}:")
        steps = example_days(FEEDER, daily, example_bus)
        taps = (tap_story(FEEDER, daily)
                if TAP_STORY["bus"] in set(daily["bus"].astype(str)) else None)
    cmp_df = compare(daily, FEEDER)
    fig9_battery_day(steps, FEEDER)
    fig10_export_day(steps, FEEDER)
    fig11_compare(cmp_df, FEEDER)
    if taps is not None:
        fig12_taps(taps, FEEDER)
