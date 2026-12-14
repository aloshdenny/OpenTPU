# SPDX-License-Identifier: Apache-2.0
"""Module 09 RTL tests: the PE, the skew lines, and the two arrays, each
against the golden models in golden.py (and so against NumPy).

check.py runs this file once per bench in project.json and names the bench in
OPENTPU_BENCH. The bench name says what it drives: pe*, skew/deskew, array<N>
(systolic_array) or dot<N> (dot_array).
"""
import os
import random
import re

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from golden import Pe, Stream, load_rows, matmul, wrap

BENCH = os.environ.get("OPENTPU_BENCH", "")
PE = BENCH.startswith("pe")
SKEW = BENCH in ("skew", "deskew")
ARRAY = re.match(r"(array|dot)(\d+)", BENCH)
PE_ACC_W = 16 if BENCH == "pe16" else 32
# skew: N = 4, W = 8, lane i delayed i. deskew: N = 5, W = 12, delayed N-1-i.
SKEW_N, SKEW_W, SKEW_REVERSE = (5, 12, 1) if BENCH == "deskew" else (4, 8, 0)
N = int(ARRAY.group(2)) if ARRAY else 0
DOT = bool(ARRAY) and ARRAY.group(1) == "dot"
LAT = 1 if DOT else 2 * N - 1


def read(signal, name):
    value = signal.value
    assert value.is_resolvable, (
        f"{name} is {value}: some bits are X or Z, so something is not driven. "
        "Is there still a TODO in this module?"
    )
    return int(value)


def signed(value, bits):
    return value - (1 << bits) if value >> (bits - 1) else value


def pack(values, bits):
    """Lanes to one integer, lane 0 in the low bits (a packed [N-1:0][W-1:0])."""
    return sum((v & ((1 << bits) - 1)) << (bits * i) for i, v in enumerate(values))


def unpack(value, n, bits):
    return [signed((value >> (bits * i)) & ((1 << bits) - 1), bits) for i in range(n)]


def rand8(rnd, n):
    return [rnd.randint(-128, 127) for _ in range(n)]


# --- the PE ------------------------------------------------------------------

@cocotb.test(skip=not PE)
async def pe_random(dut):
    """4,000 edges of random w_load, weights, activations and partial sums."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    rnd = random.Random(9)
    model = Pe(PE_ACC_W)
    top = 1 << (PE_ACC_W - 1)
    loaded = False
    for t in range(4000):
        w_load = int(t == 0 or rnd.random() < 0.1)
        w_in, a_in = rnd.randint(-128, 127), rnd.randint(-128, 127)
        # Partial sums anywhere, and often near the ends so they wrap around.
        p_in = rnd.choice([rnd.randint(-top, top - 1), top - 1 - rnd.randint(0, 20000),
                           -top + rnd.randint(0, 20000)])
        await FallingEdge(dut.clk)
        dut.w_load.value, dut.w_in.value = w_load, w_in & 0xFF
        dut.a_in.value, dut.p_in.value = a_in & 0xFF, p_in & ((1 << PE_ACC_W) - 1)
        await RisingEdge(dut.clk)
        weight_before = model.w
        model.step(w_load, w_in, a_in, p_in)
        await FallingEdge(dut.clk)
        step = f"on edge {t}: w_load={w_load}, w_in={w_in}, a_in={a_in}, p_in={p_in}"
        w_out = signed(read(dut.w_out, "w_out"), 8)
        a_out = signed(read(dut.a_out, "a_out"), 8)
        assert a_out == a_in, f"a_out is {a_out}, expected a_in {a_in} {step}"
        assert w_out == model.w, (
            f"w_out is {w_out}, expected {model.w} {step}"
            + ("" if w_load else ": with w_load = 0 the weight must not change")
        )
        if loaded:
            p_out = signed(read(dut.p_out, "p_out"), PE_ACC_W)
            assert p_out == model.p, (
                f"p_out is {p_out}, expected p_in + a_in * weight = {p_in} + {a_in} * "
                f"{weight_before} = {model.p} (wrapped to {PE_ACC_W} bits) {step}. "
                "The product uses the weight held before this edge."
            )
        loaded = True


# --- the skew lines ----------------------------------------------------------

@cocotb.test(skip=not SKEW)
async def skew_delays(dut):
    """Every lane comes out exactly its own number of edges late."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    rnd = random.Random(3)
    n, bits = SKEW_N, SKEW_W
    delay = [(n - 1 - i) if SKEW_REVERSE else i for i in range(n)]
    sent = []
    for t in range(200):
        lanes = [rnd.randint(0, (1 << bits) - 1) for _ in range(n)]
        await FallingEdge(dut.clk)
        getattr(dut, "in").value = pack(lanes, bits)  # `in` is a Python keyword
        sent.append(lanes)
        # Lanes with no delay are wires: give them a moment to show the value.
        await Timer(1, unit="ns")
        # Before a lane's first value arrives its registers hold X (there is
        # no reset), so look at each lane on its own, from then on.
        out = str(dut.out.value)[::-1]  # bit 0 first
        for i in range(n):
            if t >= delay[i]:
                lane = out[bits * i: bits * (i + 1)][::-1]
                assert set(lane) <= {"0", "1"}, (
                    f"lane {i} is {lane} on edge {t}: some bits are X or Z, so something "
                    "is not driven. Is there still a TODO in this module?"
                )
                got = {i: int(lane, 2)}
                want = sent[t - delay[i]][i]
                assert got[i] == want, (
                    f"lane {i} is {got[i]}, expected {want}, the value that went in "
                    f"{delay[i]} edge(s) earlier (lane {i} is delayed {delay[i]} "
                    f"edges, with N = {n}, REVERSE = {SKEW_REVERSE})"
                )


