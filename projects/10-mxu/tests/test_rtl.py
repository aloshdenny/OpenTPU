# SPDX-License-Identifier: Apache-2.0
"""Module 10 RTL tests: pe_db, array_db, requant, act_lut and the MXU, each
against golden.py. The MXU tests run programs at the edges golden.schedule
gives, check every buffer row afterwards, and check that the MXU finishes on
exactly the edge the schedule predicts.

check.py names the bench in OPENTPU_BENCH: pe_db, array<N>, requant, act or
mxu<N>.
"""
import os
import random
import re

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

from golden import (GELU, NAMES, NONE, RELU, SILU, DbStream, Mxu, PeDb, act, encode,
                    layout, load_w, matmul, pop, requant, schedule, tiled_program, wrap)

BENCH = os.environ.get("OPENTPU_BENCH", "")
PE = BENCH == "pe_db"
ARRAY = re.fullmatch(r"array(\d+)", BENCH)
REQUANT = BENCH == "requant"
ACT = BENCH == "act"
MXU = re.fullmatch(r"mxu(\d+)", BENCH)
N = int((ARRAY or MXU).group(1)) if (ARRAY or MXU) else 0
DEPTH = {4: 64, 8: 128}.get(N, 0)  # the MXU benches' WD = AD = CD


def read(signal, name):
    value = signal.value
    assert value.is_resolvable, (
        f"{name} is {value}: some bits are X or Z, so something is not driven "
        "or not written. Is there still a TODO in this module?"
    )
    return int(value)


def signed(value, bits):
    return value - (1 << bits) if value >> (bits - 1) else value


def pack(values, bits):
    return sum((v & ((1 << bits) - 1)) << (bits * i) for i, v in enumerate(values))


def unpack(value, n, bits):
    return [signed((value >> (bits * i)) & ((1 << bits) - 1), bits) for i in range(n)]


def rand8(rnd, n):
    return [rnd.randint(-128, 127) for _ in range(n)]


def clock(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())


# --- pe_db -------------------------------------------------------------------

@cocotb.test(skip=not PE)
async def pe_db_random(dut):
    """4,000 edges of random loads, switches, activations and partial sums."""
    clock(dut)
    rnd = random.Random(10)
    model = PeDb()
    # Give the registers known values first: load, then switch.
    for t in range(4000):
        w_load = int(t == 0 or rnd.random() < 0.15)
        f_in = int(t == 1 or rnd.random() < 0.1)
        w_in, a_in = rnd.randint(-128, 127), rnd.randint(-128, 127)
        p_in = rnd.randint(-(2**31), 2**31 - 1)
        if t == 0:
            await FallingEdge(dut.clk)
        # One rising edge per step: the inputs are set just after a falling
        # edge and the outputs read at the next one.
        dut.w_load.value, dut.w_in.value, dut.f_in.value = w_load, w_in & 0xFF, f_in
        dut.a_in.value, dut.p_in.value = a_in & 0xFF, p_in & 0xFFFFFFFF
        used = model.shadow if f_in else model.active
        model.step(w_load, w_in, a_in, f_in, p_in)
        await FallingEdge(dut.clk)
        step = f"on edge {t}: w_load={w_load}, w_in={w_in}, f_in={f_in}, a_in={a_in}, p_in={p_in}"
        assert signed(read(dut.w_out, "w_out"), 8) == model.shadow, (
            f"w_out (the shadow weight) should be {model.shadow} {step}")
        assert signed(read(dut.a_out, "a_out"), 8) == a_in, f"a_out should be a_in {step}"
        assert read(dut.f_out, "f_out") == f_in, f"f_out should be f_in {step}"
        if t >= 1:
            p_out = signed(read(dut.p_out, "p_out"), 32)
            assert p_out == model.p, (
                f"p_out is {p_out}, expected {p_in} + {a_in} * {used} = {model.p} {step}. "
                + ("With f_in = 1 the product uses the shadow weight." if f_in else
                   "With f_in = 0 the product uses the active weight.")
            )


# --- array_db ----------------------------------------------------------------

