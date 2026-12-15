# SPDX-License-Identifier: Apache-2.0
"""Module 12 RTL tests. Every test runs a program on the RTL (tpu_bench.sv:
the core with its program and main memory) and on golden.run, and checks
that the two agree: on every main-memory access and the edge it happened on,
on main memory afterwards, on err, and on the edge the core reports halted.

check.py names the bench in OPENTPU_BENCH: units (the units one at a time,
N = 4), mini (a small random GPT-2 block) or gpt2 (GPT-2 small's block 0;
Verilator, or Icarus if you have half an hour).
"""
import os
import random
from pathlib import Path

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, ReadOnly, Timer, First

import golden as g
import gpt2

BENCH = os.environ.get("OPENTPU_BENCH", "")
ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / "build" / "12-tpu" / "run" / BENCH


def param(dut, name):
    return int(getattr(dut, name).value)


def cfg_of(dut):
    return g.Config(n=param(dut, "N"), m=param(dut, "M"), wd=param(dut, "WD"), ad=param(dut, "AD"),
                    cd=param(dut, "CD"), vd=param(dut, "VD"), lat=param(dut, "LAT"),
                    main_rows=param(dut, "MAIN_ROWS"))


def row_hex(vals, n):
    v = 0
    for i, x in enumerate(vals):
        v |= (int(x) & 0xFF) << (8 * i)
    return f"{v:0{2 * n}x}"


def write_inputs(words, image, n):
    RUN.mkdir(parents=True, exist_ok=True)
    with open(RUN / "imem.hex", "w") as f:
        f.writelines(f"{w:032x}\n" for w in words)
    with open(RUN / "main.hex", "w") as f:
        for row, vals in image:
            f.write(f"@{row:x}\n")
            f.writelines(row_hex(v, n) + "\n" for v in vals)


def read_rows(path, n):
    out = []
    for line in Path(path).read_text().splitlines():
        line = line.split("//")[0].strip()
        if not line or line.startswith("@"):
            continue
        assert "x" not in line.lower(), f"main memory holds X: {line}"
        v = int(line, 16)
        out.append([((v >> (8 * i)) & 0xFF) - (256 if (v >> (8 * i)) & 0x80 else 0) for i in range(n)])
    return np.array(out, dtype=np.int64).reshape(-1, n)


async def run_tpu(dut, words, image, out_lo, out_hi, limit):
    """Run a program on the RTL. Returns (edge halted, main rows out_lo ..
    out_hi, err, the main-memory log as (edges, rows, writes))."""
    n = param(dut, "N")
    write_inputs(words, image, n)
    here = os.getcwd()
    os.chdir(RUN)   # $readmemh and friends use the simulator's directory
    try:
        clk = cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
        dut.rst.value, dut.load.value, dut.dump.value = 1, 0, 0
        dut.dump_lo.value, dut.dump_hi.value = out_lo, out_hi
        await ClockCycles(dut.clk, 2)
        dut.load.value = 1
        await ClockCycles(dut.clk, 2)
        dut.load.value = 0
        # Release reset just after a rising edge: edges count from there.
        await RisingEdge(dut.clk)
        dut.rst.value = 0
        timeout = Timer(10 * limit, unit="ns")
        got = await First(RisingEdge(dut.halted), timeout)
        assert got is not timeout, f"no halted after {limit} edges"
        await ReadOnly()
        edge, err = param(dut, "edges"), int(dut.err.value)
        await Timer(1, unit="ns")
        dut.dump.value = 1
        await Timer(1, unit="ns")
        dut.dump.value = 0
        await Timer(1, unit="ns")
        clk.cancel()
        out = read_rows(RUN / "main_out.hex", n)
        log = np.loadtxt(RUN / "main_log.txt", dtype=np.int64, ndmin=2).reshape(-1, 3)
    finally:
        os.chdir(here)
    return edge, out, err, (log[:, 0], log[:, 1], log[:, 2].astype(bool))