# --- the arrays --------------------------------------------------------------

class Driver:
    """Drives one edge at a time and checks every output against Stream."""

    def __init__(self, dut, seed=0):
        self.dut, self.rnd = dut, random.Random(seed)
        self.model = Stream(N, LAT)
        self.edge = 0
        self.results = []  # (edge, y) for every y_valid seen

    async def start(self):
        dut = self.dut
        cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
        dut.rst.value, dut.w_load.value, dut.x_valid.value = 1, 0, 0
        dut.w_row.value, dut.x.value = 0, 0
        await RisingEdge(dut.clk)
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.rst.value = 0

    async def step(self, w_load=0, w_row=None, x_valid=0, x=None):
        dut, rnd = self.dut, self.rnd
        # When a lane is not used its value must not matter: send junk.
        w_row = w_row if w_load else rand8(rnd, N)
        x = x if x_valid else rand8(rnd, N)
        dut.w_load.value, dut.w_row.value = w_load, pack(w_row, 8)
        dut.x_valid.value, dut.x.value = x_valid, pack(x, 8)
        want_valid, want = self.model.step(w_load, w_row, x_valid, x)
        await FallingEdge(dut.clk)
        self.edge += 1
        got_valid = read(dut.y_valid, "y_valid")
        assert got_valid == int(want_valid), (
            f"y_valid is {got_valid} after edge {self.edge}, expected {int(want_valid)}: "
            f"every valid x must come back exactly LAT = {LAT} edges later"
        )
        if want_valid:
            y = unpack(read(dut.y, "y"), N, 32)
            assert y == want, (
                f"y is {y} after edge {self.edge}, expected {want} "
                f"(x W for the x sent {LAT} edges earlier)"
            )
            self.results.append((self.edge, y))

    async def load(self, w):
        for row in load_rows(w):
            await self.step(w_load=1, w_row=row)

    async def drain(self):
        for _ in range(LAT):
            await self.step()


@cocotb.test(skip=not ARRAY)
async def one_vector(dut):
    """One x, and its y exactly LAT edges later and at no other time."""
    d = Driver(dut, 1)
    await d.start()
    w = [[(k + 1) * (n + 2) - 7 for n in range(N)] for k in range(N)]
    await d.load(w)
    x = [3 - k for k in range(N)]
    await d.step(x_valid=1, x=x)
    for _ in range(LAT + 4):
        await d.step()
    assert len(d.results) == 1, f"expected one y, got {len(d.results)}"


