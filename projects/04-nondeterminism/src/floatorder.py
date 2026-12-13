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
    raise NotImplementedError("TODO: sum_sequential")


def sum_pairwise(xs) -> np.float32:
    """A tree: split in half (the first half gets len // 2 elements), sum each
    half the same way, then add the two. This is how a parallel reduction
    across threads adds. One element sums to itself; none sum to 0."""
    raise NotImplementedError("TODO: sum_pairwise")


def sum_split(xs, k: int) -> np.float32:
    """Split-K: cut xs into k contiguous chunks of near-equal size (the first
    len % k chunks get one extra element), sum each chunk left to right, then
    sum the k partial sums left to right. A kernel does this to spread one long
    reduction over k cores."""
    raise NotImplementedError("TODO: sum_split")


def sum_atomic(xs, seed: int) -> np.float32:
    """Left to right, but in an order shuffled by random.Random(seed): the
    order in which threads' atomic adds happen to reach memory."""
    raise NotImplementedError("TODO: sum_atomic")


def distinct_sums(xs, trials: int) -> int:
    """How many different results sum_atomic gives over seeds 0 .. trials-1."""
    raise NotImplementedError("TODO: distinct_sums")


def exact_sum(xs) -> Fraction:
    """The true sum of the FP32 values, with no rounding at all."""
    raise NotImplementedError("TODO: exact_sum")


def ulps_apart(a, b) -> int:
    """How many FP32 values lie between a and b, counting b's side: 0 if they
    are the same number. Works across zero (-0.0 and 0.0 are 0 apart)."""
    raise NotImplementedError("TODO: ulps_apart")


def int8_dot(a, b, order) -> int:
    """The INT8 dot product sum(a[i] * b[i]), adding the products in `order`
    (a list of indices) into a 32-bit integer."""
    raise NotImplementedError("TODO: int8_dot")
