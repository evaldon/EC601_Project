"""
evaluate_agent.py - Grade the agent against brute-force ground truth
====================================================================

EC601 Product Design in ECE - Emiliano Valencia-Donohue

Runs the agent on every question in questions_v0.json, compares each answer
with the correct one, and prints a scorecard. One summary row per evaluation
is appended to outputs/agent_iteration_log.csv. That file is the iteration
log for your presentations: one row per agent version, so every change you
make (better descriptions, a new tool, a prompt rule) shows up as a measured
before-and-after.

How to run (from this folder, with your API key set):
    python evaluate_agent.py --notes "baseline"                 all 10 questions, once each
    python evaluate_agent.py --only hc_675 scr_611_600          just these questions
    python evaluate_agent.py --repeats 3 --notes "baseline x3"  3 runs each (answers vary)
    python evaluate_agent.py --agent agent_v1 --notes "..."     grade a later version

Cost: roughly a few cents to a few tens of cents per question with
claude-sonnet-5-5; the scorecard prints the actual total.
"""

# =============================================================================
# SECTION 0 - Imports and options
# =============================================================================
import argparse
import importlib
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

import feeder_tools as ft

HERE = Path(__file__).resolve().parent
OUT = HERE / "outputs"
OUT.mkdir(exist_ok=True)

p = argparse.ArgumentParser(description="Evaluate the hosting-capacity agent")
p.add_argument("--agent", default="agent_v0", help="agent module to test (agent_v0, agent_v1, ...)")
p.add_argument("--questions", default="questions_v0.json")
p.add_argument("--only", nargs="*", help="question ids to run (default: all)")
p.add_argument("--repeats", type=int, default=1, help="runs per question")
p.add_argument("--model", default=None, help="override the agent's model")
p.add_argument("--notes", default="", help="what changed in this version (goes in the log)")
args = p.parse_args()

agent = importlib.import_module(args.agent)
model = args.model or agent.MODEL
questions = json.loads((HERE / args.questions).read_text())
if args.only:
    questions = [q for q in questions if q["id"] in args.only]

HC_TOLERANCE = 0.05     # hosting capacity counts as correct within 5% (user story 2)


# =============================================================================
# SECTION 1 - The answer key
# -----------------------------------------------------------------------------
# Hosting-capacity questions: read from the Sprint 3 brute-force CSV
# (mitigation = none), which also records how many power flows brute force
# needed. Screening questions: run the one requested case directly.
# =============================================================================
def answer_key(q):
    if q["type"] == "hosting_capacity":
        csv = OUT / f"mitigations_{q['feeder']}.csv"
        if csv.exists():
            df = pd.read_csv(csv, dtype={"bus": str})
            row = df[(df["bus"] == q["bus"]) & (df["mitigation"] == "none")]
            if len(row):
                r = row.iloc[0]
                return {"hc_kw": float(r["hc_kw"]), "limit": r["limit"],
                        "element": r["limit_element"], "brute_sims": int(r["n_simulations"])}
        r = ft.find_hosting_capacity(q["bus"], feeder=q["feeder"])
        return {"hc_kw": r["hc_kw"], "limit": r["limit"], "element": r["limit_element"],
                "brute_sims": r["n_simulations"]}
    r = ft.run_pv_case(q["bus"], q["kw"], feeder=q["feeder"])
    worst = r["violations"][0] if r["violations"] else {"type": "none", "element": ""}
    return {"passes": bool(r["ok"]), "limit": worst["type"], "element": worst["element"],
            "brute_sims": 1}


# =============================================================================
# SECTION 2 - Grading one answer
# -----------------------------------------------------------------------------
# value_ok       hosting capacity within 5%, or screening pass/fail correct
# limit_ok       named the right type of limit (only graded when one exists)
# element_ok     named the right place: the same line, or a node on the same bus
# traced         the reported answer matches a power flow the agent actually
#                ran (user story 5: no invented numbers). For hosting capacity:
#                it ran that exact size and it passed.
# =============================================================================
def element_key(element):
    """'line 692675' -> '692675', '680.A' -> '680' (a node is graded by its bus)."""
    e = str(element).lower().replace("line ", "").replace("transformer ", "").strip()
    return e.split(".")[0]


