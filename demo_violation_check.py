"""
Live demo: the violation checker
================================

EC601 Product Design in ECE - Emiliano Valencia-Donohue

Simulates what an interconnection engineer does when a solar application
arrives: connect the proposed PV in the model, run the power flow, and check
every voltage and every wire against its limit.

Two ways to run it (from this folder):

    python3 demo_violation_check.py
        Scripted demo: a request that passes, then one that fails.
        Press Enter to move from one to the next.

    python3 demo_violation_check.py 675 2500
        Check any bus and PV size you choose (handy for audience questions).
"""
import sys

import feeder_tools as ft


def describe(v):
    """Turn one violation dict into a sentence."""
    if v["type"] == "overvoltage":
        return f"OVERVOLTAGE   node {v['element']:<8} {v['value']:.4f} pu  (limit {v['limit']} pu)"
    if v["type"] == "undervoltage":
        return f"UNDERVOLTAGE  node {v['element']:<8} {v['value']:.4f} pu  (limit {v['limit']} pu)"
    if v["type"] == "thermal":
        return f"THERMAL       {v['element']:<16} {v['value']:.0f}% of rating  (limit 100%)"
    return "Power flow did not converge (the feeder cannot operate at this size)"


def screen(bus, kw):
    """Run one interconnection screen and print the result."""
    print("\n" + "=" * 72)
    print(f"Interconnection request: {kw:,.0f} kW of solar at bus {bus}")
    print(f"Study condition: full sun, {ft.STUDY_LOAD_MULT:.0%} of peak load")
    print("=" * 72)
    r = ft.run_pv_case(bus, kw)

    if "max_v_pu" in r:
        print(f"Highest voltage: {r['max_v_pu']:.4f} pu at node {r['max_v_node']}")
        print(f"Highest loading: {r['max_loading_pct']:.0f}% on {r['max_loading_element']}")

    if r["ok"]:
        print("\nRESULT: PASS - no voltage or thermal violations.")
    else:
        n = len(r["violations"])
        print(f"\nRESULT: FAIL - {n} violation{'s' if n > 1 else ''} (worst first):")
        for v in r["violations"][:8]:
            print("   " + describe(v))
        if n > 8:
            print(f"   ... and {n - 8} more")
    return r


if __name__ == "__main__":
    if len(sys.argv) == 3:
        try:
            screen(sys.argv[1], float(sys.argv[2]))
        except ValueError as err:          # e.g. a bus that doesn't exist
            print(f"\nError: {err}")
    else:
        # Scripted demo: one request that fits, then one that doesn't.
        screen("675", 1000)
        input("\nPress Enter for the next request...")
        screen("675", 6000)
        input("\nPress Enter to see the hosting capacity at this bus...")
        hc = ft.find_hosting_capacity("675")
        print(f"\nHosting capacity at bus 675: {hc['hc_kw']:,} kW, "
              f"limited by {hc['limit']} at {hc['limit_element']} "
              f"({hc['n_simulations']} power flows)")
