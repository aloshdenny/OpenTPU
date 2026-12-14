# SPDX-License-Identifier: Apache-2.0
"""The golden models and the scheduler, checked on their own."""
import numpy as np
import pytest

from golden import (GELU, NONE, RELU, SILU, Mxu, act, layout, load_w, matmul, pop,
                    requant, schedule, tiled_program, wrap)


def test_requant_rounds_half_up_and_saturates():
    assert requant(3, 1, 1) == 2      # 1.5 -> 2
    assert requant(-3, 1, 1) == -1    # -1.5 -> -1 (half up)
    assert requant(5, 3, 2) == 4      # 15/4 = 3.75 -> 4
    assert requant(10**6, 1, 0) == 127
    assert requant(-(10**6), 1, 0) == -128


def test_activations():
    assert [act(RELU, q) for q in (-5, 0, 5)] == [0, 0, 5]
    assert act(NONE, -7) == -7
    assert act(GELU, 0) == 0 and act(SILU, 0) == 0
    # Far from zero both are close to ReLU.
    assert act(GELU, 120) == 120 and act(SILU, 120) == 120
    assert act(GELU, -120) == 0 and act(SILU, -120) == 0
    # The negative dip: GELU(-0.75) = -0.17, SiLU(-1.25) = -0.28.
    assert act(GELU, -12) == -3 and act(SILU, -20) == -4


def run_tiled(n, size, rng):
    X = rng.integers(-128, 128, (size, size))
    W = rng.integers(-128, 128, (size, size))
    A, Wb = layout(X, W, n)
    mx = Mxu(n, 256, 256, 256)
    mx.A[:len(A)] = A
    mx.W[:len(Wb)] = Wb
    mx.run(tiled_program(n, size, size, size))
    Y = np.concatenate([mx.C[nb * size:(nb + 1) * size] for nb in range(size // n)], axis=1)
    return X, W, Y


@pytest.mark.parametrize("n,size", [(4, 16), (8, 32)])
def test_tiled_program_is_a_matmul(n, size):
    X, W, Y = run_tiled(n, size, np.random.default_rng(n))
    assert (Y == X @ W).all()


def test_schedule_of_the_32x32_matmul():
    n = 8
    prog = tiled_program(n, 32, 32, 32) + [pop(nb * 32, nb * 32, 32, 1, 12, RELU) for nb in range(4)]
    edges, end = schedule(prog, n)
    mm = [e for e, ins in zip(edges, prog) if ins[0] in (2, 3)]
    # After the first load the array never waits: a MATMUL every 32 edges.
    assert mm == [8 + 32 * i for i in range(16)]
    assert end == 651


def test_schedule_rules():
    n = 4
    # A short MATMUL: the next LOAD_W waits for the switch (2N-2 edges).
    edges, _ = schedule([load_w(0), matmul(0, 0, 2), load_w(4)], n)
    assert edges == [0, 4, 4 + 2 * n - 2]
    # POP waits for the rows it reads: written on p + 2N + 1 + i.
    edges, _ = schedule([load_w(0), matmul(0, 0, 3), pop(0, 8, 3)], n)
    assert edges[2] == edges[1] + 2 * n + 1


def test_wrap():
    assert wrap(2**31, 32) == -(2**31)
