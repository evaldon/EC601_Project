"""
timeseries_tools.py - 24-hour (quasi-static time-series) studies
================================================================

Why this exists
---------------
The Sprint 3 studies are SNAPSHOTS: one power flow at full sun and 25% load.
A snapshot cannot see time, and two mitigations depend on time:

  * A battery only helps while it still has room. In a snapshot it is always
    "caught mid-charge", so it always helps. Over a real day it may be full
    before the sun peaks.
  * An export limit throws away solar energy. A snapshot only sees one
    moment, so it can't say how much energy is lost over a day.

This module runs a whole day instead: 96 steps of 15 minutes. At each step it
sets the load level and the sunlight, solves the power flow, and checks the
same limits as the snapshot study (feeder_tools.check_limits).

How it works ("quasi-static time series", QSTS)
-----------------------------------------------
Each step is an ordinary power flow, but the steps run in order on the SAME
OpenDSS circuit. So:
  * regulator taps start each step where the last step left them, as they
    would on a real feeder;
  * the battery's state of charge (SOC) is carried from step to step.
    Python keeps the SOC (energy in = charging kW x efficiency x 0.25 h),
    decides how hard to charge, and tells OpenDSS.
Only daylight steps are solved. With no sun the PV produces nothing and the
battery sits idle, so those steps are the same as the feeder with no PV, and
PV cannot cause a violation in them.

Daily hosting capacity
----------------------
The largest PV size (panel kW) at one bus with NO violation at ANY daylight
step. Same search as the snapshot study: 100 kW steps up from zero, then
10 kW steps, stopping at the first violation.

Function overview
-----------------
solar_profile()              clear-sky sunlight, 0-1, for each step
load_profile()               load as a fraction of peak, for each step
battery_charge_kw(...)       how hard the battery charges this step (pure Python)
run_day(bus, kw, ...)        simulate one day, return per-step results + energy totals
find_daily_hc(bus, ...)      largest PV that passes the whole day
"""

import math

import numpy as np
import opendssdirect as dss
import pandas as pd

import feeder_tools as ft

# =============================================================================
# SECTION 1 - The study day
# -----------------------------------------------------------------------------
# STEP_MIN        time step. 15 minutes is the usual choice for a QSTS
#                 hosting-capacity study: short enough to follow the battery,
#                 long enough to keep run time reasonable.
# LATITUDE_DEG    Boston.
# DAY_OF_YEAR     172 = June 21, the longest day. The most solar energy a
#                 battery has to absorb, so the hardest day for a battery.
# Times are SOLAR time: the sun is highest at exactly 12:00.
# =============================================================================
STEP_MIN = 15
LATITUDE_DEG = 42.35
DAY_OF_YEAR = 172

# Load over the day, as a fraction of peak, at the start of each hour (0-23).
# ASSUMED, not measured: a synthetic residential-style summer day. It is built
# so that 12:00 is exactly the snapshot study condition (25% of peak at full
# sun), with a morning bump and an evening peak. Replace it with measured
# feeder data when available.
LOAD_SHAPE_HOURLY = [
    0.45, 0.40, 0.37, 0.35, 0.35, 0.38,     # 00-05  night
    0.45, 0.50, 0.45, 0.38, 0.30, 0.26,     # 06-11  morning bump, then falling
    0.25, 0.26, 0.30, 0.38, 0.50, 0.70,     # 12-17  midday low, then rising
    0.90, 1.00, 0.95, 0.85, 0.70, 0.55,     # 18-23  evening peak
]

# Battery. Size is the same as the snapshot study (feeder_tools): power = 50%
# of the PV rating, energy = 4 hours at that power.
BATTERY_EFF_CHARGE = 0.90       # fraction of charging energy stored (OpenDSS default %EffCharge)
BATTERY_RESERVE = 0.20          # lowest SOC used (same %reserve as feeder_tools.add_storage)

