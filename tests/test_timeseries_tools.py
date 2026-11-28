"""
Tests for timeseries_tools.py.

The first group checks the profiles and the battery rule (plain Python, fast).
The second group runs OpenDSS (a few seconds each; the last one ~30 s).

Run:  python -m pytest tests/test_timeseries_tools.py -v
"""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import feeder_tools as ft          # noqa: E402
import timeseries_tools as ts      # noqa: E402


# ----------------------------------------------------------------------------
# Profiles
# ----------------------------------------------------------------------------
def test_solar_profile_shape():
    sun, hours = ts.solar_profile(), ts.step_hours()
    assert len(sun) == 96
    assert sun[hours == 12.0][0] == pytest.approx(1.0)        # full rating at solar noon
    assert sun.max() == pytest.approx(1.0)
    assert sun[hours == 0.0][0] == 0 and sun[hours == 23.0][0] == 0
    assert np.allclose(sun[1:], sun[1:][::-1], atol=1e-9)     # symmetric about noon
    assert 5 < sun.sum() * 0.25 < 10                          # kWh per kW of panels


def test_load_profile_matches_snapshot_at_noon():
    load, hours = ts.load_profile(), ts.step_hours()
    assert load[hours == 12.0][0] == pytest.approx(ft.STUDY_LOAD_MULT)
    assert load.max() == pytest.approx(1.0)
    daylight = ts.solar_profile() > 0
    assert load[daylight].min() == pytest.approx(ft.STUDY_LOAD_MULT)   # noon is the daytime low


# ----------------------------------------------------------------------------
# Battery rule
# ----------------------------------------------------------------------------
def test_battery_solar_rule_limits():
    # limited by the solar, the rating, and the room left
    assert ts.battery_charge_kw("solar", 300, 500, 0, 2000) == 300
    assert ts.battery_charge_kw("solar", 900, 500, 0, 2000) == 500
    room = ts.battery_charge_kw("solar", 900, 500, 1990, 2000)
    assert room == pytest.approx(10 / (ts.BATTERY_EFF_CHARGE * 0.25))
    assert ts.battery_charge_kw("solar", 900, 500, 2000, 2000) == 0


def test_battery_capped_rule():
    assert ts.battery_charge_kw("capped", 800, 500, 0, 2000, export_cap_kw=1000) == 0
    assert ts.battery_charge_kw("capped", 1300, 500, 0, 2000, export_cap_kw=1000) == 300
    with pytest.raises(ValueError):
        ts.battery_charge_kw("capped", 1300, 500, 0, 2000)
    with pytest.raises(ValueError):
        ts.battery_charge_kw("nonsense", 1300, 500, 0, 2000)


# ----------------------------------------------------------------------------
# One day on the 13-node feeder (OpenDSS)
# ----------------------------------------------------------------------------
def test_small_pv_day_passes():
    r = ts.run_day("675", 300)
    assert r["passes"]
    assert r["curtailed_pct"] < 0.5
    assert r["pv_available_kwh"] == pytest.approx(300 * ts.solar_profile().sum() * 0.25)


def test_export_limit_clips_and_curtails():
    r = ts.run_day("675", 1000, "export_limit")
    assert r["steps"]["pv_out_kw"].max() <= 1000 * ft.EXPORT_LIMIT_PCT / 100 * 1.005
    assert r["curtailed_pct"] > 0


def test_battery_soc_stays_in_range():
    kw = 1000
    r = ts.run_day("675", kw, "battery_solar")
    soc = r["steps"]["soc_pct"]
    assert soc.max() <= 100 + 1e-6
    assert (soc.diff().dropna() >= -1e-9).all()               # only charges, never discharges
    capacity = ft.STORAGE_FRACTION * kw * ft.STORAGE_HOURS
    stored = (soc.iloc[-1] - 50) / 100 * capacity
    assert stored <= 0.5 * capacity + 1e-6


def test_capped_battery_idle_below_cap():
    r = ts.run_day("675", 800, "battery_capped", export_cap_kw=800)
    assert r["steps"]["soc_pct"].iloc[-1] == pytest.approx(50)


def test_capped_battery_needs_cap():
    with pytest.raises(ValueError):
        ts.run_day("675", 800, "battery_capped")


def test_daily_hc_close_to_snapshot():
    snap = ft.find_hosting_capacity("675")["hc_kw"]
    daily = ts.find_daily_hc("675")["daily_hc_kw"]
    assert abs(daily - snap) <= 0.1 * snap


def test_export_cap_uses_limiting_step():
    assert ts.export_cap_kw(800, None) == 800
    assert ts.export_cap_kw(800, "12:00") == 800
    sun_1130 = ts.solar_profile()[ts.step_hours() == 11.5][0]
    assert ts.export_cap_kw(800, "11:30") == int(800 * sun_1130)