@cocotb.test(skip=not ARRAY)
async def weight_rows_land_in_order(dut):
    """x = the unit vector e_k gives back row k of W."""
    d = Driver(dut, 2)
    await d.start()
    w = np.arange(1, N * N + 1).reshape(N, N)
    await d.load(w)
    for k in range(N):
        e = [int(i == k) for i in range(N)]
        await d.step(x_valid=1, x=e)
    await d.drain()
    for k, (_, y) in enumerate(d.results):
        assert y == list(w[k]), (
            f"x = e_{k} gave {y}, expected row {k} of W, {list(w[k])}. Rows of W "
            "go in last first, so the first row sent ends up at the bottom."
        )


@cocotb.test(skip=not ARRAY)
async def stream_back_to_back(dut):
    """Three weight matrices, each with a burst of x on consecutive edges."""
    d = Driver(dut, 3)
    await d.start()
    for batch in range(3):
        w = [rand8(d.rnd, N) for _ in range(N)]
        await d.load(w)
        m = d.rnd.randint(1, 3 * N)
        first = d.edge
        for _ in range(m):
            await d.step(x_valid=1, x=rand8(d.rnd, N))
        await d.drain()
        edges = [e for e, _ in d.results[-m:]]
        assert edges == list(range(first + LAT, first + LAT + m)), (
            f"{m} x vectors on consecutive edges must come back on consecutive edges"
        )


@cocotb.test(skip=not ARRAY)
async def bubbles(dut):
    """x_valid on and off at random, with junk on x when it is off."""
    d = Driver(dut, 4)
    await d.start()
    await d.load([rand8(d.rnd, N) for _ in range(N)])
    for _ in range(300):
        valid = d.rnd.random() < 0.5
        await d.step(x_valid=int(valid), x=rand8(d.rnd, N))
    await d.drain()
    assert len(d.results) > 100


@cocotb.test(skip=not ARRAY)
async def extremes(dut):
    """-128 and 127 everywhere: the largest sums of either sign."""
    d = Driver(dut, 5)
    await d.start()
    for wv in (-128, 127):
        await d.load([[wv] * N for _ in range(N)])
        for xv in (-128, 127, -1, 0, 1):
            await d.step(x_valid=1, x=[xv] * N)
        await d.step(x_valid=1, x=[(-128, 127)[k % 2] for k in range(N)])
        await d.drain()
    big = max(abs(v) for _, y in d.results for v in y)
    assert big == 128 * 128 * N


@cocotb.test(skip=not ARRAY)
async def tiled_matmul(dut):
    """A (24 x 3N) by (3N x 2N) matmul, N x N tile by tile, against NumPy.

    The array only holds one N x N block of W at a time, so the test does what
    module 10's MXU will do in hardware: for every block of W, stream the
    matching columns of X through and add the result into the right block of
    the output.
    """
    d = Driver(dut, 6)
    await d.start()
    rng = np.random.default_rng(6)
    m, kk, nn = 24, 3 * N, 2 * N
    X = rng.integers(-128, 128, (m, kk))
    W = rng.integers(-128, 128, (kk, nn))
    Y = np.zeros((m, nn), dtype=np.int64)
    busy = 0
    for kb in range(0, kk, N):
        for nb in range(0, nn, N):
            await d.load(W[kb:kb + N, nb:nb + N])
            start = len(d.results)
            for row in X[:, kb:kb + N]:
                await d.step(x_valid=1, x=[int(v) for v in row])
                busy += 1
            await d.drain()
            Y[:, nb:nb + N] += np.array([y for _, y in d.results[start:]])
    assert (Y == matmul(X, W)).all(), "the tiled product differs from NumPy"
    macs = m * kk * nn
    dut._log.info(
        f"{macs} MACs in {d.edge} edges: {macs / d.edge:.1f} per edge on average, "
        f"{N * N} per edge while streaming ({busy} streaming edges)"
    )
