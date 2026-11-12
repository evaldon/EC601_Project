"""
ieee13_data.py - Everything we KNOW about the IEEE 13-node feeder (data only, no logic)
======================================================================================

Keeping data separate from code means feeder_tools.py can later work on a
different feeder (e.g. the IEEE 123-node) by swapping in a new data file.

Contents
--------
IEEE13_DSS            the feeder model in the OpenDSS language (same as Sprint 1)
IEEE_REFERENCE_PU     IEEE published bus voltages, peak load (validation answer key)
IEEE_REFERENCE_TAPS   IEEE published regulator tap positions
LINE_RATINGS_A        current (thermal) rating of every line, in amps  <- NEW
BUS_LAYOUT            x, y position of each bus for drawing the feeder map  <- NEW
FEEDER_EDGES          which buses connect to which, for drawing the map  <- NEW
"""

IEEE13_DSS = r"""
Clear
Set DefaultBaseFrequency=60

New Circuit.IEEE13Nodeckt
~ basekv=115 pu=1.0001 phases=3 bus1=SourceBus
~ Angle=30
~ MVAsc3=20000 MVAsc1=21000

New Transformer.Sub Phases=3 Windings=2 XHL=(8 1000 /)
~ wdg=1 bus=SourceBus conn=delta kv=115  kva=5000 %r=(.5 1000 /)
~ wdg=2 bus=650       conn=wye   kv=4.16 kva=5000 %r=(.5 1000 /)

New Transformer.Reg1 phases=1 XHL=0.01 kVAs=[1666 1666]
~ Buses=[650.1 RG60.1] kVs=[2.4 2.4] %LoadLoss=0.01
New RegControl.Reg1 transformer=Reg1 winding=2 vreg=122 band=2 ptratio=20 ctprim=700 R=3 X=9
New Transformer.Reg2 phases=1 XHL=0.01 kVAs=[1666 1666]
~ Buses=[650.2 RG60.2] kVs=[2.4 2.4] %LoadLoss=0.01
New RegControl.Reg2 transformer=Reg2 winding=2 vreg=122 band=2 ptratio=20 ctprim=700 R=3 X=9
New Transformer.Reg3 phases=1 XHL=0.01 kVAs=[1666 1666]
~ Buses=[650.3 RG60.3] kVs=[2.4 2.4] %LoadLoss=0.01
New RegControl.Reg3 transformer=Reg3 winding=2 vreg=122 band=2 ptratio=20 ctprim=700 R=3 X=9

New Transformer.XFM1 Phases=3 Windings=2 XHL=2
~ wdg=1 bus=633 conn=Wye kv=4.16  kva=500 %r=.55 XHT=1
~ wdg=2 bus=634 conn=Wye kv=0.480 kva=500 %r=.55 XLT=1

New Linecode.mtx601 nphases=3 BaseFreq=60 units=mi
~ rmatrix=(0.3465 | 0.1560 0.3375 | 0.1580 0.1535 0.3414)
~ xmatrix=(1.0179 | 0.5017 1.0478 | 0.4236 0.3849 1.0348)
New Linecode.mtx602 nphases=3 BaseFreq=60 units=mi
~ rmatrix=(0.7526 | 0.1580 0.7475 | 0.1560 0.1535 0.7436)
~ xmatrix=(1.1814 | 0.4236 1.1983 | 0.5017 0.3849 1.2112)
New Linecode.mtx603 nphases=2 BaseFreq=60 units=mi
~ rmatrix=(1.3238 | 0.2066 1.3294)
~ xmatrix=(1.3569 | 0.4591 1.3471)
New Linecode.mtx604 nphases=2 BaseFreq=60 units=mi
~ rmatrix=(1.3238 | 0.2066 1.3294)
~ xmatrix=(1.3569 | 0.4591 1.3471)
New Linecode.mtx605 nphases=1 BaseFreq=60 units=mi
~ rmatrix=(1.3292)
~ xmatrix=(1.3475)
New Linecode.mtx606 nphases=3 BaseFreq=60 units=mi
~ rmatrix=[0.791721 | 0.318476 0.781649 | 0.28345 0.318476 0.791721]
~ xmatrix=[0.438352 | 0.0276838 0.396697 | -0.0184204 0.0276838 0.438352]
~ cmatrix=[383.948 | 0 383.948 | 0 0 383.948]
New Linecode.mtx607 nphases=1 BaseFreq=60 units=mi
~ rmatrix=(1.3425)
~ xmatrix=(0.5124)
~ cmatrix=[236]

New Load.671   Bus1=671.1.2.3 Phases=3 Conn=Delta Model=1 kV=4.16  kW=1155 kvar=660
New Load.634a  Bus1=634.1     Phases=1 Conn=Wye   Model=1 kV=0.277 kW=160  kvar=110
New Load.634b  Bus1=634.2     Phases=1 Conn=Wye   Model=1 kV=0.277 kW=120  kvar=90
New Load.634c  Bus1=634.3     Phases=1 Conn=Wye   Model=1 kV=0.277 kW=120  kvar=90
New Load.645   Bus1=645.2     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=170  kvar=125
New Load.646   Bus1=646.2.3   Phases=1 Conn=Delta Model=2 kV=4.16  kW=230  kvar=132
New Load.692   Bus1=692.3.1   Phases=1 Conn=Delta Model=5 kV=4.16  kW=170  kvar=151
New Load.675a  Bus1=675.1     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=485  kvar=190
New Load.675b  Bus1=675.2     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=68   kvar=60
New Load.675c  Bus1=675.3     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=290  kvar=212
New Load.611   Bus1=611.3     Phases=1 Conn=Wye   Model=5 kV=2.4   kW=170  kvar=80
New Load.652   Bus1=652.1     Phases=1 Conn=Wye   Model=2 kV=2.4   kW=128  kvar=86
New Load.670a  Bus1=670.1     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=17   kvar=10
New Load.670b  Bus1=670.2     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=66   kvar=38
New Load.670c  Bus1=670.3     Phases=1 Conn=Wye   Model=1 kV=2.4   kW=117  kvar=68

New Capacitor.Cap1 Bus1=675   phases=3 kVAR=600 kV=4.16
New Capacitor.Cap2 Bus1=611.3 phases=1 kVAR=100 kV=2.4

New Line.650632 Phases=3 Bus1=RG60.1.2.3 Bus2=632.1.2.3 LineCode=mtx601 Length=2000 units=ft
New Line.632670 Phases=3 Bus1=632.1.2.3  Bus2=670.1.2.3 LineCode=mtx601 Length=667  units=ft
New Line.670671 Phases=3 Bus1=670.1.2.3  Bus2=671.1.2.3 LineCode=mtx601 Length=1333 units=ft
New Line.671680 Phases=3 Bus1=671.1.2.3  Bus2=680.1.2.3 LineCode=mtx601 Length=1000 units=ft
New Line.632633 Phases=3 Bus1=632.1.2.3  Bus2=633.1.2.3 LineCode=mtx602 Length=500  units=ft
New Line.632645 Phases=2 Bus1=632.3.2    Bus2=645.3.2   LineCode=mtx603 Length=500  units=ft
New Line.645646 Phases=2 Bus1=645.3.2    Bus2=646.3.2   LineCode=mtx603 Length=300  units=ft
New Line.692675 Phases=3 Bus1=692.1.2.3  Bus2=675.1.2.3 LineCode=mtx606 Length=500  units=ft
New Line.671684 Phases=2 Bus1=671.1.3    Bus2=684.1.3   LineCode=mtx604 Length=300  units=ft
New Line.684611 Phases=1 Bus1=684.3      Bus2=611.3     LineCode=mtx605 Length=300  units=ft
New Line.684652 Phases=1 Bus1=684.1      Bus2=652.1     LineCode=mtx607 Length=800  units=ft

New Line.671692 Phases=3 Bus1=671 Bus2=692 Switch=y r1=1e-4 r0=1e-4 x1=0.000 x0=0.000 c1=0.000 c0=0.000

Set VoltageBases=[115, 4.16, .48]
CalcVoltageBases
"""