class ArrayDriver:
    def __init__(self, dut, seed):
        self.dut, self.rnd = dut, random.Random(seed)
        self.model = DbStream(N)
        self.edge, self.results = 0, []

    async def start(self):
        dut = self.dut
        clock(dut)
        dut.rst.value, dut.w_load.value, dut.x_valid.value, dut.x_swap.value = 1, 0, 0, 0
        dut.w_row.value, dut.x.value = 0, 0
        await RisingEdge(dut.clk)
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.rst.value = 0

    async def step(self, w_row=None, x=None, swap=0):
        dut, rnd = self.dut, self.rnd
        w_load, x_valid = int(w_row is not None), int(x is not None)
        w_row = w_row if w_load else rand8(rnd, N)
        x = x if x_valid else rand8(rnd, N)
        dut.w_load.value, dut.w_row.value = w_load, pack(w_row, 8)
        dut.x_valid.value, dut.x_swap.value, dut.x.value = x_valid, swap, pack(x, 8)
        want_valid, want = self.model.step(w_load, w_row, x_valid, swap, x)
        await FallingEdge(dut.clk)
        self.edge += 1
        got_valid = read(dut.y_valid, "y_valid")
        assert got_valid == int(want_valid), f"y_valid is {got_valid} after edge {self.edge}"
        if want_valid:
            y = unpack(read(dut.y, "y"), N, 32)
            assert y == want, (
                f"y is {y} after edge {self.edge}, expected {want}. If only some "
                "lanes are wrong, those PEs used the other weight matrix: check "
                "where the switch flag goes."
            )
            self.results.append(y)


async def stream_matrices(d, rows_per_matrix, count):
    """Load matrix 0, then stream `count` matrices' rows. Each next matrix
    loads during the stream as early as the rule allows: 2N-2 edges after the
    switch. Returns the number of edges with no valid x after the first."""
    mats = [[rand8(d.rnd, N) for _ in range(N)] for _ in range(count)]
    for row in reversed(mats[0]):
        await d.step(w_row=row)
    idle = 0
    for i in range(count):
        loads = list(reversed(mats[i + 1])) if i + 1 < count else []
        for r in range(max(rows_per_matrix, 2 * N - 2 + len(loads))):
            w_row = loads.pop(0) if r >= 2 * N - 2 and loads else None
            if r < rows_per_matrix:
                await d.step(w_row=w_row, x=rand8(d.rnd, N), swap=int(r == 0))
            else:
                idle += 1
                await d.step(w_row=w_row)
    for _ in range(2 * N):
        await d.step()
    return idle


@cocotb.test(skip=not ARRAY)
async def back_to_back_matrices(dut):
    """Four matrices with no gap between their vectors: each next matrix
    loads while the current one streams."""
    d = ArrayDriver(dut, 1)
    await d.start()
    idle = await stream_matrices(d, 3 * N, 4)
    assert idle == 0, "with 3N rows per matrix there should be no gaps"
    assert len(d.results) == 4 * 3 * N


@cocotb.test(skip=not ARRAY)
async def short_streams(dut):
    """Two rows per matrix: shorter than the 2N-2 edges a switch takes to
    cross the array, so each load has to wait for it."""
    d = ArrayDriver(dut, 2)
    await d.start()
    await stream_matrices(d, 2, 5)
    assert len(d.results) == 10


@cocotb.test(skip=not ARRAY)
async def no_switch_keeps_the_weights(dut):
    """Vectors without x_swap keep using the active matrix, even after a new
    one has loaded into the shadow weights."""
    d = ArrayDriver(dut, 3)
    await d.start()
    w1 = [rand8(d.rnd, N) for _ in range(N)]
    w2 = [rand8(d.rnd, N) for _ in range(N)]
    for row in reversed(w1):
        await d.step(w_row=row)
    await d.step(x=rand8(d.rnd, N), swap=1)
    for _ in range(2 * N):
        await d.step()
    for row in reversed(w2):
        await d.step(w_row=row)
    for _ in range(3):
        await d.step(x=rand8(d.rnd, N))
    await d.step(x=rand8(d.rnd, N), swap=1)
    for _ in range(2 * N):
        await d.step()
    assert len(d.results) == 5


# --- requant and the activations ---------------------------------------------

