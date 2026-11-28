# Hosting-capacity agent: Sprints 2-3 and agent v0

EC601 Product Design in ECE, Emiliano Valencia-Donohue

## Files

| File | What it is |
|---|---|
| `ieee13_data.py` | 13-node data: feeder model, IEEE answer key, line ratings, map layout |
| `ieee123_data.py` | 123-node data: model location, regulator settings, ratings, map coordinates |
| `feeders/ieee123/` | Official OpenDSS model files for the 123-node feeder (see `SOURCE.md`) |
| `feeder_tools.py` | The tool layer: load, solve, add PV, mitigations, check limits, find hosting capacity |
| `tests/test_feeder_tools.py` | 25 automated tests for the tool layer |
| `sprint2_brute_force.py` | Sprint 2: hosting capacity at every 13-node bus, Figures 4-5 |
| `sprint3_mitigations.py` | Sprint 3: every bus x every mitigation on both feeders, Figures 6-8 |
| `demo_violation_check.py` | Live demo: violation checker and mitigation finder |
| `agent_tools.py` | The tools the agent can call, and what it sees about each one |
| `agent_v0.py` | The agent: system prompt + tool-use loop with Claude, logs every step |
| `questions_v0.json` | 10 evaluation questions (6 hosting capacity, 4 screening) |
| `evaluate_agent.py` | Grades the agent against brute force; appends to the iteration log |
| `tests/test_agent_tools.py` | 5 tests for the agent's tools (no API key needed) |

## Setup (once)

```
python -m pip install "opendssdirect.py[extras]" matplotlib pandas pytest anthropic
```

(On a Mac, use `python3` everywhere `python` appears.)

## Run

```
python -m pytest -v                               # expect 30 passed (about a minute)
python sprint3_mitigations.py --feeder ieee13     # 13-node only, under a minute
python sprint3_mitigations.py                     # both feeders, roughly 10-20 minutes
python sprint3_mitigations.py --quick             # 123-node three-phase buses only
python sprint3_mitigations.py --plot-only         # redraw figures without re-simulating
python demo_violation_check.py 680 4600 --fix     # fail, then try fixes cheapest-first
python demo_violation_check.py 60 800 --feeder ieee123 --mitigation volt_var
```

Figures and CSV files are written to `outputs/`.

## Data sources

- 13-node line ratings: conductor tables (Tables 3, 5, 6) of the IEEE "Radial
  Distribution Test Feeders" document. The 671-692 switch rating (600 A) is assumed.
- 123-node model: EPRI OpenDSS test case files, unmodified (`feeders/ieee123/SOURCE.md`).
- 123-node line ratings: same ampacity tables. Which conductor each configuration
  uses is listed in `ieee123_data.py`; check that mapping against the 123-node
  line configuration table. Switch ratings (600 A) are assumed.
- Volt-VAR curve: IEEE 1547-2018 Category B default settings.

## Agent v0

1. Create an API key at https://platform.claude.com (Settings, API keys) and add billing credit.
2. Store it as an environment variable, never in code. Windows PowerShell:
   `setx ANTHROPIC_API_KEY "sk-ant-..."`, then close and reopen the terminal.
3. Run:

```
python -m pytest -v                                    # expect 30 passed
python agent_v0.py "What is the PV hosting capacity at bus 675 on the IEEE 13-node feeder?"
python evaluate_agent.py --only hc_675 --notes "first try"
python evaluate_agent.py --notes "v0 baseline"
```

`evaluate_agent.py` needs `outputs/mitigations_ieee13.csv` from the Sprint 3 run.
Each agent run is logged in `logs/`; each evaluation adds one row to
`outputs/agent_iteration_log.csv`.