# -----------------------------------------------------------------------------
# IEEE published solution (peak load) - the validation answer key
# -----------------------------------------------------------------------------
# {bus: {phase: voltage in pu}}, phase 1 = A, 2 = B, 3 = C, None = no such phase.
IEEE_REFERENCE_PU = {
    "650":  {1: 1.0000, 2: 1.0000, 3: 1.0000},
    "rg60": {1: 1.0625, 2: 1.0500, 3: 1.0687},
    "632":  {1: 1.0210, 2: 1.0420, 3: 1.0174},
    "633":  {1: 1.0180, 2: 1.0401, 3: 1.0148},
    "634":  {1: 0.9940, 2: 1.0218, 3: 0.9960},
    "645":  {1: None,   2: 1.0329, 3: 1.0155},
    "646":  {1: None,   2: 1.0311, 3: 1.0134},
    "671":  {1: 0.9900, 2: 1.0529, 3: 0.9778},
    "680":  {1: 0.9900, 2: 1.0529, 3: 0.9778},
    "684":  {1: 0.9881, 2: None,   3: 0.9758},
    "611":  {1: None,   2: None,   3: 0.9738},
    "652":  {1: 0.9825, 2: None,   3: None},
    "692":  {1: 0.9900, 2: 1.0529, 3: 0.9777},
    "675":  {1: 0.9835, 2: 1.0553, 3: 0.9758},
}
IEEE_REFERENCE_TAPS = {"reg1": 10, "reg2": 8, "reg3": 11}


