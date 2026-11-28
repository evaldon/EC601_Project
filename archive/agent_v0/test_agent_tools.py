"""
Tests for agent_tools.py (no API key needed)
============================================

These check the agent's tools WITHOUT calling the LLM: that each tool returns
JSON-ready results, counts simulations, and turns mistakes (bad bus names,
bad sizes, unknown tools) into helpful error messages instead of crashes.
If these pass and the agent still answers wrongly, the problem is in the
agent's reasoning or prompt, not in the tools.

Run with:  python -m pytest -v
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_tools import TOOLS, ToolRunner, to_json  # noqa: E402


def test_tool_definitions_are_well_formed():
    """Every tool the agent sees has a name, a real description, and an input schema."""
    names = [t["name"] for t in TOOLS]
    assert names == ["list_pv_buses", "get_bus_info", "run_pv_case", "submit_answer"]
    for t in TOOLS:
        assert len(t["description"]) > 50
        assert t["input_schema"]["type"] == "object"
        json.dumps(t)                                   # must be valid JSON for the API


def test_list_and_bus_info():
    tr = ToolRunner()
    out, err = tr.run_tool("list_pv_buses", {"feeder": "ieee13"})
    assert not err and {"bus": "611", "phases": 1} in out["buses"]
    out, err = tr.run_tool("get_bus_info", {"feeder": "ieee13", "bus": "611"})
    assert not err and out["phases"] == ["C"]
    assert tr.simulations == 0                          # neither one is a power flow


def test_run_pv_case_summary_is_json_and_counted():
    tr = ToolRunner()
    out, err = tr.run_tool("run_pv_case", {"feeder": "ieee13", "bus": "675", "pv_kw": 1000})
    assert not err and out["passes"] is True
    for field in ("max_voltage_pu", "max_loading_pct", "worst_violations", "pv_output_kw"):
        assert field in out
    json.loads(to_json(out))
    assert tr.simulations == 1
    assert tr.cases == [{"feeder": "ieee13", "bus": "675", "pv_kw": 1000,
                         "mitigation": "none", "passes": True}]


def test_failing_case_lists_violations():
    tr = ToolRunner()
    out, _ = tr.run_tool("run_pv_case", {"feeder": "ieee13", "bus": "675", "pv_kw": 6000})
    assert out["passes"] is False
    assert 0 < len(out["worst_violations"]) <= 5


def test_mistakes_become_helpful_errors():
    tr = ToolRunner()
    out, err = tr.run_tool("get_bus_info", {"feeder": "ieee13", "bus": "bus675"})
    assert err and "not found" in out["error"] and "675" in out["error"]
    out, err = tr.run_tool("run_pv_case", {"feeder": "ieee13", "bus": "675", "pv_kw": -5})
    assert err and "pv_kw" in out["error"]
    out, err = tr.run_tool("find_hosting_capacity", {"bus": "675"})
    assert err and "Unknown tool" in out["error"]
