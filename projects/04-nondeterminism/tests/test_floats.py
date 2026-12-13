# SPDX-License-Identifier: Apache-2.0
"""Tests for floatorder.py. Run with `make check P=04` from the repository root."""

import random
from fractions import Fraction

import numpy as np

from floatorder import (distinct_sums, exact_sum, int8_dot, sum_atomic, sum_pairwise,
                        sum_sequential, sum_split, ulps_apart)

f32 = np.float32
BIG = 16777216.0                       # 2**24: above it, FP32 cannot hold odd integers
FOUR = [1e8, 1.0, -1e8, 1.0]           # exactly 2, but not in FP32
rng = np.random.default_rng(4)
NORMALS = rng.standard_normal(1000).astype(np.float32)


def same(a, b):
    """Equal as FP32 bit patterns (so 0.0 and -0.0 differ)."""
    return np.array(a, dtype=np.float32).view(np.uint32) == np.array(b, dtype=np.float32).view(np.uint32)


def test_returns_float32():
    for value in (sum_sequential([1, 2]), sum_pairwise([1, 2]), sum_split([1, 2], 2),
                  sum_atomic([1, 2], 0)):
        assert isinstance(value, np.float32)


def test_sequential():
    assert sum_sequential([]) == 0
    assert sum_sequential([1.5, 2.25, -0.75]) == 3.0
    assert sum_sequential(FOUR) == 1.0            # 1e8 + 1 rounds back to 1e8
    assert sum_sequential([BIG, 1, 1]) == BIG


def test_pairwise():
    assert sum_pairwise([]) == 0
    assert sum_pairwise([7.0]) == 7.0
    assert sum_pairwise([BIG, 1, 1]) == BIG + 2   # BIG + (1 + 1): the first half is [BIG]
    assert sum_pairwise(FOUR) == 0.0              # (1e8 + 1) + (-1e8 + 1)


def test_split():
    assert sum_split(FOUR, 1) == sum_sequential(FOUR)
    assert sum_split(FOUR, 4) == sum_sequential(FOUR)
    assert sum_split(FOUR, 2) == 0.0
    # Chunks of 3 and 2, not 2 and 3.
    assert sum_split([1.0, -BIG, 3.0, BIG, -BIG], 2) == -16777212.0


def test_atomic():
    xs = list(NORMALS[:50])
    shuffled = list(xs)
    random.Random(9).shuffle(shuffled)
    assert same(sum_atomic(xs, 9), sum_sequential(shuffled))
    assert same(sum_atomic(xs, 9), sum_atomic(xs, 9))   # a fixed seed is a fixed order


def test_exact_sum():
    assert exact_sum(FOUR) == 2
    assert exact_sum([0.1]) == Fraction(float(f32(0.1)))
    assert exact_sum([0.1]) != Fraction(1, 10)          # 0.1 is not an FP32 number


def test_ulps_apart():
    one = f32(1.0)
    assert ulps_apart(one, one) == 0
    assert ulps_apart(one, np.nextafter(one, f32(2))) == 1
    assert ulps_apart(np.nextafter(one, f32(2)), one) == 1
    assert ulps_apart(f32(0.0), f32(-0.0)) == 0
    assert ulps_apart(f32(-1e-45), f32(1e-45)) == 2     # the two smallest subnormals
    assert ulps_apart(f32(1.0), f32(2.0)) == 1 << 23


def test_one_list_many_answers():
    answers = {float(sum_sequential(NORMALS)), float(sum_pairwise(NORMALS))}
    answers |= {float(sum_split(NORMALS, k)) for k in (2, 4, 8, 16)}
    assert len(answers) > 1
    assert distinct_sums(NORMALS, 50) > 10


def test_small_integers_are_safe():
    # Integers below 2**24 add exactly in FP32, so the order cannot matter.
    assert distinct_sums(list(range(1000)), 20) == 1


def test_int8_dot_ignores_order():
    a = rng.integers(-128, 128, 4096)
    b = rng.integers(-128, 128, 4096)
    want = int(np.dot(a.astype(np.int64), b.astype(np.int64)))
    order = list(range(4096))
    for seed in range(10):
        random.Random(seed).shuffle(order)
        assert int8_dot(a, b, order) == want
