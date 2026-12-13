"""Measure the spread: the same work, timed and summed many ways.

    python3 spread.py

Part 1 runs module 04's machine model (tests/machine.py, which the RTL tests
prove cycle-exact): the dot product after 1,000 different programs ran
first, with no cache and with caches of 8 and 16 lines.
Part 2 sums the same 4,096 FP32 numbers in 1,000 orders using your
floatorder.py.
"""

import importlib.util
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "projects" / "04-nondeterminism" / "tests"))
import machine  # noqa: E402
from floatorder import (exact_sum, sum_atomic, sum_pairwise, sum_sequential,  # noqa: E402
                        sum_split, ulps_apart)

_spec = importlib.util.spec_from_file_location("asm", ROOT / "hw" / "02-cpu" / "asm.py")
asm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(asm)

DOT = asm.assemble("""
        ldi r1, 0
        ldi r2, 8
        ldi r3, 0
        ldi r7, 1
loop:   ld  r4, 0(r1)
        ld  r5, 8(r1)
        mul r6, r4, r5
        add r3, r3, r6
        add r1, r1, r7
        sub r2, r2, r7
        bnz r2, loop
        ldi r6, 0
        st  r3, 16(r6)
        halt
""")


def other_program(seed):
    r = random.Random(seed)
    loads = r.randrange(1, 40)
    return asm.assemble("ldi r0, 0\n" + "".join(
        f"ld r1, {r.randrange(64)}(r0)\n" for _ in range(loads)) + "halt\n")


def histogram(counts, width=40):
    top = max(counts.values())
    for value in sorted(counts):
        bar = "#" * max(1, round(width * counts[value] / top))
        print(f"    {value:>5} cycles  {counts[value]:>5}  {bar}")


def timing():
    print("Part 1: the dot product's cycle count after 1,000 different programs\n")
    for lines in (None, 8, 16):
        counts = Counter()
        for seed in range(1000):
            cache = machine.Cache(lines) if lines else None
            machine.run(other_program(seed), cache=cache)
            _, cycles = machine.run(DOT, {i: i for i in range(16)}, cache=cache)
            counts[cycles] += 1
        name = f"{lines}-line cache" if lines else "no cache"
        print(f"  {name}: {len(counts)} different cycle counts, "
              f"from {min(counts)} to {max(counts)}")
        histogram(counts)
        print()


def floats():
    xs = np.random.default_rng(4).standard_normal(4096).astype(np.float32)
    exact = exact_sum(xs)
    nearest = np.float32(float(exact))
    print("Part 2: 4,096 FP32 numbers, summed in different orders\n")
    print(f"  exact sum, rounded once to FP32  {float(nearest): .9g}")
    rows = [("left to right", sum_sequential(xs)), ("pairwise tree", sum_pairwise(xs))]
    rows += [(f"split-K, k = {k}", sum_split(xs, k)) for k in (2, 8, 32, 128)]
    for name, value in rows:
        print(f"  {name:<31} {float(value): .9g}   {ulps_apart(value, nearest):>4} ulps from it")
    atomics = Counter(float(sum_atomic(xs, s)) for s in range(1000))
    spread = [ulps_apart(np.float32(v), nearest) for v in atomics]
    print(f"\n  1,000 atomic-add orders gave {len(atomics)} different sums, "
          f"from {min(spread)} to {max(spread)} ulps away from the exact one")


if __name__ == "__main__":
    timing()
    floats()