# =============================================================================
# SECTION 2 - Mitigations over a day
# -----------------------------------------------------------------------------
# The first four are the snapshot mitigations, unchanged. The snapshot's one
# battery becomes three, because over a day the battery needs a RULE for when
# to charge, and the rule changes the answer:
#
#   battery_solar         charges from the solar as soon as the sun is up,
#                         until full. Starts half full. This is the snapshot
#                         assumption stretched over a day, and also what a
#                         typical home battery does by default.
#   battery_capped        charges only the solar ABOVE what the feeder can
#                         take (the bus's no-mitigation daily hosting
#                         capacity). Starts half full. Saves its room for the
#                         middle of the day, when it's needed.
#   battery_capped_empty  same rule, but starts the day at its 20% reserve,
#                         as if it was discharged the evening before.
#
# "snapshot" names the Sprint 3 result each one is compared with.
# =============================================================================
TS_MITIGATIONS = {
    "none":                 {"pv": "none", "battery": None, "start_soc": None,
                             "snapshot": "none"},
    "fixed_pf":             {"pv": "fixed_pf", "battery": None, "start_soc": None,
                             "snapshot": "fixed_pf"},
    "volt_var":             {"pv": "volt_var", "battery": None, "start_soc": None,
                             "snapshot": "volt_var"},
    "export_limit":         {"pv": "export_limit", "battery": None, "start_soc": None,
                             "snapshot": "export_limit"},
    "battery_solar":        {"pv": "none", "battery": "solar", "start_soc": 0.5,
                             "snapshot": "storage"},
    "battery_capped":       {"pv": "none", "battery": "capped", "start_soc": 0.5,
                             "snapshot": "storage"},
    "battery_capped_empty": {"pv": "none", "battery": "capped", "start_soc": BATTERY_RESERVE,
                             "snapshot": "storage"},
}
TS_MITIGATION_ORDER = list(TS_MITIGATIONS)


# =============================================================================
# SECTION 3 - Profiles (pure Python, no OpenDSS)
# =============================================================================
def step_hours(step_min=STEP_MIN):
    """Time of each step in hours: 0.0, 0.25, ... 23.75."""
    return np.arange(0, 24, step_min / 60)


def solar_profile(step_min=STEP_MIN, latitude_deg=LATITUDE_DEG, day_of_year=DAY_OF_YEAR,
                  tilt_deg=None):
    """Clear-sky sunlight on the panels at each step, as a fraction of solar noon (0-1).

    Panels face south, tilted at the latitude (a common fixed-mount choice).
    Two textbook pieces (e.g. Masters, Renewable and Efficient Electric Power
    Systems, Ch. 7):
      * sun position from the declination and hour angle;
      * Meinel's clear-sky model for how much the atmosphere dims the sun
        when it is low: transmission = 0.7 ** (air_mass ** 0.678).
    Only direct sunlight is modeled (no clouds, no diffuse light). A clear day
    is the worst case for overvoltage and for filling a battery.

    Scaled so 12:00 = 1.0, i.e. the panels produce their full rating at solar
    noon. That makes the 12:00 step match the snapshot study.
    """
    tilt = math.radians(latitude_deg if tilt_deg is None else tilt_deg)
    lat = math.radians(latitude_deg)
    decl = math.radians(23.45 * math.sin(math.radians(360 / 365 * (284 + day_of_year))))

    def sun_on_panel(t):
        hour_angle = math.radians(15 * (t - 12))
        cos_zenith = (math.sin(lat) * math.sin(decl)
                      + math.cos(lat) * math.cos(decl) * math.cos(hour_angle))
        cos_incidence = (math.sin(decl) * math.sin(lat - tilt)
                         + math.cos(decl) * math.cos(lat - tilt) * math.cos(hour_angle))
        if cos_zenith <= 0.01 or cos_incidence <= 0:      # sun down, or behind the panel
            return 0.0
        air_mass = 1 / cos_zenith
        return cos_incidence * 0.7 ** (air_mass ** 0.678)

    noon = sun_on_panel(12.0)
    return np.array([sun_on_panel(t) / noon for t in step_hours(step_min)])


def load_profile(step_min=STEP_MIN, hourly=LOAD_SHAPE_HOURLY):
    """Load at each step as a fraction of peak, interpolated from the hourly shape."""
    hours = np.arange(25)
    values = list(hourly) + [hourly[0]]                  # wrap midnight
    return np.interp(step_hours(step_min), hours, values)


def clock(t_hours):
    """6.25 -> '06:15'."""
    h = int(t_hours)
    return f"{h:02d}:{round((t_hours - h) * 60):02d}"


def export_cap_kw(daily_hc_kw, fail_time, step_min=STEP_MIN):
    """The export cap for the "capped" batteries, from the no-mitigation result.

    The bus can take its daily hosting capacity at noon, but the step that
    limits it is not always noon. If the first violation came at 11:30, the
    bus could only take daily_hc_kw x (sunlight at 11:30) there, a little less.
    Capping at that amount keeps the battery from pushing the bus over at the
    very step that limits it.
    """
    if not fail_time:
        return daily_hc_kw
    h, m = (int(x) for x in fail_time.split(":"))
    sun = solar_profile(step_min)[step_hours(step_min) == h + m / 60]
    return math.floor(daily_hc_kw * min(1.0, float(sun[0])))


