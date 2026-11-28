"""
agent_tools.py - The tools the agent can use (v0)
=================================================

EC601 Product Design in ECE - Emiliano Valencia-Donohue

The agent never touches OpenDSS directly. It can only call the tools defined
here, and each tool is a thin wrapper around a feeder_tools.py function you
already wrote and tested. This file has two parts:

  TOOLS       What the agent SEES: each tool's name, a description of what it
              does and when to use it, and a JSON schema for its inputs.
              The model decides what to call based only on these descriptions,
              so writing them clearly is the single biggest lever on accuracy.

  run_tool()  What actually HAPPENS: given a tool name and inputs from the
              agent, run the matching Python function and return a short,
              JSON-ready result.

v0 tool set (deliberately minimal)
----------------------------------
  list_pv_buses    which buses exist on a feeder
  get_bus_info     phases and voltage level at one bus
  run_pv_case      ONE power flow: PV of a given size at a bus -> pass/fail + violations
  submit_answer    how the agent hands in its final answer (structured, so it can be graded)

There is intentionally NO find_hosting_capacity tool. To find a hosting
capacity, the agent has to decide which PV sizes to try with run_pv_case.
That is the hard part v0 measures; adding find_hosting_capacity is a natural
v1 improvement to measure against it.
"""
import json

import feeder_tools as ft

# =============================================================================
# SECTION 1 - Tool definitions (what the agent sees)
# -----------------------------------------------------------------------------
# Format required by the Claude API: name, description, input_schema.
# Descriptions say what the tool does, what it returns, and when to use it.
# Units are spelled out everywhere, and allowed values are listed with "enum"
# so the model can't invent a feeder or mitigation name.
# =============================================================================
FEEDER_SCHEMA = {"type": "string", "enum": list(ft.FEEDERS),
                 "description": "Which test feeder: 'ieee13' (13-node) or 'ieee123' (123-node)."}

TOOLS = [
    {
        "name": "list_pv_buses",
        "description": (
            "List every bus on a feeder where a PV system can be connected, with the "
            "number of phases at each bus (1, 2 or 3). Use this to check that a bus "
            "name exists before studying it. Does not run a power flow."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"feeder": FEEDER_SCHEMA},
            "required": ["feeder"],
        },
    },
    {
        "name": "get_bus_info",
        "description": (
            "Get the phases present at one bus (e.g. ['A','B','C'] or ['C']) and its "
            "line-to-neutral base voltage in kV. Single-phase buses usually host much "
            "less PV than three-phase buses. Does not run a power flow."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "feeder": FEEDER_SCHEMA,
                "bus": {"type": "string", "description": "Bus name, e.g. '675'."},
            },
            "required": ["feeder", "bus"],
        },
    },
    {
        "name": "run_pv_case",
        "description": (
            "Run ONE power-flow study: connect a PV system of pv_kw (panel rating, kW) "
            "at a bus, solve the feeder under the standard study condition (full sun, "
            "25% of peak load, regulators active), and check every node voltage "
            "(limits 0.95-1.05 pu) and every line/transformer current (limit 100% of "
            "rating). Returns whether the case passes, the number of violations, the "
            "five worst violations (type, element, value, limit), the highest voltage "
            "and highest loading on the feeder, and what the PV/battery is producing. "
            "Each call is one simulation; the feeder is rebuilt from scratch every "
            "time, so calls are independent. Optionally apply one mitigation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "feeder": FEEDER_SCHEMA,
                "bus": {"type": "string", "description": "Bus where the PV connects, e.g. '675'."},
                "pv_kw": {"type": "number", "description": "PV panel rating in kW (> 0)."},
                "mitigation": {
                    "type": "string", "enum": list(ft.MITIGATIONS),
                    "description": "Optional fix to apply. " + "; ".join(
                        f"'{k}': {v}" for k, v in ft.MITIGATIONS.items()) + ". Default 'none'.",
                },
            },
            "required": ["feeder", "bus", "pv_kw"],
        },
    },
    {
        "name": "submit_answer",
        "description": (
            "Submit your final answer. Call this exactly once, at the end. Fill in the "
            "fields that apply to the question: for a hosting-capacity question give "
            "hosting_capacity_kw; for a screening question (does X kW at a bus pass?) "
            "give passes. Always give limiting_constraint and limiting_element: the "
            "limit that is (or would first be) violated and where. Every number must "
            "come from a run_pv_case result."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "question_type": {"type": "string",
                                  "enum": ["hosting_capacity", "screening", "other"]},
                "hosting_capacity_kw": {"type": ["number", "null"],
                                        "description": "Largest PV size with no violations, kW."},
                "passes": {"type": ["boolean", "null"],
                           "description": "Screening result: true if the requested size has no violations."},
                "limiting_constraint": {
                    "type": "string",
                    "enum": ["overvoltage", "undervoltage", "thermal", "non-convergence", "none"]},
                "limiting_element": {"type": "string",
                                     "description": "Node (e.g. '680.A') or line/transformer (e.g. 'line 692675')."},
                "explanation": {"type": "string",
                                "description": "Two to four sentences justifying the answer from tool results."},
            },
            "required": ["question_type", "limiting_constraint", "limiting_element", "explanation"],
        },
    },
]