@cocotb.test(skip=not REQUANT)
async def requant_random(dut):
    """20,000 random sums, scales and shifts, plus the corners, each checked
    two edges later."""
    clock(dut)
    rnd = random.Random(4)
    cases = [(a, s, sh) for a in (0, 1, -1, 2**31 - 1, -(2**31), 255, -256, 383, -383)
             for s in (0, 1, 3, 65535) for sh in (0, 1, 2, 8, 31)]
    for _ in range(20000):
        sh = rnd.randint(0, 31)
        acc = rnd.choice([rnd.randint(-(2**31), 2**31 - 1), rnd.randint(-5000, 5000)])
        scale = rnd.choice([rnd.randint(0, 65535), rnd.randint(1, 300)])
        # Aim at ties: acc * scale an odd multiple of 2^(sh-1).
        if sh and rnd.random() < 0.2:
            scale = 1
            acc = (2 * rnd.randint(-200, 200) + 1) << (sh - 1) if sh < 24 else acc
        cases.append((acc, scale, sh))
    sent = []
    for t, (acc, scale, sh) in enumerate(cases + [(0, 0, 0)] * 2):
        await FallingEdge(dut.clk)
        dut.acc.value, dut.scale.value, dut.shift.value = acc & 0xFFFFFFFF, scale, sh
        sent.append((acc, scale, sh))
        if t >= 2:
            a, s, h = sent[t - 2]
            got = signed(read(dut.q, "q"), 8)
            want = requant(a, s, h)
            assert got == want, (
                f"requant({a}, scale={s}, shift={h}) gave {got}, expected {want} "
                f"(the exact value is {a * s / 2**h}; round half up, then saturate)"
            )
        await RisingEdge(dut.clk)


@cocotb.test(skip=not ACT)
async def act_every_value(dut):
    """All four activations on all 256 inputs."""
    from cocotb.triggers import Timer
    for kind in (NONE, RELU, GELU, SILU):
        for q in range(-128, 128):
            dut.kind.value, dut.q.value = kind, q & 0xFF
            await Timer(1, unit="ns")
            got = signed(read(dut.y, "y"), 8)
            assert got == act(kind, q), f"kind {kind}, q {q}: got {got}, expected {act(kind, q)}"


# --- the MXU -----------------------------------------------------------------

class MxuDriver:
    def __init__(self, dut, seed=0):
        self.dut, self.rnd = dut, random.Random(seed)
        self.model = Mxu(N, DEPTH, DEPTH, DEPTH)

    async def start(self):
        dut = self.dut
        clock(dut)
        dut.rst.value = 1
        dut.wr_en.value, dut.rd_en.value, dut.instr_valid.value = 0, 0, 0
        dut.wr_sel.value, dut.wr_addr.value, dut.wr_data.value = 0, 0, 0
        dut.rd_sel.value, dut.rd_addr.value, dut.instr.value = 0, 0, 0
        await RisingEdge(dut.clk)
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.rst.value = 0

    async def write(self, sel, base, rows):
        """Host writes (sel 0: W, 1: A), one row per edge."""
        dut = self.dut
        for i, row in enumerate(rows):
            row = [int(v) for v in row]
            dut.wr_en.value, dut.wr_sel.value = 1, sel
            dut.wr_addr.value, dut.wr_data.value = base + i, pack(row, 8)
            (self.model.W if sel == 0 else self.model.A)[base + i] = row
            await FallingEdge(dut.clk)
        dut.wr_en.value = 0

    async def read(self, sel, addr):
        """A host read (sel 0: A, 1: C): the row, one edge later."""
        dut = self.dut
        dut.rd_en.value, dut.rd_sel.value, dut.rd_addr.value = 1, sel, addr
        await FallingEdge(dut.clk)
        dut.rd_en.value = 0
        return unpack(read(dut.rd_data, f"rd_data ({'AC'[sel]}[{addr}])"), N, 32)

    async def run(self, program, edges=None, update_model=True):
        """Issue `program` on the edges the schedule gives (or on `edges`),
        and check that busy falls exactly after the predicted last edge.
        Returns the number of edges, counting from the first instruction's."""
        dut = self.dut
        sched, end = schedule(program, N)
        check_busy = edges is None
        edges = sched if edges is None else edges
        at = dict(zip(edges, program))
        assert len(at) == len(program)
        for e in range(max(end, max(edges)) + 1):
            ins = at.get(e)
            dut.instr_valid.value = int(ins is not None)
            dut.instr.value = encode(*ins) if ins else 0
            await FallingEdge(dut.clk)
            busy = read(dut.busy, "busy")
            assert read(dut.err, "err") == 0, (
                f"err went to 1 on edge {e}" + (f", issuing {NAMES[ins[0]]} {ins[1:4]}" if ins else "")
                + ": an instruction arrived while its unit was busy")
            if check_busy and e < end:
                assert busy == 1, f"busy is 0 after edge {e}, but the program runs until edge {end}"
        dut.instr_valid.value = 0
        assert not check_busy or read(dut.busy, "busy") == 0, (
            f"busy is still 1 after edge {end}, the last edge on which the "
            "schedule says anything happens. Check the latency table in mxu.sv.")
        if update_model:
            self.model.run(program)
        return end + 1

    async def check(self, a_rows=None, c_rows=None):
        """Every given row of A and C against the model."""
        for sel, mem, rows in ((0, self.model.A, a_rows), (1, self.model.C, c_rows)):
            for r in rows or []:
                got = await self.read(sel, r)
                want = [int(v) for v in mem[r]]
                assert got == want, f"{'AC'[sel]}[{r}] is {got}, expected {want}"


