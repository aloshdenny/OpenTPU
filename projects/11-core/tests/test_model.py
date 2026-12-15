# SPDX-License-Identifier: Apache-2.0
"""The golden model of the core, the MLP and its compiler, checked on their own."""
import numpy as np
import pytest

import golden as g

FIB = """
        ldi  r1, 0
        ldi  r2, 1
        ldi  r3, 20          ; 20 terms
        ldi  r4, 0           ; where they go
        ldi  r6, 1
loop:   st   r1, 0(r4)
        add  r5, r1, r2
        add  r1, r2, r0
        add  r2, r5, r0
        add  r4, r4, r6
        sub  r3, r3, r6
        bnz  r3, loop
        halt
"""


@pytest.mark.parametrize("li", [1, 2, 3])
def test_the_cpu_is_module_02s(li):
    """Without the MXU and the DMA, the core is the module 02 CPU with a
    one-cycle data memory: the same answers, and Li + 5 cycles an instruction."""
    words = g.assemble(FIB)
    _, mem, executed, cycles = g.isa.run(words, li=li, ld=1)
    r = g.run(words, li=li)
    assert r.spad[:20] == [mem.get(a, 0) for a in range(20)]
    assert r.instructions == executed and r.cycles == cycles == executed * (li + 5)


def test_a_store_issues_on_its_edge():
    r = g.run(g.assemble("ldi r1, 3\n st r1, -9(r0)\n st r0, -1(r0)\n st r0, -2(r0)\n halt"))
    # The third and fourth instructions' stores: edges 6*2 + 4 and 6*3 + 4.
    assert [(e, name) for e, name, _ in r.events] == [(16, "LOAD_W"), (22, "MATMUL")]


def test_the_rules_are_checked():
    # MATMUL 6 cycles after its LOAD_W: the weights are not all in (N = 8).
    r = g.run(g.assemble("ldi r1, 1\n st r1, -14(r0)\n st r0, -5(r0)\n st r0, -6(r0)\n"
                         "add r0, r0, r0\n add r0, r0, r0\n st r0, -1(r0)\n st r0, -2(r0)\n halt"))
    assert any("LOAD_W on edge" in h and "not complete" in h for h in r.hazards)
    # A MATMUL of rows nothing has written.
    r = g.run(g.assemble("ldi r1, 2\n st r1, -9(r0)\n st r0, -2(r0)\n halt"))
    assert any("which nothing has written" in h for h in r.hazards)
    # A second MATMUL while the first streams: err, and it is dropped.
    r = g.run(g.assemble("ldi r1, 40\n st r1, -9(r0)\n st r0, -2(r0)\n st r0, -2(r0)\n halt"))
    assert r.err and [n for _, n, _ in r.events] == ["MATMUL"]


def test_the_core_halts_when_everything_is_done():
    # A DMA of 40 rows from A, issued on edge 16: the last row is written on edge 16 + 41.
    r = g.run(g.assemble("ldi r1, 40\n st r1, -14(r0)\n st r0, -7(r0)\n halt"))
    assert r.halt_edge == 24 and r.cycles == 16 + 41


@pytest.fixture(scope="module")
def mlp():
    d = g.load_mlp()
    return d, g.MlpLayout()


def test_the_data(mlp):
    d, _ = mlp
    assert d["w1"].shape == (784, 32) and d["w2"].shape == (32, 10)
    assert d["x"].shape == (64, 784) and d["x"].min() >= 0 and d["x"].max() <= 127
    right = (g.mlp_numpy(d["x"], d).argmax(1) == d["y"]).sum()
    assert right >= 60, f"only {right}/64 right: the model in mnist_mlp.npz is broken"


@pytest.mark.parametrize("batch", [0, 1])
def test_the_mlp_on_the_core_is_numpys(mlp, batch):
    d, lay = mlp
    x = d["x"][batch * lay.b:(batch + 1) * lay.b]
    r = g.run(g.assemble(g.mlp_program(lay, d)), lay.main_image(x, d))
    assert not r.hazards and not r.err
    assert (lay.logits(r.main) == g.mlp_numpy(x, d)).all()
    # The timing does not depend on the data: any 32 digits take 33,525 cycles.
    assert r.cycles == 33525


def test_a_slow_memory_needs_the_compiler_to_wait(mlp):
    d, lay = mlp
    x = d["x"][:lay.b]
    main = lay.main_image(x, d)
    words = g.assemble(g.mlp_program(lay, d))
    assert not g.run(words, main, lat=40).hazards
    # At 60 the first tile's weights arrive too late, and only those: the
    # loop prefetches far enough ahead.
    slow = g.run(words, main, lat=60).hazards
    assert slow and all("on edge 184" in h for h in slow)
    padded = g.run(g.assemble(g.mlp_program(lay, d, pad=2)), main, lat=60)
    assert not padded.hazards and (lay.logits(padded.main) == g.mlp_numpy(x, d)).all()
