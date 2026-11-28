"""
agent_v0.py - The hosting-capacity agent, version 0
===================================================

EC601 Product Design in ECE - Emiliano Valencia-Donohue

The "LLM agent" box in the block diagram. An LLM (Claude) reads an engineering
question, decides which study to run, calls the tools in agent_tools.py, reads
the results, and repeats until it can answer. Every number in its answer must
come from a tool call; the model's job is planning and interpretation, never
calculation.

How to run (from this folder, with your API key set; see README):
    python agent_v0.py "What is the hosting capacity at bus 675 on the IEEE 13-node feeder?"

Every run writes a log to logs/: every tool call, its inputs, its result, and
the final answer. Read these logs to understand WHY the agent got something
wrong; that is how you decide what to change for v1.
"""

# =============================================================================
# SECTION 0 - Imports and settings
# -----------------------------------------------------------------------------
# MODEL: Claude Sonnet 5.5, Anthropic's recommended balance of speed and
#        capability. Swapping models is one line, and a fair experiment to report.
# PRICES: $ per million tokens (input, output), used to report cost per question.
#         From platform.claude.com/docs/en/about-claude/models/overview.
# MAX_TURNS: a hard stop, so a confused agent can't loop (and spend) forever.
# =============================================================================
import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import anthropic

from agent_tools import TOOLS, ToolRunner, to_json

VERSION = "v0"
MODEL = "claude-sonnet-5-5"
PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0),
          "claude-haiku-5-5": (0.10, 0.50)}   # Haiku: "from" price; check the pricing page
MAX_TURNS = 40
MAX_TOKENS = 16000
LOG_DIR = Path(__file__).resolve().parent / "logs"


# =============================================================================
# SECTION 1 - The system prompt
# -----------------------------------------------------------------------------
# What the agent is told before every question. v0 keeps it short on purpose:
# the role, the study definitions, and the one rule that matters most. It does
# NOT give a step-by-step procedure; finding out what the agent does without
# one is what v0 measures. Every change to this text is a new version to log.
# =============================================================================
SYSTEM_PROMPT = """You are an assistant to a utility distribution planning engineer. \
You run PV hosting-capacity and interconnection screening studies on IEEE test \
feeders, using only the power-flow tools provided.

Study definitions (already built into the tools):
- Study condition: full sun, 25% of peak load, voltage regulators active.
- Limits: node voltage 0.95-1.05 pu (ANSI C84.1 Range A); line and transformer \
current at most 100% of rating.
- Hosting capacity at a bus: the largest PV size (kW) at that bus that causes no \
violation anywhere on the feeder. Report it to a resolution of 10 kW.
- A screening request passes if the requested PV size causes no violation.

Rules:
- Every number you report must come from a tool result. Never estimate or \
calculate electrical quantities yourself.
- When you have the answer, call submit_answer exactly once."""


# =============================================================================
# SECTION 2 - The agent loop
# -----------------------------------------------------------------------------
# 1. Send the conversation + tool list to Claude.
# 2. If Claude asks to use tools (stop_reason "tool_use"), run each one and
#    send the results back as tool_result blocks in a new "user" message.
# 3. Repeat until Claude calls submit_answer (or MAX_TURNS is reached).
# If Claude stops without submitting, it gets one reminder to submit.
# =============================================================================
def run_agent(question, model=MODEL, verbose=True, log_name=None):
    client = anthropic.Anthropic()          # reads ANTHROPIC_API_KEY from the environment
    tools = ToolRunner()
    messages = [{"role": "user", "content": question}]
    answer, reminded = None, False
    usage = {"input_tokens": 0, "output_tokens": 0}
    events, t0 = [], time.time()

    def say(text):
        if verbose:
            print(text)

    say(f"\nQUESTION: {question}\n")
    for turn in range(MAX_TURNS):
        resp = client.messages.create(model=model, max_tokens=MAX_TOKENS,
                                      system=SYSTEM_PROMPT, tools=TOOLS, messages=messages)
        usage["input_tokens"] += resp.usage.input_tokens
        usage["output_tokens"] += resp.usage.output_tokens
        messages.append({"role": "assistant", "content": resp.content})

        for block in resp.content:
            if block.type == "text" and block.text.strip():
                say(f"[agent] {block.text.strip()}")
                events.append({"turn": turn, "type": "text", "text": block.text})

        if resp.stop_reason == "tool_use":
            results = []
            for block in resp.content:
                if block.type != "tool_use":
                    continue
                if block.name == "submit_answer":
                    answer = dict(block.input)
                    out, is_error = {"status": "answer received"}, False
                else:
                    out, is_error = tools.run_tool(block.name, dict(block.input))
                say(f"  -> {block.name}({json.dumps(block.input)})"
                    + (f"\n     ERROR: {out['error']}" if is_error else
                       f"\n     {brief(block.name, out)}"))
                events.append({"turn": turn, "type": "tool_call", "name": block.name,
                               "input": dict(block.input), "output": out, "is_error": is_error})
                result = {"type": "tool_result", "tool_use_id": block.id, "content": to_json(out)}
                if is_error:
                    result["is_error"] = True
                results.append(result)
            messages.append({"role": "user", "content": results})
            if answer is not None:
                break
        elif resp.stop_reason == "end_turn" and not reminded:
            # Claude ended its turn without using submit_answer: remind it once.
            # (Any other stop reason, e.g. hitting max_tokens, ends the run.)
            reminded = True
            messages.append({"role": "user", "content":
                             "Please submit your final answer using the submit_answer tool."})
        else:
            break

    record = {
        "version": VERSION, "model": model, "question": question,
        "answer": answer, "simulations": tools.simulations,
        "tool_calls": sum(e["type"] == "tool_call" for e in events),
        "cases": tools.cases, "usage": usage, "cost_usd": cost(model, usage),
        "seconds": round(time.time() - t0, 1), "events": events,
        "finished": answer is not None,
    }
    record["log_file"] = str(save_log(record, log_name))
    say(f"\nANSWER: {json.dumps(answer, indent=2)}")
    say(f"{tools.simulations} power flows, {record['tool_calls']} tool calls, "
        f"{usage['input_tokens']:,} in / {usage['output_tokens']:,} out tokens, "
        f"~${record['cost_usd']:.3f}, {record['seconds']} s. Log: {record['log_file']}")
    return record


# =============================================================================
# SECTION 3 - Helpers: one-line result summaries, cost, logs
# =============================================================================
def brief(name, out):
    """One-line summary of a tool result for the console."""
    if name == "run_pv_case":
        status = "PASS" if out["passes"] else f"FAIL ({out['violation_count']} violations)"
        worst = out["worst_violations"][0] if out["worst_violations"] else None
        extra = f", worst: {worst['type']} at {worst['element']} = {worst['value']}" if worst else ""
        return f"{status}{extra}"
    if name == "list_pv_buses":
        return f"{len(out['buses'])} buses"
    return json.dumps(out)[:150]


def cost(model, usage):
    p_in, p_out = PRICES.get(model, (0, 0))
    return (usage["input_tokens"] * p_in + usage["output_tokens"] * p_out) / 1e6


def save_log(record, name=None):
    LOG_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = LOG_DIR / f"{VERSION}_{stamp}_{name or 'question'}.json"
    path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    return path


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Ask the hosting-capacity agent a question")
    p.add_argument("question")
    p.add_argument("--model", default=MODEL)
    a = p.parse_args()
    run_agent(a.question, model=a.model)