def _regulator_taps():
    """Tap position of every regulator, e.g. 'reg1:9 reg2:6 reg3:9'."""
    taps = []
    i = dss.RegControls.First()
    while i > 0:
        taps.append(f"{dss.RegControls.Transformer()}:{dss.RegControls.TapNumber()}")
        i = dss.RegControls.Next()
    return " ".join(taps)


# =============================================================================
# SECTION 4 - Battery charging rule (pure Python, no OpenDSS)
# =============================================================================
def battery_charge_kw(rule, pv_kw, rated_kw, soc_kwh, capacity_kwh, export_cap_kw=None,
                      dt_h=STEP_MIN / 60, eff=BATTERY_EFF_CHARGE):
    """How many kW the battery should charge at this step.

    rule           "solar"  - soak up as much solar as possible
                   "capped" - soak up only the solar above export_cap_kw
    pv_kw          solar the panels are producing this step
    rated_kw       battery power rating
    soc_kwh        energy stored now; capacity_kwh = full

    Never more than the rating, never more than the solar, never more than
    the room left in the battery this step.
    """
    if rule == "solar":
        want = pv_kw
    elif rule == "capped":
        if export_cap_kw is None:
            raise ValueError("the 'capped' rule needs export_cap_kw")
        want = pv_kw - export_cap_kw
    else:
        raise ValueError(f"Unknown battery rule '{rule}'")
    room_kw = (capacity_kwh - soc_kwh) / (eff * dt_h)
    return max(0.0, min(rated_kw, want, room_kw))


# =============================================================================
# SECTION 5 - One day on the feeder
# =============================================================================
def _set_battery(charge_kw, rated_kw, name="bess1"):
    if charge_kw > 1e-6:
        pct = min(100.0, 100 * charge_kw / rated_kw)
        dss.Text.Command(f"Storage.{name}.State=CHARGING")
        dss.Text.Command(f"Storage.{name}.%Charge={pct:.4f}")
    else:
        dss.Text.Command(f"Storage.{name}.State=IDLING")


def _node_voltage(node):
    """Per-unit voltage at one node, given as 'bus.phase' like '646.B'."""
    bus, ph = node.lower().split(".")
    v = ft.get_node_voltages()
    row = v[(v["bus"] == bus) & (v["phase"] == "abc".index(ph) + 1)]
    return float(row["v_pu"].iloc[0]) if len(row) else np.nan