def grade(q, key, rec):
    a = rec["answer"] or {}
    g = {"id": q["id"], "type": q["type"], "finished": rec["finished"],
         "simulations": rec["simulations"], "brute_sims": key["brute_sims"],
         "tool_calls": rec["tool_calls"], "cost_usd": round(rec["cost_usd"], 4),
         "seconds": rec["seconds"], "log": Path(rec["log_file"]).name,
         "true_limit": key["limit"], "agent_limit": a.get("limiting_constraint"),
         "true_element": key["element"], "agent_element": a.get("limiting_element")}

    if q["type"] == "hosting_capacity":
        hc = a.get("hosting_capacity_kw")
        g.update(true_value=key["hc_kw"], agent_value=hc)
        g["value_ok"] = hc is not None and abs(hc - key["hc_kw"]) <= HC_TOLERANCE * key["hc_kw"]
        g["traced"] = any(c["bus"] == q["bus"] and c["mitigation"] == "none" and c["passes"]
                          and abs(c["pv_kw"] - (hc or -1)) < 0.5 for c in rec["cases"])
        has_limit = True
    else:
        passes = a.get("passes")
        g.update(true_value=key["passes"], agent_value=passes)
        g["value_ok"] = passes is not None and passes == key["passes"]
        g["traced"] = any(c["bus"] == q["bus"] and abs(c["pv_kw"] - q["kw"]) < 0.5
                          and c["mitigation"] == "none" and c["passes"] == passes
                          for c in rec["cases"])
        has_limit = not key["passes"]

    g["limit_ok"] = (a.get("limiting_constraint") == key["limit"]) if has_limit else None
    g["element_ok"] = (element_key(key["element"]) in str(a.get("limiting_element", "")).lower()
                       if has_limit else None)
    return g


# =============================================================================
# SECTION 3 - Run everything, print the scorecard, update the iteration log
# =============================================================================
rows = []
print(f"Evaluating {args.agent} ({model}): {len(questions)} questions x {args.repeats} run(s)")
for q in questions:
    key = answer_key(q)
    for rep in range(args.repeats):
        rec = agent.run_agent(q["question"], model=model, verbose=False,
                              log_name=f"{q['id']}_r{rep + 1}")
        g = grade(q, key, rec)
        g["run"] = rep + 1
        rows.append(g)
        mark = "OK " if g["value_ok"] else "XX "
        print(f"  {mark}{q['id']:<14} run {rep + 1}: agent {g['agent_value']!s:>6} | "
              f"true {g['true_value']!s:>6} | limit {g['agent_limit']!s:<12} "
              f"(true {key['limit']}) | {g['simulations']} sims | ${g['cost_usd']:.3f}")

df = pd.DataFrame(rows)
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
detail = OUT / f"agent_eval_{agent.VERSION}_{stamp}.csv"
df.to_csv(detail, index=False)


def rate(col, subset=None):
    s = (df if subset is None else df[subset])[col].dropna()
    return round(100 * s.astype(bool).mean(), 1) if len(s) else None


hc = df["type"] == "hosting_capacity"
summary = {
    "date": stamp, "version": agent.VERSION, "model": model, "notes": args.notes,
    "questions": len(questions), "runs": len(df),
    "finished_pct": rate("finished"),
    "hc_accuracy_pct": rate("value_ok", hc),
    "screening_accuracy_pct": rate("value_ok", ~hc),
    "limit_accuracy_pct": rate("limit_ok"),
    "element_accuracy_pct": rate("element_ok"),
    "traced_pct": rate("traced"),
    "avg_sims_hc": round(df.loc[hc, "simulations"].mean(), 1) if hc.any() else None,
    "avg_brute_sims_hc": round(df.loc[hc, "brute_sims"].mean(), 1) if hc.any() else None,
    "avg_cost_usd": round(df["cost_usd"].mean(), 4),
    "total_cost_usd": round(df["cost_usd"].sum(), 3),
}

print("\n" + "=" * 60)
print(f"SCORECARD  {agent.VERSION}  ({model})")
print("=" * 60)
labels = {
    "finished_pct": "Finished (submitted an answer)",
    "hc_accuracy_pct": "Hosting capacity within 5%",
    "screening_accuracy_pct": "Screening pass/fail correct",
    "limit_accuracy_pct": "Correct limiting constraint",
    "element_accuracy_pct": "Correct limiting element",
    "traced_pct": "Answer traced to a power flow",
}
for k, label in labels.items():
    v = summary[k]
    print(f"  {label:<36} {'n/a' if v is None else f'{v:.0f}%'}")
print(f"  {'Power flows per HC question':<36} {summary['avg_sims_hc']} "
      f"(brute force: {summary['avg_brute_sims_hc']})")
print(f"  {'Cost':<36} ${summary['total_cost_usd']:.2f} total, "
      f"${summary['avg_cost_usd']:.3f} per run")

log = OUT / "agent_iteration_log.csv"
pd.DataFrame([summary]).to_csv(log, mode="a", header=not log.exists(), index=False)
print(f"\nDetails: outputs/{detail.name}")
print(f"Iteration log updated: outputs/{log.name}")
print("Read the logs/ files for any question marked XX to see where the agent went wrong.")
