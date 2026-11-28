"""
ieee123_data.py - Everything we KNOW about the IEEE 123-node feeder (data only, no logic)
========================================================================================

The 123-node feeder is the "realistic" test case: 123 buses, 91 loads, a mix of
three-, two- and single-phase lines, four voltage regulators, four capacitors,
and switches. Unlike the 13-node feeder, the model is too long to keep inside
a Python file, so it lives in the official OpenDSS files in feeders/ieee123/
(see SOURCE.md there). This module only points to those files and adds the
things the files don't contain.

Contents
--------
MASTER_FILE          the OpenDSS file to compile
SETUP_COMMANDS       regulator settings from IEEE's own run script
IEEE_TAPS            IEEE's published regulator tap positions
LINECODE_RATINGS_A   thermal rating of each line configuration, in amps
SWITCH_RATING_A      thermal rating used for every switch (assumed)
NON_PV_BUSES         buses where we never put a PV system
EXPECTED_LOAD_KW     total load at peak, used to check the model loaded correctly
load_bus_coords()    x, y position of each bus, for drawing the feeder map
"""
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / "feeders" / "ieee123"
MASTER_FILE = FOLDER / "IEEE123Master.dss"


# -----------------------------------------------------------------------------
# Regulator settings
# -----------------------------------------------------------------------------
# Copied from IEEE's run script for this feeder (Run_IEEE123Bus.DSS).
# This feeder has four regulators in a chain. If they all react at once they
# can "fight" (one taps up, the next taps down, and so on) and the power flow
# fails to settle. Allowing one tap step per control iteration, with the
# feeder-head regulator acting first (shorter delay), avoids that.
SETUP_COMMANDS = [
    "RegControl.creg1a.maxtapchange=1 Delay=15",
    "RegControl.creg2a.maxtapchange=1 Delay=30",
    "RegControl.creg3a.maxtapchange=1 Delay=30",
    "RegControl.creg4a.maxtapchange=1 Delay=30",
    "RegControl.creg3c.maxtapchange=1 Delay=30",
    "RegControl.creg4b.maxtapchange=1 Delay=30",
    "RegControl.creg4c.maxtapchange=1 Delay=30",
    "Set MaxControlIter=100",
]

# IEEE's published tap positions at peak load (from the same run script).
# Used to reproduce the IEEE base case exactly, as we did for the 13-node.
IEEE_TAPS = {
    "reg1a": 7, "reg2a": -1, "reg3a": 0, "reg3c": -1,
    "reg4a": 8, "reg4b": 1, "reg4c": 5,
}


# -----------------------------------------------------------------------------
# Thermal ratings
# -----------------------------------------------------------------------------
# Same idea as the 13-node feeder: the model has no ratings, so we add the
# ampacity of each line configuration's conductor.
#
# Conductor of each configuration (IEEE 123-node feeder data, line
# configuration tables):
#   configs 1-6   three-phase overhead, 336,400 26/7 ACSR phase conductors
#   configs 7-8   two-phase overhead,   336,400 26/7 ACSR
#   configs 9-11  single-phase overhead, 1/0 ACSR
#   config 12     three-phase underground, 1/0 AA concentric neutral cable
# VERIFY this mapping against the line configuration tables in the 123-node
# feeder data (feeder123.zip on the IEEE PES test feeder site). It matches the
# phase count of every line code in IEEELineCodes.DSS, but I could not open
# the IEEE file itself.
#
# Ampacities, from "Radial Distribution Test Feeders" (Kersting), Section II:
#   336.4 ACSR         530 A   Table 3, "Ampacity at 50 degrees C"
#   1/0 ACSR           230 A   Table 3
#   1/0 AA CN cable    175 A   Table 5, "Ampacity in 4 inch duct"
LINECODE_RATINGS_A = {
    "1": 530, "2": 530, "3": 530, "4": 530, "5": 530, "6": 530,
    "7": 530, "8": 530,
    "9": 230, "10": 230, "11": 230,
    "12": 175,
}

# The switches have no rating in the IEEE data. 600 A is assumed, as for the
# 13-node switch.
SWITCH_RATING_A = 600


# -----------------------------------------------------------------------------
# Buses where we never study PV
# -----------------------------------------------------------------------------
#   150            the source (substation) bus
#   150r, 9r, 25r, 160r   regulator outputs (inside regulator equipment)
#   *_open         dummy buses on the far side of the two normally-open
#                  switches; nothing is connected to them
#   610            480 V secondary of transformer XFM1, which is connected
#                  delta-delta (no ground) and has no loads. A grounded-wye
#                  PV on this isolated, ungrounded bus makes the power flow
#                  fail to converge even at 10 kW, so it isn't a real
#                  interconnection point in this model. (Found in the first
#                  full Sprint 3 run.)
NON_PV_BUSES = {"sourcebus", "150", "150r", "9r", "25r", "160r",
                "300_open", "94_open", "610"}

# Peak-load total from IEEE123Loads.DSS (91 loads). The test suite checks the
# compiled model against this, to catch a model that loaded only partly.
EXPECTED_LOAD_KW = 3490.0


# -----------------------------------------------------------------------------
# Feeder map coordinates
# -----------------------------------------------------------------------------
def load_bus_coords():
    """Read BusCoords.dat into {bus: (x, y)}. Lines look like '1     700     1500'."""
    coords = {}
    for line in (FOLDER / "BusCoords.dat").read_text().splitlines():
        parts = line.replace(",", " ").split()
        if len(parts) == 3:
            coords[parts[0].lower()] = (float(parts[1]), float(parts[2]))
    return coords
