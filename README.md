# Hosting Capacity Labs

**Learn how much solar a power distribution feeder can take, by predicting, then simulating.**

EC601 Product Design in ECE, Boston University - Emiliano Valencia-Donohue

Three guided Jupyter labs for engineering students. Each one follows the same loop: **predict** an outcome, **run** a real utility power-flow simulation (OpenDSS, on the IEEE 13-node test feeder), then **explain** the gap. The answers are computed live, never stored in the notebook.

| Lab | Topic | What students discover |
|---|---|---|
| 1 | The weakest wire | Solar raises voltage; hosting capacity is set by the weakest cable, line or transformer, and varies 13x across one small feeder |
| 2 | Reactive power and regulators | Absorbing reactive power helps voltage-limited buses but hurts thermal-limited ones; voltage regulators make voltage a sawtooth and "remember" the morning |
| 3 | A whole day | A snapshot study says a battery doubles hosting capacity; over a real day it can add nothing, depending on its charging rule. An export limit's gain costs ~15% of the solar energy |

## Results at a glance

Every number comes from an OpenDSS power flow on the IEEE 13-node feeder. Figures are in `outputs/`.

- **Hosting capacity ranges from 440 kW to 6,000 kW** across 12 buses; 8 of 12 are limited by a wire or transformer's current rating, not voltage (`fig4_hc_by_bus.png`).
- **A snapshot study says a battery doubles hosting capacity. Over a whole clear day it adds 0%** if it charges from all solar (it is full by 09:30), **+43%** if it charges only the excess, **+69%** if it also starts the day empty (`fig9`, `fig11`).
- **A 70% export limit keeps its +43%, but throws away 15.4% of the day's solar** at every bus (`fig10`).
- **Snapshots overstate hosting capacity at voltage-limited buses.** At 5 of the 6 buses that are voltage-limited over a day, the snapshot is 11-34% too high, because voltage regulators carry their tap position over from the morning. At bus 646: 1,100 kW in a snapshot, 800 kW over a day (`fig12_regulator_memory_ieee13.png`).

## Setup (once)

```
python -m pip install "opendssdirect.py[extras]" matplotlib pandas pytest notebook
```

(On a Mac, use `python3` everywhere `python` appears.)

## Do a lab

```
python -m notebook labs
```

Open a lab and run the cells from the top (Shift+Enter). Write your prediction where it says `my_prediction = ""` before running the next cell. The notebooks are saved without outputs, so the answers stay hidden until you run them.

## Run the studies behind the labs

```
python -m pytest tests -v                         # automated tests of the tool layer
python sprint2_brute_force.py                     # hosting capacity at every 13-node bus (Figures 4-5)
python sprint3_mitigations.py --feeder ieee13     # snapshot mitigations (Figures 6-7), under a minute
python sprint4_timeseries.py                      # whole-day study (Figures 9-12), about 8 minutes
python sprint4_timeseries.py --plot-only          # redraw Figures 9-12 from saved results
```

Figures and CSV files are written to `outputs/`.

## Files

| File | What it is |
|---|---|
| `labs/` | The three student labs (Jupyter notebooks) |
| `lab_helpers.py` | Prediction checking and plotting helpers used by the labs |
| `feeder_tools.py` | Tool layer: load a feeder, add PV and mitigations, solve, check limits, find hosting capacity |
| `timeseries_tools.py` | Whole-day (quasi-static time-series) studies: sun and load profiles, battery rules, daily hosting capacity |
| `ieee13_data.py`, `ieee123_data.py`, `feeders/ieee123/` | Feeder models and ratings (data only) |
| `sprint2_brute_force.py`, `sprint3_mitigations.py`, `sprint4_timeseries.py` | The studies that produced the results and figures |
| `demo_violation_check.py` | Command-line violation checker (`python demo_violation_check.py 675 1000 --fix`) |
| `tests/` | Automated tests |
| `user_test/quiz.md` | Before/after quiz used to test the labs with students |

## Study assumptions

- Snapshot condition: full sun, 25% of peak load, regulators active.
- Limits: ANSI C84.1 Range A (0.95-1.05 pu at every node); thermal 100% of normal rating.
- Hosting capacity: largest PV at one bus before the **first** violation as the PV grows (100 kW, then 10 kW steps).
- Whole day: June 21, Boston, clear-sky sun (Meinel model), 15-minute steps. The daily load curve is **synthetic** (25% of peak at noon, evening peak), not measured.
- Battery: 50% of the PV's kW, 4 hours, 90% charging efficiency. Inverters: 1.1 x panel kW.

## Data sources

- 13-node line ratings: conductor tables (Tables 3, 5, 6) of the IEEE "Radial
  Distribution Test Feeders" document. The 671-692 switch rating (600 A) is assumed.
- 123-node model: EPRI OpenDSS test case files, unmodified (`feeders/ieee123/SOURCE.md`).
- 123-node line ratings: same ampacity tables. Which conductor each configuration
  uses is listed in `ieee123_data.py`; check that mapping against the 123-node
  line configuration table. Switch ratings (600 A) are assumed.
- Volt-VAR curve: IEEE 1547-2018 Category B default settings.

## How the project evolved

The project started as an AI agent that ran these studies for utility engineers. Testing it showed that the hard part wasn't automation, it was understanding: the agent once read a regulator's "sawtooth" correctly but still gave the wrong hosting capacity, because the definition was ambiguous. The project pivoted to teaching that understanding directly. The agent code is kept in `archive/agent_v0/`.
