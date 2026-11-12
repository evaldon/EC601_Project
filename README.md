# Hosting-capacity agent: Sprint 2

EC601 Product Design in ECE, Emiliano Valencia-Donohue

## Files

| File | What it is |
|---|---|
| `ieee13_data.py` | Data only: the feeder model, IEEE answer key, line ratings, map layout |
| `feeder_tools.py` | The tool layer: one function per job (load, solve, add PV, check limits, find hosting capacity) |
| `tests/test_feeder_tools.py` | 12 automated tests for the tool layer |
| `sprint2_brute_force.py` | Hosting capacity at every bus (ground truth) + Figures 4 and 5 |
| `demo_violation_check.py` | Live demo for the presentation |

Keep all of these in one folder, with `tests/` as a subfolder.

## Setup (once)

```
python3 -m pip install "opendssdirect.py[extras]" matplotlib pandas pytest
```

## Run

```
python3 -m pytest -v                 # run the tests: expect 12 passed
python3 sprint2_brute_force.py       # sweep every bus; figures go to outputs/
python3 demo_violation_check.py      # scripted live demo (press Enter between steps)
python3 demo_violation_check.py 652 500   # check any bus and PV size
```

## Before presenting

The line ratings in `ieee13_data.py` (`LINE_RATINGS_A`) must be checked against the
conductor table in the IEEE 13-node feeder document. The two underground cables
and the switch rating are the least certain.
