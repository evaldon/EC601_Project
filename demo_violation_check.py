"""
Live demo: the violation checker (and, from Sprint 3, the mitigation finder)
============================================================================

EC601 Product Design in ECE - Emiliano Valencia-Donohue

Simulates what an interconnection engineer does when a solar application
arrives: connect the proposed PV in the model, run the power flow, and check
every voltage and every wire against its limit. If it fails, try fixes in
order of cost until one works.

Ways to run it (from this folder):

    python3 demo_violation_check.py
        Sprint 2 scripted demo: a request that passes, then one that fails.
        Press Enter to move from one to the next.

    python3 demo_violation_check.py 675 2500
        Check any bus and PV size you choose (handy for audience questions).

    python3 demo_violation_check.py 675 2500 --mitigation volt_var
        Same, with one mitigation applied.

    python3 demo_violation_check.py 680 4600 --fix
        Sprint 3 demo: check the request, and if it fails, try each mitigation
        from cheapest to most expensive and report the first one that passes.

    Add --feeder ieee123 to any of these to use the 123-node feeder.
"""
import argparse

import feeder_tools as ft


# =============================================================================
# SECTION 1 - Printing results
# =============================================================================
def describe(v):
    """Turn one violation dict into a sentence."""
    if v["type"] == "overvoltage":
        return f"OVERVOLTAGE   node {v['element']:<8} {v['value']:.4f} pu  (limit {v['limit']} pu)"
    if v["type"] == "undervoltage":
        return f"UNDERVOLTAGE  node {v['element']:<8} {v['value']:.4f} pu  (limit {v['limit']} pu)"
    if v["type"] == "thermal":
        return f"THERMAL       {v['element']:<16} {v['value']:.0f}% of rating  (limit 100%)"
    return "Power flow did not converge (the feeder cannot operate at this size)"


def screen(bus, kw, mitigation="none", feeder="ieee13", max_shown=8):
    """Run one interconnection screen and print the result."""
    print("\n" + "=" * 72)
    print(f"Interconnection request: {kw:,.0f} kW of solar at bus {bus} ({feeder})")
    print(f"Mitigation: {ft.MITIGATIONS[mitigation]}")
    print(f"Study condition: full sun, {ft.STUDY_LOAD_MULT:.0%} of peak load")
    print("=" * 72)
    r = ft.run_pv_case(bus, kw, mitigation=mitigation, feeder=feeder)

    if "max_v_pu" in r:
        print(f"Highest voltage: {r['max_v_pu']:.4f} pu at node {r['max_v_node']}")
        print(f"Highest loading: {r['max_loading_pct']:.0f}% on {r['max_loading_element']}")
        print(f"PV output: {r['pv_kw_out']:,.0f} kW, {r['pv_kvar']:+,.0f} kvar"
              + (f"   battery: {r['storage_kw']:+,.0f} kW" if r["storage_kw"] else ""))

    if r["ok"]:
        print("\nRESULT: PASS - no voltage or thermal violations.")
    else:
        n = len(r["violations"])
        print(f"\nRESULT: FAIL - {n} violation{'s' if n > 1 else ''} (worst first):")
        for v in r["violations"][:max_shown]:
            print("   " + describe(v))
        if n > max_shown:
            print(f"   ... and {n - max_shown} more")
    return r


# =============================================================================
# SECTION 2 - Finding a fix (Sprint 3)
# -----------------------------------------------------------------------------
# Try the mitigations from cheapest to most expensive and stop at the first
# one that passes. This is the fixed procedure a script would follow; the
# agent will have to reach the same answer by reasoning about the violations.
# =============================================================================
def find_fix(bus, kw, feeder="ieee13"):
    r = screen(bus, kw, feeder=feeder)
    if r["ok"]:
        return "none"
    print("\nTrying mitigations, cheapest first:")
    for m in list(ft.MITIGATIONS)[1:]:
        rm = ft.run_pv_case(bus, kw, mitigation=m, feeder=feeder)
        worst = rm["violations"][0] if rm["violations"] else None
        status = "PASS" if rm["ok"] else f"fail ({describe(worst).split()[0].lower()})"
        print(f"   {ft.MITIGATIONS[m]:<60} {status}")
        if rm["ok"]:
            print(f"\nRECOMMENDATION: {ft.MITIGATIONS[m]}")
            return m
    print("\nRECOMMENDATION: no single mitigation is enough; a grid upgrade is needed.")
    return None


# =============================================================================
# SECTION 3 - Command line
# =============================================================================
if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("bus", nargs="?")
    p.add_argument("kw", nargs="?", type=float)
    p.add_argument("--mitigation", default="none", choices=list(ft.MITIGATIONS))
    p.add_argument("--feeder", default="ieee13", choices=list(ft.FEEDERS))
    p.add_argument("--fix", action="store_true", help="try mitigations if it fails")
    a = p.parse_args()

    try:
        if a.bus and a.kw:
            if a.fix:
                find_fix(a.bus, a.kw, a.feeder)
            else:
                screen(a.bus, a.kw, a.mitigation, a.feeder)
        else:
            # Sprint 2 scripted demo: one request that fits, then one that doesn't.
            screen("675", 1000)
            input("\nPress Enter for the next request...")
            screen("675", 6000)
            input("\nPress Enter to see the hosting capacity at this bus...")
            hc = ft.find_hosting_capacity("675")
            print(f"\nHosting capacity at bus 675: {hc['hc_kw']:,} kW, "
                  f"limited by {hc['limit']} at {hc['limit_element']} "
                  f"({hc['n_simulations']} power flows)")
    except ValueError as err:          # e.g. a bus that doesn't exist
        print(f"\nError: {err}")
