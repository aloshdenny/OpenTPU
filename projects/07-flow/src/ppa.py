"""Module 07: read what the flow made, and find where it breaks.

LibreLane writes every number it measured into final/metrics.json: a flat
dictionary whose keys look like "timing__setup__ws" or
"design__instance__area__stdcell". These functions turn that into the few
numbers a designer actually looks at, and find the fastest clock a design
still signs off at.

Fill in every function marked TODO. `make check P=07` tests them.
"""

import re
from collections import Counter

# The metrics that must all be zero for a run to sign off.
VIOLATIONS = [
    "design__max_slew_violation__count",
    "design__max_cap_violation__count",
    "magic__drc_error__count",
    "klayout__drc_error__count",
    "design__lvs_error__count",
    "route__drc_errors",
]

SLOW = "timing__setup__ws__corner:nom_ss_100C_1v60"

def summary(metrics: dict) -> dict:
    """The numbers that matter, from a metrics.json dictionary:

    cells        standard cells, design__instance__count__stdcell
    flops        flip-flops, design__instance__count__class:sequential_cell
    cell_area    um^2 of cells, design__instance__area__stdcell
    die_area     um^2 of the die, design__die__area
    utilisation  cell_area / die_area, as a fraction
    setup_slack  worst setup slack over all corners, ns, timing__setup__ws
    hold_slack   worst hold slack over all corners, ns, timing__hold__ws
    power_mw     total power in mW (power__total is in W)
    violations   the sum of every metric in VIOLATIONS (a missing one counts 0)
    clean        True when both slacks are >= 0 and there are no violations
    """
    raise NotImplementedError("TODO")


def fmax_mhz(period_ns: float, slack_ns: float) -> float:
    """The clock the design could run at: the slowest path takes
    period - slack ns. Returns MHz."""
    raise NotImplementedError("TODO")


def find_edge(passes, lo: float, hi: float, tol: float):
    """Bisect for the shortest clock period that still passes.

    passes(period) runs the flow at that period and returns True if it signs
    off. hi must pass (raise ValueError if it does not); if lo passes, it is
    the answer. Otherwise keep halving the gap between the longest failing
    period and the shortest passing one until it is at most tol.

    Returns (the shortest passing period found, [(period, passed), ...] in
    the order tried).
    """
    raise NotImplementedError("TODO")


def cell_histogram(netlist: str) -> Counter:
    """Count the instances of each standard cell in a gate-level netlist.

    Each instance starts a line like
        sky130_fd_sc_hd__dfxtp_2 _1222_ (
    Count it under the name after the library prefix: "dfxtp_2".
    """
    raise NotImplementedError("TODO")


def is_flop(cell: str) -> bool:
    """Is this sky130 cell a flip-flop? Their names start with "df" (dfxtp,
    dfrtp, ...), "edf" (with an enable), "sdf" (with a scan input) or "sedf".
    Latches (dlxtp, ...) and everything else are not."""
    raise NotImplementedError("TODO")


def flops(hist: Counter) -> int:
    """How many flip-flops a histogram holds."""
    raise NotImplementedError("TODO")
