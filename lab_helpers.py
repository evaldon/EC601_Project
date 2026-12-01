"""
lab_helpers.py - Small helpers for the study labs (labs/*.ipynb)
================================================================

Every lab follows the same loop:  PREDICT -> RUN -> EXPLAIN.
  1. You write your prediction in a variable (e.g. my_prediction = "up").
  2. The next cell runs OpenDSS and works out the true answer.
  3. check() compares the two and prints feedback.

The answers are never stored in the notebook: they are computed by the
power flow every time, so the lab can't drift out of date.
"""

import textwrap

import matplotlib.pyplot as plt

INK, INK_MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"
LIMIT_COLORS = {"overvoltage": "#2a78d6", "thermal": "#eb6834", "none": "#9085e9"}

plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": INK_MUTED, "axes.labelcolor": INK,
    "xtick.color": INK_MUTED, "ytick.color": INK_MUTED,
    "axes.spines.top": False, "axes.spines.right": False,
})

_score = {"right": 0, "asked": 0}


def _explain(why):
    """Print an explanation: one string, or a list of paragraphs, wrapped for reading."""
    if not why:
        return
    paragraphs = [why] if isinstance(why, str) else list(why)
    print()
    for para in paragraphs:
        print(textwrap.fill(para, width=90))
        print()


def _missing(answer):
    return answer is None or (isinstance(answer, str) and answer.strip() in ("", "?"))


def check(answer, truth, why=""):
    """Compare a written prediction with the computed answer (text choices).

    answer  your prediction, e.g. "up", "thermal", "before 10:00"
    truth   the computed answer (same spelling as the choices offered)
    why     the explanation: a string, or a list of paragraphs
    """
    if _missing(answer):
        print("Write your prediction in the cell above first, then run it and this cell again.")
        return None
    _score["asked"] += 1
    ok = str(answer).strip().lower() == str(truth).strip().lower()
    _score["right"] += ok
    print(("RIGHT" if ok else "NOT QUITE") + f" - you said '{answer}', the power flow says '{truth}'.")
    _explain(why)
    return ok


def check_number(answer, truth, tolerance_pct=15, unit="", why=""):
    """Compare a numeric prediction with the computed answer.

    Counts as right if within tolerance_pct of the true value.
    """
    if _missing(answer):
        print("Write your prediction in the cell above first, then run it and this cell again.")
        return None
    _score["asked"] += 1
    err = 100 * (answer - truth) / truth if truth else float("inf")
    ok = abs(err) <= tolerance_pct
    _score["right"] += ok
    print(("RIGHT" if ok else "NOT QUITE") + f" - you said {answer:,.0f}{unit}, the power flow says "
          f"{truth:,.0f}{unit} ({err:+.0f}%; within {tolerance_pct}% counts).")
    _explain(why)
    return ok


def score():
    """How many predictions were right so far in this notebook."""
    print(f"Predictions right: {_score['right']} of {_score['asked']}")


def clock_to_hours(t):
    """'11:30' -> 11.5"""
    h, m = (int(x) for x in t.split(":"))
    return h + m / 60


def time_window(t):
    """Put a clock time into one of the lab's answer windows."""
    h = clock_to_hours(t)
    if h < 10:
        return "before 10:00"
    if h < 12:
        return "10:00-12:00"
    return "after 12:00"


def daylight_axis(ax):
    """Format an x axis in hours as 06:00 ... 18:00."""
    ticks = range(6, 20, 2)
    ax.set_xlim(5.5, 18.5)
    ax.set_xticks(list(ticks))
    ax.set_xticklabels([f"{t:02d}:00" for t in ticks])
    ax.set_xlabel("Solar time, June 21 (clear sky)")
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