def run_day(bus, kw, mitigation="none", feeder="ieee13", export_cap_kw=None,
            stop_at_first_violation=False, step_min=STEP_MIN, watch_node=None):
    """Simulate one day with `kw` of PV (panel rating) at `bus`.

    mitigation      one of TS_MITIGATIONS
    export_cap_kw   for the "capped" batteries: the solar the feeder can take
    stop_at_first_violation   True for the hosting-capacity search (faster);
                    False to simulate the whole day (for figures and totals)

    Returns a dict:
        passes            True if no daylight step had a violation
        first_fail_time   e.g. "11:15", or None
        first_violation   the worst violation at that step ({type, element, ...})
        violation_hours   hours with a violation (only meaningful for a full day)
        pv_available_kwh  solar the panels could produce
        pv_out_kwh        solar the inverter actually produced (less if export-limited)
        curtailed_kwh, curtailed_pct     the difference
        battery_in_kwh    energy taken by the battery (at its terminals)
        to_grid_kwh       energy sent into the feeder (PV out - battery in)
        battery_full_time when the battery first reached 100%, or None
        peak_to_grid_kw   largest export into the feeder in any step
        steps             DataFrame, one row per daylight step
        n_power_flows
    """
    if mitigation not in TS_MITIGATIONS:
        raise ValueError(f"Unknown mitigation '{mitigation}'. "
                         f"Choose from: {', '.join(TS_MITIGATIONS)}")
    spec = TS_MITIGATIONS[mitigation]
    dt = step_min / 60
    hours, sun, load = step_hours(step_min), solar_profile(step_min), load_profile(step_min)
    daylight = np.flatnonzero(sun > 0)

    # Build the feeder and devices once; then step through the day.
    ft.load_feeder(load_mult=load[daylight[0]], feeder=feeder)
    rated_kw = capacity_kwh = soc = 0.0
    if kw > 0:
        ft.add_pv_with_mitigation(bus, kw, spec["pv"])
        if spec["battery"]:
            rated_kw = ft.STORAGE_FRACTION * kw
            capacity_kwh = rated_kw * ft.STORAGE_HOURS
            soc = spec["start_soc"] * capacity_kwh
            ft.add_storage(bus, rated_kw)
            _set_battery(0.0, rated_kw)
    elif spec["battery"]:
        raise ValueError("kw must be positive for a battery case")
    if spec["battery"] == "capped" and kw > 0 and export_cap_kw is None:
        raise ValueError(f"{mitigation} needs export_cap_kw (the no-mitigation hosting capacity)")

    rows, first_fail, battery_full = [], None, None
    for i in daylight:
        dss.Text.Command(f"Set LoadMult={load[i]:.5f}")
        pv_avail = kw * sun[i]
        charge = 0.0
        if kw > 0:
            dss.Text.Command(f"PVSystem.pv1.irradiance={sun[i]:.6f}")
            if spec["battery"]:
                charge = battery_charge_kw(spec["battery"], pv_avail, rated_kw, soc,
                                           capacity_kwh, export_cap_kw, dt)
                _set_battery(charge, rated_kw)

        converged = ft.solve()
        r = ft.check_limits(converged=converged)
        der = ft.get_der_output() if converged else {"pv_kw_out": np.nan, "pv_kvar": np.nan,
                                                     "storage_kw": np.nan}
        # Battery energy: OpenDSS reports charging as negative storage_kw.
        # Only count it when we asked the battery to charge; an idle battery
        # still draws a little power (its idling losses), which isn't stored.
        if spec["battery"] and kw > 0 and converged and charge > 0:
            soc = min(capacity_kwh, soc + max(0.0, -der["storage_kw"]) * BATTERY_EFF_CHARGE * dt)
            if battery_full is None and soc >= 0.999 * capacity_kwh:
                battery_full = clock(hours[i])

        worst = r["violations"][0] if r["violations"] else None
        rows.append({
            "time_h": hours[i], "time": clock(hours[i]), "load_mult": load[i],
            "sun": sun[i], "pv_available_kw": pv_avail,
            "pv_out_kw": der["pv_kw_out"], "pv_kvar": der["pv_kvar"],
            "battery_kw": -der["storage_kw"],                 # + = charging
            "to_grid_kw": der["pv_kw_out"] + der["storage_kw"],
            "soc_pct": 100 * soc / capacity_kwh if capacity_kwh else np.nan,
            "ok": r["ok"], "max_v_pu": r.get("max_v_pu"), "max_v_node": r.get("max_v_node"),
            "max_loading_pct": r.get("max_loading_pct"),
            "max_loading_element": r.get("max_loading_element"),
            "violation_type": worst["type"] if worst else "",
            "violation_element": worst["element"] if worst else "",
            "reg_taps": _regulator_taps() if converged else "",
        })
        if watch_node:
            rows[-1]["v_watch_pu"] = _node_voltage(watch_node) if converged else np.nan
        if not r["ok"] and first_fail is None:
            first_fail = (clock(hours[i]), worst)
            if stop_at_first_violation:
                break

    steps = pd.DataFrame(rows)
    avail = steps["pv_available_kw"].sum() * dt
    pv_out = steps["pv_out_kw"].sum() * dt
    batt_in = steps["battery_kw"].clip(lower=0).sum() * dt
    return {
        "bus": str(bus).lower(), "pv_kw": kw, "mitigation": mitigation, "feeder": feeder,
        "passes": first_fail is None,
        "first_fail_time": first_fail[0] if first_fail else None,
        "first_violation": first_fail[1] if first_fail else None,
        "violation_hours": (~steps["ok"]).sum() * dt,
        "pv_available_kwh": avail,
        "pv_out_kwh": pv_out,
        "curtailed_kwh": max(0.0, avail - pv_out),
        "curtailed_pct": 100 * max(0.0, avail - pv_out) / avail if avail > 0 else 0.0,
        "battery_in_kwh": batt_in,
        "to_grid_kwh": pv_out - batt_in,
        "battery_full_time": battery_full,
        "peak_to_grid_kw": steps["to_grid_kw"].max(),
        "max_v_pu": steps["max_v_pu"].max(),
        "max_loading_pct": steps["max_loading_pct"].max(),
        "steps": steps,
        "n_power_flows": len(steps),
    }


