# SPDX-License-Identifier: Apache-2.0
"""Tests for module 05: your three dot products and your predictions.

Run with `make check P=05` from the repository root.
"""

import os
import random
from pathlib import Path

import pytest

from machines import Cache, ProgramError, run_inorder, run_static, run_vliw

IMPL = Path(os.environ.get("OPENTPU_IMPL_DIR", Path(__file__).resolve().parents[1] / "src"))


def source(name):
    return (IMPL / name).read_text()


def dataset(seed):
    r = random.Random(seed)
    data = {i: r.randrange(-128, 128) for i in range(16)}
    return data, sum(data[i] * data[8 + i] for i in range(8))


def predictions():
    import predictions as p
    return p


def check_result(result, want, machine):
    got = result.mem.get(16)
    assert got == want, f"{machine}: mem[16] is {got}, the dot product is {want}"


# --- Each program computes the dot product ------------------------------------

@pytest.mark.parametrize("seed", range(4))
def test_inorder_computes(seed):
    data, want = dataset(seed)
    check_result(run_inorder(source("dot_inorder.s"), data), want, "rung 2")


@pytest.mark.parametrize("seed", range(4))
def test_vliw_computes(seed):
    data, want = dataset(seed)
    check_result(run_vliw(source("dot_vliw.s"), data), want, "rung 3")


@pytest.mark.parametrize("seed", range(4))
def test_static_computes(seed):
    data, want = dataset(seed)
    try:
        result = run_static(source("dot_static.s"), data)
    except ProgramError as e:
        pytest.fail(f"rung 6: the timetable is not legal: {e}")
    check_result(result, want, "rung 6")


def test_data_cannot_change_the_timetable():
    counts = set()
    for seed in range(4):
        data, want = dataset(seed)
        result = run_static(source("dot_static.s"), data)
        check_result(result, want, "rung 6")
        counts.add(result.cycles)
    assert len(counts) == 1


# --- Speed -------------------------------------------------------------------

def test_vliw_beats_inorder_when_nothing_misses():
    data, _ = dataset(0)
    warm = []
    for run, name in ((run_inorder, "dot_inorder.s"), (run_vliw, "dot_vliw.s")):
        cache = Cache()
        run(source(name), data, cache)
        warm.append(run(source(name), data, cache).cycles)
    assert warm[1] < warm[0], (
        f"with a warm cache, rung 3 took {warm[1]} cycles and rung 2 took {warm[0]}: "
        "pack more work into each bundle")


def test_static_is_fast():
    data, want = dataset(0)
    result = run_static(source("dot_static.s"), data)
    check_result(result, want, "rung 6")
    cycles = result.cycles
    assert cycles <= 24, f"rung 6 takes {cycles} cycles: get it to 24 or fewer (22 is possible)"


# --- History -------------------------------------------------------------------

def test_history_changes_rungs_2_and_3_only():
    data, _ = dataset(0)
    for run, name in ((run_inorder, "dot_inorder.s"), (run_vliw, "dot_vliw.s")):
        cache = Cache()
        cold = run(source(name), data, cache).cycles
        warm = run(source(name), data, cache).cycles
        assert warm < cold, f"{name}: a warm cache should make it faster"
    once = run_static(source("dot_static.s"), data).cycles
    again = run_static(source("dot_static.s"), data).cycles
    assert once == again


# --- Your predictions ----------------------------------------------------------

def test_static_prediction_is_exact():
    p = predictions()
    actual = run_static(source("dot_static.s"), dataset(0)[0]).cycles
    assert p.STATIC is not None, "fill in STATIC in predictions.py"
    assert p.STATIC == actual, (
        f"you predicted {p.STATIC} cycles for rung 6; it takes {actual}. On this machine "
        "the timetable is the whole story: recount it.")


@pytest.mark.parametrize("name,run,prog", [("INORDER", run_inorder, "dot_inorder.s"),
                                           ("VLIW", run_vliw, "dot_vliw.s")])
def test_cold_prediction_is_close(name, run, prog):
    """Rungs 2 and 3 must be within 10%: exact takes more care. The message
    tells you how far off you were."""
    guess = getattr(predictions(), name)
    actual = run(source(prog), dataset(0)[0]).cycles
    assert guess is not None, f"fill in {name} in predictions.py"
    print(f"{name}: predicted {guess}, actual {actual}")
    assert abs(guess - actual) <= 0.1 * actual, (
        f"you predicted {guess} cycles for {name} from a cold cache; it takes {actual}. "
        "Run it with --trace to see where the cycles go.")
