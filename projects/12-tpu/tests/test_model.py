# SPDX-License-Identifier: Apache-2.0
"""The golden model of the TPU core, the GPT-2 block and its schedule,
checked on their own."""
import math
import random

import numpy as np
import pytest

import golden as g
import gpt2


def test_the_encoding_round_trips():
    rnd = random.Random(0)
    for _ in range(200):
        ins = rnd.choice([
            g.dma_load(rnd.randrange(1 << 24), rnd.choice([g.VMEM, g.W, g.A]), rnd.randrange(1 << 16),
                       rnd.randrange(1 << 16), k=rnd.randrange(16), wait=rnd.randrange(1 << 16)),
            g.move(g.A, rnd.randrange(1 << 16), g.W, rnd.randrange(1 << 16), rnd.randrange(1 << 16),
                   sk=rnd.randrange(16), dk=rnd.randrange(16), transpose=rnd.random() < 0.5),
            g.vpu(g.ADD, rnd.randrange(1 << 16), rnd.randrange(1 << 16), rnd.randrange(1 << 16),
                  rnd.randrange(1 << 16), alpha=rnd.randrange(1 << 16), beta=rnd.randrange(1 << 16),
                  shift=rnd.randrange(32)),
            g.vpu(g.NORM, rnd.randrange(1 << 16), rnd.randrange(1 << 16), 0, rnd.randrange(1 << 16),
                  nt=rnd.randrange(256), stride=rnd.randrange(1 << 16), k=rnd.randrange(32)),
        ])
        back = g.decode(g.encode(ins))
        assert all(back[k] == v for k, v in ins.items()), (ins, back)


def test_the_mxu_timing_is_module_10s():
    cfg = g.Config(n=8, m=1)
    mach = g.Machine(cfg)
    rnd = random.Random(1)
    for _ in range(100):
        op = rnd.choice([g.mx.OP_LOAD_W, g.mx.OP_MATMUL, g.mx.OP_ACC, g.mx.OP_POP])
        ins = g.mxu_ins(0, op, rnd.randrange(24), rnd.randrange(64), rnd.randrange(1, 40))
        reads, writes = g.mx.accesses((op, ins["a1"], ins["a2"], ins["m"]), 100, 8)
        mine = {(mem[0], int(r), 100 + int(o), wr) for mem, rows, offs, wr, _ in mach.accesses(ins)
                for r, o in zip(rows, offs)}
        theirs = {(m, r, e, False) for m, r, e in reads} | {(m, r, e, True) for m, r, e in writes}
        assert mine == theirs


def test_the_sequencer_counts_waits():
    words = [g.encode(g.nop(wait=w)) for w in (1, 0, 5, 1000)] + [g.encode(g.end(wait=2))]
    assert g.issue_edges(words) == [1, 2, 7, 1007, 1009]
    assert g.run(words, [], g.Config(n=4, m=1, vd=16, main_rows=16)).cycles == 1009


def test_the_rules_are_checked():
    cfg = g.Config(n=4, m=2, wd=8, ad=16, cd=16, vd=64, main_rows=64)
    img = [(0, np.ones((16, 4), np.int64))]

    def run(*ins):
        return g.run([g.encode(i) for i in ins] + [g.encode(g.end())], img, cfg)

    # A LOAD_W of rows nothing has written.
    assert any("nothing has written" in h for h in run(g.load_w(0, 0)).hazards)
    # A LOAD_W one edge after the DMA that brings its rows: they are not there yet.
    r = run(g.dma_load(0, g.W, 0, 4, k=0), g.load_w(0, 0))
    assert any("before it is written" in h for h in r.hazards)
    # Two channels writing into MXU 1's buffers on the same edges.
    r = run(g.dma_load(0, g.VMEM, 0, 8), g.dma_load(0, g.A, 0, 4, k=1, wait=20),
            g.move(g.VMEM, 0, g.A, 4, 4, dk=1, wait=0))
    assert any("host write port" in h for h in r.hazards)
    # A second DMA while the first runs: dropped, and err.
    r = run(g.dma_load(0, g.VMEM, 0, 8), g.dma_load(0, g.VMEM, 8, 8, wait=3))
    assert r.err and len(r.events) == 1 and not r.hazards


def isqrt_steps(v):
    """isqrt40, step by step, as the RTL does it."""
    rad, rem, root = v, 0, 0
    for _ in range(g.ISQRT_STEPS):
        rem2 = (rem << 2) | (rad >> 38 & 3)
        trial = (root << 2) | 1
        if rem2 >= trial:
            rem, root = rem2 - trial, (root << 1) | 1
        else:
            rem, root = rem2, root << 1
        rad = (rad << 2) & ((1 << 40) - 1)
    return root