async def check(dut, words, image, cfg, out_lo, out_hi, what):
    """Run on golden.run and on the RTL; they must agree to the edge. Main
    rows out_lo .. out_hi start at 0 unless the image says otherwise."""
    image = [(out_lo, np.zeros((out_hi + 1 - out_lo, cfg.n), np.int64))] + list(image)
    want = g.run(words, image, cfg)
    assert not want.hazards, f"{what}: the program breaks a rule: {want.hazards[:3]}"
    edge, out, err, log = await run_tpu(dut, words, image, out_lo, out_hi, want.cycles + 2000)
    we, wr, ww = want.main_log
    ge, gr, gw = log
    for i in range(min(len(we), len(ge))):
        if (we[i], wr[i], ww[i]) != (ge[i], gr[i], gw[i]):
            kind = lambda w: "write" if w else "read"
            raise AssertionError(
                f"{what}: main-memory access {i}: the RTL made a {kind(gw[i])} of row {gr[i]} on edge "
                f"{ge[i]}; golden.run makes a {kind(ww[i])} of row {wr[i]} on edge {we[i]}")
    assert len(we) == len(ge), f"{what}: {len(ge)} main-memory accesses; golden.run makes {len(we)}"
    exp = want.main[out_lo:out_hi + 1]
    bad = np.argwhere(out != exp)
    assert not len(bad), (f"{what}: main row {out_lo + bad[0][0]} is {out[bad[0][0]].tolist()}, "
                          f"golden.run has {exp[bad[0][0]].tolist()}")
    assert bool(err) == want.err, f"{what}: err is {err}; golden.run says {int(want.err)}"
    assert edge == want.cycles, (
        f"{what}: the core reported halted after edge {edge}; golden.run says {want.cycles}. halted "
        "is 1 once the sequencer has reached END and every unit has nothing left to do.")
    return want


def rand_rows(rng, rows, n, lo=-128, hi=127):
    return rng.integers(lo, hi + 1, size=(rows, n), dtype=np.int64)


# --- the units, one at a time ---------------------------------------------------

@cocotb.test(skip=BENCH != "units")
async def sequencer_waits_and_end(dut):
    """NOPs with waits, then END: the core halts on the edge END issues."""
    cfg = cfg_of(dut)
    waits = [1, 0, 3, 17, 2, 300]
    words = [g.encode(g.nop(wait=w)) for w in waits] + [g.encode(g.end(wait=5))]
    image = [(0, np.zeros((1, cfg.n), np.int64))]
    want = await check(dut, words, image, cfg, 0, 0, "NOPs")
    assert want.cycles == sum(max(w, 1) for w in waits) + 5


@cocotb.test(skip=BENCH != "units")
async def dma_and_mover(dut):
    """Rows into VMEM, W and A (one MXU or all), moves, transposes, and back
    out: W through the MXU (an identity matmul), A and VMEM directly."""
    cfg = cfg_of(dut)
    n, m = cfg.n, cfg.m
    rng = np.random.default_rng(1)
    src = rand_rows(rng, 64, n)
    eye = np.eye(n, dtype=np.int64)
    image = [(0, src), (64, eye)]
    out = 256
    sch = g.Scheduler(cfg, image)
    sch.add(g.dma_load(0, g.VMEM, 10, 32))                       # VMEM 10..41
    sch.add(g.dma_load(32, g.A, 0, 8, k=g.ALL))                  # every A 0..7
    sch.add(g.move(g.VMEM, 10, g.A, 8, 8, dk=m - 1))             # A[m-1] 8..15
    sch.add(g.move(g.VMEM, 18, g.VMEM, 100, 8, transpose=True))  # VMEM 100.. = rows 18.. transposed
    sch.add(g.move(g.A, 0, g.VMEM, 120, 8, sk=0))                # A[0] -> VMEM
    sch.add(g.move(g.VMEM, 26, g.W, 0, n, dk=0))                 # W[0] 0..n-1
    sch.add(g.move(g.VMEM, 26, g.W, 0, n, dk=1, transpose=True))  # W[1], transposed
    for k in (0, 1):
        sch.add(g.dma_load(64, g.A, 16, n, k=k))                # A[k] 16.. = I
        sch.add(g.load_w(k, 0))
        sch.add(g.matmul(k, 16, 0, n))                           # C = I W = W
        sch.add(g.pop(k, 0, 24, n, 1, 0))                        # A 24.. = W
        sch.add(g.dma_store(g.A, 24, out + 16 * k, n, k=k))
    sch.add(g.dma_store(g.VMEM, 100, out + 32, n))
    sch.add(g.dma_store(g.VMEM, 120, out + 40, 8))
    sch.add(g.dma_store(g.A, 8, out + 48, 8, k=m - 1))
    sch.add(g.dma_store(g.A, 0, out + 56, 8, k=m - 1))
    want = await check(dut, sch.words(), image, cfg, out, out + 63, "moves")
    got = want.main
    assert np.array_equal(got[out:out + n], src[16:16 + n])
    assert np.array_equal(got[out + 16:out + 16 + n], src[16:16 + n].T)
    assert np.array_equal(got[out + 32:out + 32 + n], src[8:8 + n].T)


