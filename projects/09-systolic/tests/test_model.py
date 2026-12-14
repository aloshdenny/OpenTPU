# SPDX-License-Identifier: Apache-2.0
"""The two golden models agree with each other and with NumPy."""
import random

import numpy as np
import pytest

from golden import Stream, Systolic, load_rows, matmul, wrap


def test_wrap():
    assert wrap(2**31, 32) == -(2**31)
    assert wrap(-1, 32) == -1
    assert wrap(70000, 16) == 70000 - 65536


def test_matmul_is_numpy():
    rng = np.random.default_rng(1)
    x = rng.integers(-128, 128, (20, 8))
    w = rng.integers(-128, 128, (8, 8))
    assert (matmul(x, w) == x @ w).all()


@pytest.mark.parametrize("n", [1, 2, 3, 4, 8])
def test_register_model_matches_stream(n):
    rnd = random.Random(n)
    reg, ref = Systolic(n), Stream(n, 2 * n - 1)
    for batch in range(3):
        w = [[rnd.randint(-128, 127) for _ in range(n)] for _ in range(n)]
        for row in load_rows(w):
            junk = [rnd.randint(-128, 127) for _ in range(n)]
            assert reg.step(1, row, 0, junk)[0] is False
            ref.step(1, row, 0, junk)
        for t in range(6 * n):
            valid = rnd.random() < 0.7 and t < 4 * n
            x = [rnd.randint(-128, 127) for _ in range(n)]
            got, want = reg.step(0, x, valid, x), ref.step(0, x, valid, x)
            assert got[0] == want[0]
            if got[0]:
                assert got[1] == want[1]
        assert (ref.w == np.array(w)).all()