# =============================================================================
# SECTION 2 - Running a tool (what actually happens)
# -----------------------------------------------------------------------------
# run_tool() returns (result_dict, is_error). Errors are returned to the agent
# as messages instead of crashing the program, and they say what to do next,
# so the agent can correct itself (e.g. a misspelled bus name).
# `simulations` counts power flows, the efficiency metric for the evaluation.
# =============================================================================
class ToolRunner:
    def __init__(self):
        self.simulations = 0
        self.cases = []          # every run_pv_case the agent ran: for the traceability check

    def run_tool(self, name, inputs):
        try:
            if name == "list_pv_buses":
                return self._list_pv_buses(**inputs), False
            if name == "get_bus_info":
                return self._get_bus_info(**inputs), False
            if name == "run_pv_case":
                return self._run_pv_case(**inputs), False
            return {"error": f"Unknown tool '{name}'. Available: "
                             f"{', '.join(t['name'] for t in TOOLS)}"}, True
        except (ValueError, TypeError) as err:
            return {"error": f"{err}. Check the inputs and try again."}, True

    # --- the wrappers -------------------------------------------------------
    @staticmethod
    def _list_pv_buses(feeder):
        ft.load_feeder(feeder=feeder)
        buses = ft.list_pv_buses()
        return {"feeder": feeder,
                "buses": [{"bus": b, "phases": len(ft.get_bus_info(b)["phases"])} for b in buses]}

    @staticmethod
    def _get_bus_info(feeder, bus):
        ft.load_feeder(feeder=feeder)
        info = ft.get_bus_info(bus)
        return {"feeder": feeder, "bus": info["bus"],
                "phases": ["ABC"[p - 1] for p in info["phases"]],
                "kv_line_to_neutral": round(float(info["kv_ln"]), 4)}

    def _run_pv_case(self, feeder, bus, pv_kw, mitigation="none"):
        if pv_kw <= 0 or pv_kw > 50000:
            raise ValueError(f"pv_kw must be between 0 and 50,000 kW, got {pv_kw}")
        r = ft.run_pv_case(bus, pv_kw, mitigation=mitigation, feeder=feeder)
        self.simulations += 1
        summary = {
            "feeder": feeder, "bus": r["bus"], "pv_kw": pv_kw, "mitigation": mitigation,
            "passes": bool(r["ok"]),
            "violation_count": len(r["violations"]),
            "worst_violations": r["violations"][:5],
        }
        if "max_v_pu" in r:
            summary.update({
                "max_voltage_pu": round(float(r["max_v_pu"]), 4),
                "max_voltage_node": r["max_v_node"],
                "max_loading_pct": round(float(r["max_loading_pct"]), 1),
                "max_loading_element": r["max_loading_element"],
                "pv_output_kw": round(float(r["pv_kw_out"]), 1),
                "pv_output_kvar": round(float(r["pv_kvar"]), 1),
                "battery_kw": round(float(r["storage_kw"]), 1),
            })
        self.cases.append({"feeder": feeder, "bus": r["bus"], "pv_kw": pv_kw,
                           "mitigation": mitigation, "passes": bool(r["ok"])})
        return summary


def to_json(obj):
    """JSON text for a tool result (handles numpy numbers from pandas)."""
    return json.dumps(obj, default=lambda o: o.item() if hasattr(o, "item") else str(o))