@cocotb.test(skip=BENCH != "units")
async def vector_unit(dut):
    """Every VPU operation on random rows, against NumPy."""
    cfg = cfg_of(dut)
    n = cfg.n
    rng = np.random.default_rng(2)
    nt, groups = 6, 5
    x = rand_rows(rng, nt * groups + 8, n)
    tab = rand_rows(rng, 256 // n, n)
    logits = rand_rows(rng, 3 * groups, n, -60, 60)
    image = [(0, x), (100, tab), (200, logits)]
    sch = g.Scheduler(cfg, image)
    sch.add(g.dma_load(0, g.VMEM, 0, len(x)))
    sch.add(g.dma_load(100, g.VMEM, 100, len(tab)))
    sch.add(g.dma_load(200, g.VMEM, 200, len(logits)))
    sch.add(g.vpu(g.ADD, dst=300, a=0, b=8, count=16, alpha=3000, beta=40000, shift=14))
    sch.add(g.vpu(g.LOADT, a=100))
    sch.add(g.vpu(g.LUT, dst=320, a=0, count=16))
    sch.add(g.vpu(g.NORM, dst=340, a=0, count=groups, nt=nt, stride=groups, k=4))
    sch.add(g.vpu(g.NORM, dst=380, a=0, count=2, nt=3, stride=2, k=6))
    sch.add(g.vpu(g.SOFTMAX, dst=400, a=200, count=groups, nt=3, stride=groups, b=1))
    sch.add(g.vpu(g.SOFTMAX, dst=420, a=200, count=4, nt=2, stride=4, b=0))
    out = 512
    for i, (v, rows) in enumerate(((300, 16), (320, 16), (340, nt * groups), (380, 6), (400, 15), (420, 8))):
        sch.add(g.dma_store(g.VMEM, v, out + 64 * i, rows))
    want = await check(dut, sch.words(), image, cfg, out, out + 6 * 64 - 1, "vector unit")
    got = want.main
    assert np.array_equal(got[out:out + 16], g.vpu_add(x[:16], x[8:24], 3000, 40000, 14))
    assert np.array_equal(got[out + 64:out + 80], tab.reshape(-1)[x[:16] & 0xFF])
    xs = x[:nt * groups].reshape(nt, groups, n).transpose(1, 0, 2).reshape(groups, -1)
    norm = g.vpu_norm(xs, 4).reshape(groups, nt, n).transpose(1, 0, 2).reshape(-1, n)
    assert np.array_equal(got[out + 128:out + 128 + nt * groups], norm)
    ls = logits.reshape(3, groups, n).transpose(1, 0, 2).reshape(groups, -1)
    sm = g.vpu_softmax(ls, 1).reshape(groups, 3, n).transpose(1, 0, 2).reshape(-1, n)
    assert np.array_equal(got[out + 256:out + 256 + 15], sm)


@cocotb.test(skip=BENCH != "units")
async def err_when_a_unit_is_busy(dut):
    """An instruction for a busy unit is dropped and sets err, whichever
    unit it is."""
    cfg = cfg_of(dut)
    n = cfg.n
    image = [(0, np.arange(64 * n).reshape(64, n) % 100)]
    for first, second, what in (
            (g.dma_load(0, g.VMEM, 0, 8, wait=20), g.dma_load(8, g.VMEM, 8, 8, wait=3), "DMA"),
            (g.vpu(g.LOADT, a=0, wait=20), g.vpu(g.LOADT, a=0, wait=5), "VPU"),
            (g.move(g.VMEM, 0, g.VMEM, 64, 8, wait=20), g.move(g.VMEM, 0, g.VMEM, 80, 4, wait=7), "MOVE"),
            (g.load_w(0, 0, wait=20), g.load_w(0, 0, wait=2), "LOAD_W")):
        pre = [g.dma_load(0, g.VMEM, 0, 64), g.dma_load(0, g.W, 0, n, k=0, wait=70)]
        words = [g.encode(i) for i in pre + [first, second]] + [g.encode(g.end())]
        want = await check(dut, words, image, cfg, 0, 63, what)
        assert want.err, f"{what}: golden.run should have set err"


@cocotb.test(skip=BENCH != "units")
async def random_programs(dut):
    """Random legal programs that use every unit at once."""
    cfg = cfg_of(dut)
    n, m = cfg.n, cfg.m
    rnd = random.Random(3)
    rng = np.random.default_rng(3)
    for trial in range(4):
        image = [(0, rand_rows(rng, 128, n)), (128, np.zeros((512, n), np.int64))]
        sch = g.Scheduler(cfg, image)
        sch.add(g.dma_load(0, g.VMEM, 0, 128))
        sch.add(g.dma_load(128, g.VMEM, 512, 512))   # every output row starts at 0
        sch.add(g.vpu(g.LOADT, a=64))
        for _ in range(40):
            r = rnd.random()
            k = rnd.randrange(m)
            if r < 0.2:
                sch.add(g.dma_load(rnd.randrange(64), rnd.choice([g.VMEM, g.A]), 100 + rnd.randrange(20),
                                   rnd.randrange(1, 9), k=rnd.choice([k, g.ALL])))
            elif r < 0.4:
                sch.add(g.move(g.VMEM, rnd.randrange(64), g.VMEM, 512 + rnd.randrange(64),
                               rnd.randrange(1, 9), transpose=rnd.random() < 0.3))
            elif r < 0.55:
                sch.add(g.move(g.VMEM, rnd.randrange(64), g.W, 0, n, dk=k))
                sch.add(g.load_w(k, 0))
                sch.add(g.move(g.VMEM, rnd.randrange(64), g.A, 64, n, dk=k))
                sch.add(g.matmul(k, 64, 0, n, acc=False))
                sch.add(g.pop(k, 0, 80, n, rnd.randrange(1, 300), rnd.randrange(0, 12)))
                sch.add(g.move(g.A, 80, g.VMEM, 600 + rnd.randrange(32), n, sk=k))
            elif r < 0.7:
                sch.add(g.vpu(g.ADD, dst=700 + rnd.randrange(32), a=rnd.randrange(64), b=rnd.randrange(64),
                              count=rnd.randrange(1, 12), alpha=rnd.randrange(1 << 16),
                              beta=rnd.randrange(1 << 16), shift=rnd.randrange(32)))
            elif r < 0.8:
                sch.add(g.vpu(g.LUT, dst=760 + rnd.randrange(32), a=rnd.randrange(64), count=rnd.randrange(1, 9)))
            elif r < 0.9:
                sch.add(g.vpu(g.NORM, dst=800 + rnd.randrange(32), a=rnd.randrange(32), count=rnd.randrange(1, 4),
                              nt=rnd.randrange(1, 5), stride=rnd.randrange(1, 6), k=rnd.randrange(8)))
            else:
                sch.add(g.vpu(g.SOFTMAX, dst=860 + rnd.randrange(32), a=rnd.randrange(32),
                              count=rnd.randrange(1, 4), nt=rnd.randrange(1, 4), stride=rnd.randrange(1, 6),
                              b=rnd.randrange(4)))
        for v in (512, 600, 700, 760, 800, 860):
            sch.add(g.dma_store(g.VMEM, v, 1024 + v, 64))
        await check(dut, sch.words(), image, cfg, 1024 + 512, 1024 + 923, f"random program {trial}")


# --- the GPT-2 blocks --------------------------------------------------------------

async def block(dut, name):
    d = gpt2.load(name)
    cfg = cfg_of(dut)
    words, image, lay, _ = gpt2.program(d, cfg)
    want = await check(dut, words, image, cfg, lay.my, lay.my + lay.KT * lay.T - 1, name)
    y = lay.output(want.main)
    ref = gpt2.reference(d)["y"]
    assert np.array_equal(y, ref), "golden.run does not match gpt2.reference()"
    dut._log.info(f"{name}: {want.cycles} cycles, bit-exact against NumPy")


@cocotb.test(skip=BENCH != "mini")
async def mini_block(dut):
    """A small random block of GPT-2's shape, bit-exact and to the edge."""
    await block(dut, "mini_block")


@cocotb.test(skip=BENCH != "gpt2" or (cocotb.SIM_NAME.lower().startswith("icarus")
                                       and not os.environ.get("OPENTPU_SLOW")))
async def gpt2_block0(dut):
    """GPT-2 small's first block over 32 tokens: bit-exact and to the edge.
    About a million edges: Verilator only, unless OPENTPU_SLOW is set."""
    await block(dut, "gpt2_block0")