def snapshots_of_the_day(bus, kw, watch_node, feeder="ieee13", step_min=STEP_MIN):
    """The same day as run_day(), but every step solved as an independent snapshot.

    Each daylight step starts from a freshly loaded feeder (regulator taps at
    their defaults), exactly like the Sprint 1-3 snapshot studies. Comparing
    this with run_day(..., watch_node=...) isolates the effect of the regulators
    remembering earlier steps. No mitigation; PV only.

    Returns a DataFrame: time_h, time, v_watch_pu, reg_taps, ok.
    """
    hours, sun, load = step_hours(step_min), solar_profile(step_min), load_profile(step_min)
    rows = []
    for i in np.flatnonzero(sun > 0):
        ft.load_feeder(load_mult=load[i], feeder=feeder)
        ft.add_pv_with_mitigation(bus, kw, "none")
        dss.Text.Command(f"PVSystem.pv1.irradiance={sun[i]:.6f}")
        converged = ft.solve()
        r = ft.check_limits(converged=converged)
        rows.append({"time_h": hours[i], "time": clock(hours[i]),
                     "v_watch_pu": _node_voltage(watch_node) if converged else np.nan,
                     "reg_taps": _regulator_taps() if converged else "", "ok": r["ok"]})
    return pd.DataFrame(rows)


def tap_of(reg_taps, regulator):
    """Pull one regulator's tap out of a reg_taps string: ('reg1:4 reg2:3', 'reg2') -> 3."""
    for item in str(reg_taps).split():
        name, tap = item.split(":")
        if name.lower() == regulator.lower():
            return int(tap)
    return None


# =============================================================================
# SECTION 6 - Daily hosting capacity
# =============================================================================
def find_daily_hc(bus, mitigation="none", feeder="ieee13", export_cap_kw=None,
                  coarse_kw=100, fine_kw=10, max_kw=8000, step_min=STEP_MIN):
    """Largest PV (panel kW) at `bus` with no violation at any daylight step.

    Same search as feeder_tools.find_hosting_capacity: 100 kW steps up from
    zero to the first failing size, then 10 kW steps in between. Every size is
    a whole simulated day, stopped early at its first violation.

    Returns the hosting capacity, what stopped it and WHEN in the day
    (fail_time), the energy totals of the day at the hosting capacity, and the
    work done (days simulated, power flows).
    """
    def day(kw):
        return run_day(bus, kw, mitigation, feeder, export_cap_kw,
                       stop_at_first_violation=True, step_min=step_min)

    ft.load_feeder(feeder=feeder)
    ft.get_bus_info(bus)                                  # fail fast on a bad bus

    n_days = n_pf = 0
    last_ok, first_fail = None, None
    kw = coarse_kw
    while kw <= max_kw:
        d = day(kw)
        n_days += 1
        n_pf += d["n_power_flows"]
        if not d["passes"]:
            first_fail = d
            break
        last_ok = d
        kw += coarse_kw
    if first_fail is not None:
        start = last_ok["pv_kw"] if last_ok else 0
        for kw in range(start + fine_kw, first_fail["pv_kw"], fine_kw):
            d = day(kw)
            n_days += 1
            n_pf += d["n_power_flows"]
            if not d["passes"]:
                first_fail = d
                break
            last_ok = d

    v = first_fail["first_violation"] if first_fail else None
    out = {
        "feeder": feeder, "bus": str(bus).lower(), "mitigation": mitigation,
        "daily_hc_kw": last_ok["pv_kw"] if last_ok else 0,
        "limit": v["type"] if v else "none",
        "limit_element": v["element"] if v else "",
        "fail_time": first_fail["first_fail_time"] if first_fail else None,
        "export_cap_kw": export_cap_kw,
        "n_days": n_days, "n_power_flows": n_pf,
        "note": "" if first_fail else f"no violation up to {max_kw} kW",
    }
    keys = ["pv_available_kwh", "pv_out_kwh", "curtailed_kwh", "curtailed_pct",
            "battery_in_kwh", "to_grid_kwh", "battery_full_time", "peak_to_grid_kw",
            "max_v_pu", "max_loading_pct"]
    out.update({f"{k}_at_hc": (last_ok[k] if last_ok else None) for k in keys})
    return out
