"""
Tests for feeder_tools.py (Sprints 2 and 3)
=========================

Run from the project folder with:
    python3 -m pytest -v

What a test is: a small function that runs some code and asserts what the
answer must be. If an assertion is false, pytest reports that test as FAILED.
Run the tests after every change; if they still pass, the change didn't
break anything that was already working.

Each test below checks one fact we know must be true about the feeder or
about the tools. Together they cover the Sprint 2 requirements:
the model is right, the limit checker catches violations, and the
hosting-capacity search returns the true boundary.
"""
import sys
from pathlib import Path

import pytest

# Let the tests import feeder_tools.py from the folder above this one.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import feeder_tools as ft  # noqa: E402


# ---------------------------------------------------------------------------
# 1. The model itself
# ---------------------------------------------------------------------------
def test_peak_case_converges():
    """The unmodified IEEE feeder must solve."""
    ft.load_feeder(load_mult=1.0)
    assert ft.solve()


def test_model_matches_ieee_within_1_percent():
    """User story 1: every node within 1% of the IEEE published voltage."""
    table = ft.validate_against_ieee()
    assert len(table) == 35
    assert table["error_pct"].abs().max() < 1.0


def test_ratings_applied():
    """The real conductor ratings replace OpenDSS's 400 A default."""
    ft.load_feeder()
    ft.solve()
    loads = ft.get_element_loadings().set_index("element")
    assert loads.loc["650632", "rating_a"] == pytest.approx(730)
    assert loads.loc["692675", "rating_a"] == pytest.approx(260)


def test_no_violations_at_study_load_without_pv():
    """At 25% load and no PV the feeder is healthy, so hosting capacity > 0 is possible."""
    result = ft.run_pv_case("675", 0)
    assert result["ok"], result["violations"]


# ---------------------------------------------------------------------------
# 2. Adding PV
# ---------------------------------------------------------------------------
def test_bus_info_single_and_three_phase():
    ft.load_feeder()
    assert ft.get_bus_info("675")["phases"] == [1, 2, 3]
    assert ft.get_bus_info("611")["phases"] == [3]
    assert ft.get_bus_info("611")["kv_ln"] == pytest.approx(2.4018, abs=0.01)


def test_unknown_bus_gives_clear_error():
    """A typo must fail loudly with a helpful message (the agent will rely on this)."""
    ft.load_feeder()
    with pytest.raises(ValueError, match="not found"):
        ft.add_pv("999", 100)


def test_pv_raises_voltage_at_its_bus():
    """Solar pushing power back toward the substation must raise local voltage."""
    def v_675a(kw):
        ft.run_pv_case("675", kw)
        v = ft.get_node_voltages()
        return v[(v.bus == "675") & (v.phase == 1)]["v_pu"].iloc[0]
    assert v_675a(1000) > v_675a(0)


# ---------------------------------------------------------------------------
# 3. The limit checker
# ---------------------------------------------------------------------------
def test_checker_catches_overvoltage():
    """A very large PV system at the end of the feeder must trigger overvoltage."""
    result = ft.run_pv_case("675", 7000)
    assert not result["ok"]
    assert any(x["type"] == "overvoltage" for x in result["violations"])


def test_checker_catches_thermal_overload():
    """1.5 MW on single-phase 652 is ~600 A on a 165 A cable: must be thermal."""
    result = ft.run_pv_case("652", 1500)
    assert any(x["type"] == "thermal" for x in result["violations"])


def test_violations_sorted_worst_first():
    result = ft.run_pv_case("675", 7000)
    sev = [abs(x["value"] - x["limit"]) / x["limit"] for x in result["violations"]]
    assert sev == sorted(sev, reverse=True)


# ---------------------------------------------------------------------------
# 4. Hosting capacity
# ---------------------------------------------------------------------------
def test_hosting_capacity_is_the_boundary():
    """The answer must pass, and 10 kW more must fail. This is what makes it ground truth."""
    hc = ft.find_hosting_capacity("675")
    assert hc["limit"] != "none"
    assert ft.run_pv_case("675", hc["hc_kw"])["ok"]
    assert not ft.run_pv_case("675", hc["hc_kw"] + 10)["ok"]


def test_hosting_capacity_counts_simulations():
    hc = ft.find_hosting_capacity("611")
    assert hc["n_simulations"] >= 2