# -----------------------------------------------------------------------------
# Thermal ratings (NEW in Sprint 2)
# -----------------------------------------------------------------------------
# A thermal rating is the most current a wire can carry continuously without
# overheating. The IEEE 13-node .dss model does not include ratings, so OpenDSS
# gives every line a default of 400 A (that is why Sprint 1 flagged the switch
# at 139%). Here each line gets the ampacity of the conductor that the IEEE
# feeder document specifies for its configuration.
#
# Source: W. H. Kersting, "Radial Distribution Test Feeders" (IEEE PES
# Distribution System Analysis Subcommittee), Section II, Basic Data:
#   Table 3  overhead conductors, "Ampacity at 50 degrees C"
#   Table 5  concentric neutral 15 kV AA cable, "Ampacity in 4 inch duct"
#   Table 6  tape shielded 15 kV AA cable, "Ampacity in 4 inch duct"
# Which conductor each line uses comes from the 13-node feeder's
# overhead/underground line configuration tables (configs 601-607).
#
# The switch is the one ASSUMED value: the feeder data lists it only as
# "671 692 0 Switch", with no rating. 600 A is a common rating for
# distribution switches.
LINE_RATINGS_A = {
    # line name : amps        conductor (IEEE configuration)          source
    "650632": 730,          # 556,500 26/7 ACSR overhead (601)      Table 3
    "632670": 730,          # 556,500 26/7 ACSR overhead (601)      Table 3
    "670671": 730,          # 556,500 26/7 ACSR overhead (601)      Table 3
    "671680": 730,          # 556,500 26/7 ACSR overhead (601)      Table 3
    "632633": 340,          # 4/0 6/1 ACSR overhead (602)           Table 3
    "632645": 230,          # 1/0 ACSR overhead (603)               Table 3
    "645646": 230,          # 1/0 ACSR overhead (603)               Table 3
    "671684": 230,          # 1/0 ACSR overhead (604)               Table 3
    "684611": 230,          # 1/0 ACSR overhead (605)               Table 3
    "692675": 260,          # 250 kcmil AA concentric neutral cable (606)  Table 5
    "684652": 165,          # 1/0 AA tape shielded cable (607)      Table 6
    "671692": 600,          # switch                                ASSUMED
}
# Transformers and regulators are rated from their kVA automatically by OpenDSS.


# -----------------------------------------------------------------------------
# Feeder map layout (NEW in Sprint 2)
# -----------------------------------------------------------------------------
# Schematic positions that reproduce the shape of the IEEE one-line diagram
# (substation at the top, laterals to the left and right). Distances are not
# to scale; this is only for drawing.
BUS_LAYOUT = {
    "650":  (2.0, 6.0),
    "rg60": (2.0, 5.3),
    "646":  (0.0, 4.5), "645": (1.0, 4.5), "632": (2.0, 4.5),
    "633":  (3.3, 4.5), "634": (4.5, 4.5),
    "670":  (2.0, 3.5),
    "611":  (0.0, 2.5), "684": (1.0, 2.5), "671": (2.0, 2.5),
    "692":  (3.3, 2.5), "675": (4.5, 2.5),
    "652":  (1.0, 1.2), "680": (2.0, 1.2),
}
FEEDER_EDGES = [
    ("650", "rg60", "regulator"), ("rg60", "632", "line"),
    ("632", "645", "line"), ("645", "646", "line"),
    ("632", "633", "line"), ("633", "634", "transformer"),
    ("632", "670", "line"), ("670", "671", "line"),
    ("671", "684", "line"), ("684", "611", "line"), ("684", "652", "line"),
    ("671", "692", "switch"), ("692", "675", "line"),
    ("671", "680", "line"),
]
