# IEEE 123-node test feeder: OpenDSS model files

These are the official OpenDSS model files for the IEEE 123-node test feeder,
unmodified, from EPRI's OpenDSS test cases as mirrored by DSS-Extensions:

- Repository: https://github.com/dss-extensions/electricdss-tst
- Folder: `Version8/Distrib/IEEETestCases/123Bus/` (commit 3b20839, June 2024)
- `IEEELineCodes.DSS` comes from the parent folder `Version8/Distrib/IEEETestCases/`.
  In the original repo, the 123Bus folder only holds a one-line file that redirects
  to it, so the real file is copied here so the folder works on its own.

OpenDSS and its test cases are distributed by EPRI under a BSD-style open-source license.

| File | Contents |
|---|---|
| `IEEE123Master.dss` | Source, feeder-head regulator, lines, switches, capacitors |
| `IEEELineCodes.DSS` | Impedance of each line configuration (line codes 1-12, 300+, 400, 601+) |
| `IEEE123Regulators.DSS` | The three downstream voltage regulators |
| `IEEE123Loads.DSS` | 91 spot loads, 3,490 kW + 1,920 kvar in total |
| `BusCoords.dat` | x, y position of each bus (used to draw the feeder map) |

Do not edit these files. Anything we add or change (line ratings, settings)
is applied from Python in `ieee123_data.py` and `feeder_tools.py`, so the
original model stays intact.