def rand_rows(rnd, count):
    return [rand8(rnd, N) for _ in range(count)]


@cocotb.test(skip=not MXU)
async def host_write_and_read(dut):
    """What the host writes to A it reads back, sign-extended to 32 bits."""
    d = MxuDriver(dut, 1)
    await d.start()
    await d.write(1, 0, rand_rows(d.rnd, DEPTH))
    await d.check(a_rows=range(DEPTH))


@cocotb.test(skip=not MXU)
async def one_tile(dut):
    """LOAD_W, MATMUL and POP on one N x N tile."""
    d = MxuDriver(dut, 2)
    await d.start()
    await d.write(0, 0, rand_rows(d.rnd, N))
    await d.write(1, 0, rand_rows(d.rnd, N))
    edges = await d.run([load_w(0), matmul(0, 0, N), pop(0, N, N, scale=1, shift=8)])
    dut._log.info(f"one tile: {edges} edges")
    await d.check(a_rows=range(2 * N), c_rows=range(N))


@cocotb.test(skip=not MXU)
async def accumulate(dut):
    """MATMUL, then ACC twice into the same rows, with three weight tiles."""
    d = MxuDriver(dut, 3)
    await d.start()
    await d.write(0, 0, rand_rows(d.rnd, 3 * N))
    await d.write(1, 0, rand_rows(d.rnd, 3 * 2 * N))
    prog = []
    for t in range(3):
        prog += [load_w(t * N), matmul(t * 2 * N, 0, 2 * N, accumulate=t > 0)]
    await d.run(prog)
    await d.check(c_rows=range(2 * N))


@cocotb.test(skip=not MXU)
async def tiled_matmul(dut):
    """A (4N x 4N) by (4N x 4N) matmul, tile by tile, with requantisation and
    ReLU, against NumPy, in exactly the predicted number of edges."""
    d = MxuDriver(dut, 4)
    await d.start()
    size = 4 * N
    rng = np.random.default_rng(4)
    X = rng.integers(-128, 128, (size, size))
    W = rng.integers(-128, 128, (size, size))
    A, Wb = layout(X, W, N)
    await d.write(0, 0, Wb)
    await d.write(1, 0, A)
    shift = 9 if N == 8 else 8
    prog = tiled_program(N, size, size, size)
    prog += [pop(nb * size, nb * size, size, scale=1, shift=shift, kind=RELU) for nb in range(4)]
    edges = await d.run(prog)
    want_edges = {4: 328, 8: 652}[N]
    assert edges == want_edges, f"the matmul took {edges} edges, the schedule says {want_edges}"
    # The raw sums are X W exactly; the outputs are their requantised ReLU.
    Y = X @ W
    for nb in range(4):
        for i in range(size):
            got = await d.read(1, nb * size + i)
            assert got == [wrap(int(v), 32) for v in Y[i, nb * N:(nb + 1) * N]], f"C row {nb * size + i}"
            got = await d.read(0, nb * size + i)
            want = [act(RELU, requant(int(v), 1, shift)) for v in Y[i, nb * N:(nb + 1) * N]]
            assert got == want, f"A row {nb * size + i}: got {got}, expected {want}"
    macs = size ** 3
    dut._log.info(f"{size}x{size}x{size}: {macs} MACs in {edges} edges = "
                  f"{macs / edges:.1f} per edge, peak {N * N}")