def div_steps(dd, dv):
    """div31, step by step."""
    rem = q = 0
    for i in range(g.DIV_STEPS - 1, -1, -1):
        rem = (rem << 1) | (dd >> i & 1)
        if rem >= dv:
            rem, q = rem - dv, (q << 1) | 1
        else:
            q <<= 1
    return q if dv else 0


def test_the_vector_units_helpers_are_isqrt_and_division():
    rnd = random.Random(2)
    for v in [0, 1, 2, 3, (1 << 40) - 1] + [rnd.randrange(1 << 40) for _ in range(500)]:
        assert isqrt_steps(v) == math.isqrt(v)
    for dd, dv in [(1 << 30, 1), (1 << 30, 0), (127 << 24, 1 << 15)] + \
            [(rnd.randrange(1 << 31), rnd.randrange(1, 1 << 28)) for _ in range(500)]:
        assert div_steps(dd, dv) == (dd // dv if dv else 0)


def test_norm_and_softmax_do_what_they_say():
    rng = np.random.default_rng(3)
    x = rng.integers(-128, 128, size=(20, 96))
    y = g.vpu_norm(x, 4)
    f = (x - x.mean(1, keepdims=True)) / x.std(1, keepdims=True) * 16
    assert np.abs(y - np.clip(np.round(f), -128, 127)).max() <= 1
    lg = rng.integers(-100, 100, size=(32, 32))
    p = g.vpu_softmax(lg, 0)
    assert (np.triu(p, 1) == 0).all()                     # nothing from the future
    assert np.abs(p.sum(1) - 127).max() <= 16             # each row sums to about 127
    want = np.exp(np.where(np.triu(np.ones((32, 32)), 1) > 0, -np.inf, lg / 16))
    assert np.abs(p - 127 * want / want.sum(1, keepdims=True)).max() <= 1


@pytest.fixture(scope="module")
def blocks():
    return {n: gpt2.load(n) for n in ("mini_block", "gpt2_block0")}


def cos(a, b):
    return float((a * b).sum() / np.linalg.norm(a) / np.linalg.norm(b))


def test_the_data(blocks):
    d = blocks["gpt2_block0"]
    assert (d["T"], d["d"], d["H"], d["F"], d["N"]) == (32, 768, 12, 3072, 8)
    assert d["wqkv"].shape == (97 * 8, 3 * 768) and d["wfc2"].shape == (385 * 8, 768)
    for name, least in (("gpt2_block0", 0.97), ("mini_block", 0.99)):
        d = blocks[name]
        y = gpt2.reference(d)["y"] * d["y_scale"]
        assert cos(y, d["y_float"]) >= least, f"{name}: the INT8 block is far from the float one"


def test_the_mini_block_on_the_model(blocks):
    d = blocks["mini_block"]
    cfg = gpt2.config(d, lat=3)
    words, img, lay, _ = gpt2.program(d, cfg)
    r = g.run(words, img, cfg)
    assert not r.hazards and not r.err
    assert (lay.output(r.main) == gpt2.reference(d)["y"]).all()
    assert r.cycles == 9278
    # Nothing in the core looks at the data: any input takes as long.
    d2 = dict(d, x=np.random.default_rng(4).integers(-128, 128, size=d["x"].shape))
    r2 = g.run(words, lay.main_image(d2), cfg)
    assert r2.cycles == r.cycles and (lay.output(r2.main) == gpt2.reference(d2)["y"]).all()


def test_a_slower_memory_needs_a_new_schedule(blocks):
    d = blocks["mini_block"]
    fast = gpt2.config(d, lat=1)
    words, img, lay, _ = gpt2.program(d, fast)
    slow = gpt2.config(d, lat=20)
    assert g.run(words, img, slow).hazards, "weights arriving 19 edges later than planned"
    words, img, lay, _ = gpt2.program(d, slow)
    r = g.run(words, img, slow)
    assert not r.hazards and (lay.output(r.main) == gpt2.reference(d)["y"]).all()


def test_gpt2_block0_on_the_model(blocks):
    """GPT-2 small's block 0: about half a minute."""
    d = blocks["gpt2_block0"]
    cfg = gpt2.config(d)
    words, img, lay, _ = gpt2.program(d, cfg)
    r = g.run(words, img, cfg, busy_trace=True)
    assert not r.hazards and not r.err
    assert (lay.output(r.main) == gpt2.reference(d)["y"]).all()
    assert r.cycles == 990400
    busy = sum(b for _, b in r.busy["MXU"]) / cfg.m / r.cycles
    assert busy > 0.9, f"the MXUs are busy {busy:.0%} of the time"