# ---------------------------------------------------------------------------
# 5. The IEEE 123-node feeder (Sprint 3)
# ---------------------------------------------------------------------------
def test_ieee123_loads_completely():
    """All 91 loads (3,490 kW) must be in the model, or every result is wrong."""
    ft.load_feeder(feeder="ieee123")
    s = ft.get_feeder_summary()
    assert s["loads"] == 91
    assert s["peak_load_kw"] == pytest.approx(3490, abs=1)


def test_ieee123_converges_at_peak_and_study_load():
    for mult in (1.0, ft.STUDY_LOAD_MULT):
        ft.load_feeder(load_mult=mult, feeder="ieee123")
        assert ft.solve(), f"no convergence at load_mult={mult}"


def test_ieee123_ratings_by_line_configuration():
    """Ratings come from each line's configuration (line code), plus switches."""
    ft.load_feeder(feeder="ieee123")
    ft.solve()
    loads = ft.get_element_loadings().set_index("element")
    assert loads.loc["l115", "rating_a"] == pytest.approx(530)   # config 1, 336.4 ACSR
    assert loads.loc["l1", "rating_a"] == pytest.approx(230)     # config 10, 1/0 ACSR
    assert loads.loc["sw1", "rating_a"] == pytest.approx(600)    # switch (assumed)


def test_ieee123_excludes_regulator_and_dummy_buses():
    ft.load_feeder(feeder="ieee123")
    buses = ft.list_pv_buses()
    assert "150" not in buses and "150r" not in buses and "94_open" not in buses
    assert "1" in buses and len(buses) > 100


def test_ieee123_hosting_capacity_is_the_boundary():
    hc = ft.find_hosting_capacity("60", feeder="ieee123", max_kw=5000)
    assert hc["limit"] != "none"
    assert ft.run_pv_case("60", hc["hc_kw"], feeder="ieee123")["ok"]
    assert not ft.run_pv_case("60", hc["hc_kw"] + 10, feeder="ieee123")["ok"]


# ---------------------------------------------------------------------------
# 6. Mitigations (Sprint 3): does each one do what it claims?
# ---------------------------------------------------------------------------
def test_unity_pf_has_no_reactive_power():
    r = ft.run_pv_case("675", 1000)
    assert r["pv_kw_out"] == pytest.approx(1000, rel=0.02)
    assert abs(r["pv_kvar"]) < 10


def test_fixed_pf_absorbs_reactive_power():
    """At 0.95 pf, kvar = kW x tan(acos(0.95)) = 0.329 x kW, absorbed (negative)."""
    r = ft.run_pv_case("675", 1000, mitigation="fixed_pf")
    assert r["pv_kvar"] == pytest.approx(-0.329 * r["pv_kw_out"], rel=0.05)


def test_volt_var_absorbs_when_voltage_is_high():
    """Large PV pushes voltage above 1.02 pu, so volt-VAR must absorb."""
    r = ft.run_pv_case("680", 3000, mitigation="volt_var")
    assert r["pv_kvar"] < 0


def test_export_limit_caps_output():
    r = ft.run_pv_case("675", 1000, mitigation="export_limit")
    assert r["pv_kw_out"] == pytest.approx(ft.EXPORT_LIMIT_PCT / 100 * 1000, rel=0.02)


def test_storage_charges_from_solar():
    r = ft.run_pv_case("675", 1000, mitigation="storage")
    assert r["storage_kw"] == pytest.approx(-ft.STORAGE_FRACTION * 1000, rel=0.05)


def test_volt_var_raises_hc_at_voltage_limited_bus():
    """680 is voltage-limited (Sprint 2), so absorbing reactive power must help."""
    base = ft.find_hosting_capacity("680")
    vv = ft.find_hosting_capacity("680", mitigation="volt_var", max_kw=16000)
    assert base["limit"] == "overvoltage"
    assert vv["hc_kw"] > base["hc_kw"]


def test_storage_raises_hc_at_thermal_limited_bus():
    """675 is thermal-limited by its cable; a charging battery reduces the current."""
    base = ft.find_hosting_capacity("675")
    bess = ft.find_hosting_capacity("675", mitigation="storage", max_kw=16000)
    assert base["limit"] == "thermal"
    assert bess["hc_kw"] > base["hc_kw"]


def test_unknown_mitigation_gives_clear_error():
    ft.load_feeder()
    with pytest.raises(ValueError, match="Unknown mitigation"):
        ft.add_pv_with_mitigation("675", 100, "magic")