@cocotb.test(skip=not MXU)
async def two_layers(dut):
    """Layer 1's POP writes its outputs into A, and layer 2 reads them from
    there: y = act(requant(act(requant(x W1)) W2)), with every activation."""
    d = MxuDriver(dut, 5)
    await d.start()
    m = 3 * N
    await d.write(0, 0, rand_rows(d.rnd, 2 * N))
    await d.write(1, 0, rand_rows(d.rnd, m))
    for kind1, kind2 in ((GELU, SILU), (SILU, NONE), (RELU, GELU)):
        prog = [load_w(0), matmul(0, 0, m), pop(0, m, m, scale=3, shift=11, kind=kind1),
                load_w(N), matmul(m, m, m), pop(m, 2 * m, m, scale=5, shift=12, kind=kind2)]
        await d.run(prog)
        await d.check(a_rows=range(3 * m), c_rows=range(2 * m))


@cocotb.test(skip=not MXU)
async def random_programs(dut):
    """Random programs of all four instructions, at random addresses."""
    d = MxuDriver(dut, 6)
    await d.start()
    rnd = d.rnd
    await d.write(0, 0, rand_rows(rnd, DEPTH))
    await d.write(1, 0, rand_rows(rnd, DEPTH))
    # Fill every C row first, so a POP never reads one never written.
    prog = [load_w(0)] + [matmul(0, r, N) for r in range(0, DEPTH, N)]
    await d.run(prog)
    for _ in range(4):
        prog = [load_w(rnd.randrange(0, DEPTH - N + 1))]
        for _ in range(12):
            op = rnd.choice(["load", "mm", "acc", "pop", "pop"])
            mrows = rnd.choice([1, 2, N, 2 * N, rnd.randint(1, 3 * N)])
            if op == "load":
                prog.append(load_w(rnd.randrange(0, DEPTH - N + 1)))
            elif op in ("mm", "acc"):
                prog.append(matmul(rnd.randrange(0, DEPTH - mrows + 1),
                                   rnd.randrange(0, DEPTH - mrows + 1), mrows, op == "acc"))
            else:
                prog.append(pop(rnd.randrange(0, DEPTH - mrows + 1), rnd.randrange(0, DEPTH - mrows + 1),
                                mrows, rnd.randint(0, 65535), rnd.randint(0, 31), rnd.randint(0, 3)))
        await d.run(prog)
    await d.check(a_rows=range(DEPTH), c_rows=range(DEPTH))


@cocotb.test(skip=not MXU)
async def one_edge_early_is_wrong(dut):
    """The table is exact, not a safe margin: a POP one edge before the
    schedule allows reads every row a moment before MATMUL writes it."""
    d = MxuDriver(dut, 7)
    await d.start()
    await d.write(0, 0, rand_rows(d.rnd, 2 * N))
    await d.write(1, 0, rand_rows(d.rnd, 2 * N))
    await d.run([load_w(0), matmul(0, 0, N)])
    old = [list(map(int, d.model.C[r])) for r in range(N)]
    prog = [load_w(N), matmul(N, 0, N), pop(0, 0, N)]
    edges, _ = schedule(prog, N)
    early = edges[:2] + [edges[2] - 1]
    await d.run(prog, edges=early, update_model=False)
    for r in range(N):
        got = await d.read(0, r)
        want = [act(NONE, requant(v, 1, 0)) for v in old[r]]
        assert got == want, (
            f"A[{r}] is {got}: a POP one edge early should still have read the old "
            f"sums and given {want}. Is a read or a write one edge off?")


@cocotb.test(skip=not MXU)
async def err_when_busy(dut):
    """Two MATMULs on consecutive edges: the second finds its unit busy."""
    d = MxuDriver(dut, 8)
    await d.start()
    await d.write(0, 0, rand_rows(d.rnd, N))
    await d.write(1, 0, rand_rows(d.rnd, 4))
    for ins in (load_w(0), None, None, None, None, None, None, None, None,
                matmul(0, 0, 4), matmul(0, 4, 4)):
        dut.instr_valid.value = int(ins is not None)
        dut.instr.value = encode(*ins) if ins else 0
        await FallingEdge(dut.clk)
        if ins is not None and ins == matmul(0, 0, 4):
            assert read(dut.err, "err") == 0, "err set by a legal MATMUL"
    dut.instr_valid.value = 0
    await FallingEdge(dut.clk)
    assert read(dut.err, "err") == 1, "a MATMUL while the stream unit is busy must set err"
    for _ in range(40):
        await FallingEdge(dut.clk)
    assert read(dut.err, "err") == 1, "err must stay 1 until reset"
