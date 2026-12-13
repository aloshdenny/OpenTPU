"""Module 04: the same numbers, added in different orders.

Every sum here is computed in FP32 (numpy.float32), the way a GPU kernel
accumulates, and every function returns a numpy.float32.
"""

import random
from fractions import Fraction

import numpy as np

f32 = np.float32


def sum_sequential(xs) -> np.float32:
    """Left to right: ((x0 + x1) + x2) + ... One thread doing the whole sum."""
    acc = f32(0)
    for x in xs:
        acc = f32(acc + f32(x))
    return acc


def sum_pairwise(xs) -> np.float32:
    """A tree: split in half (the first half gets len // 2 elements), sum each
    half the same way, then add the two. This is how a parallel reduction
    across threads adds. One element sums to itself; none sum to 0."""
    xs = list(xs)
    if not xs:
        return f32(0)
    if len(xs) == 1:
        return f32(xs[0])
    mid = len(xs) // 2
    return f32(sum_pairwise(xs[:mid]) + sum_pairwise(xs[mid:]))


def sum_split(xs, k: int) -> np.float32:
    """Split-K: cut xs into k contiguous chunks of near-equal size (the first
    len % k chunks get one extra element), sum each chunk left to right, then
    sum the k partial sums left to right. A kernel does this to spread one long
    reduction over k cores."""
    xs = list(xs)
    n, partials, start = len(xs), [], 0
    for i in range(k):
        size = n // k + (1 if i < n % k else 0)
        partials.append(sum_sequential(xs[start:start + size]))
        start += size
    return sum_sequential(partials)


def sum_atomic(xs, seed: int) -> np.float32:
    """Left to right, but in an order shuffled by random.Random(seed): the
    order in which threads' atomic adds happen to reach memory."""
    xs = list(xs)
    random.Random(seed).shuffle(xs)
    return sum_sequential(xs)


def distinct_sums(xs, trials: int) -> int:
    """How many different results sum_atomic gives over seeds 0 .. trials-1."""
    return len({float(sum_atomic(xs, s)) for s in range(trials)})


def exact_sum(xs) -> Fraction:
    """The true sum of the FP32 values, with no rounding at all."""
    return sum((Fraction(float(f32(x))) for x in xs), Fraction(0))


def ulps_apart(a, b) -> int:
    """How many FP32 values lie between a and b, counting b's side: 0 if they
    are the same number. Works across zero (-0.0 and 0.0 are 0 apart)."""
    def ordered(x):
        bits = int(np.array(x, dtype=np.float32).view(np.uint32))
        return bits if bits < 0x80000000 else 0x80000000 - bits
    return abs(ordered(a) - ordered(b))


def int8_dot(a, b, order) -> int:
    """The INT8 dot product sum(a[i] * b[i]), adding the products in `order`
    (a list of indices) into a 32-bit integer."""
    acc = 0
    for i in order:
        acc += int(a[i]) * int(b[i])
    return acc
