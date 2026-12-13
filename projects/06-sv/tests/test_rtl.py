# SPDX-License-Identifier: Apache-2.0
"""Module 06 RTL tests: the FIFO, the UART transmitter, and both together on
the Tiny Tapeout pins.

Every test drives inputs on falling edges and checks outputs on falling edges,
half a cycle away from the rising edges where the design changes, so there
are no races between the test and the design.
"""
import os
import random
from collections import deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

BENCH = os.environ.get("OPENTPU_BENCH", "")


def read(signal, name):
    value = signal.value
    assert value.is_resolvable, (
        f"{name} is {value}: some bits are X or Z. Is it reset, and is every "
        "output driven? Look at it in the waveform (make waves)."
    )
    return int(value)


async def start(dut, reset_name="rst", active=1):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    getattr(dut, reset_name).value = active
    await ClockCycles(dut.clk, 3)
    getattr(dut, reset_name).value = 1 - active
    await FallingEdge(dut.clk)


# ---------------------------------------------------------------------------
# FIFO
# ---------------------------------------------------------------------------

class FifoModel:
    def __init__(self, depth):
        self.depth, self.q = depth, deque()

    def edge(self, push, wdata, pop):
        full, empty = len(self.q) == self.depth, not self.q
        if pop and not empty:
            self.q.popleft()
        if push and not full:
            self.q.append(wdata)


async def fifo_cycle(dut, model, push, wdata, pop, depth, width):
    """Check the outputs against the model, drive one cycle, update the model."""
    n = len(model.q)
    count = read(dut.count, "count")
    assert count == n, f"count is {count}, the FIFO holds {n}"
    assert read(dut.empty, "empty") == (n == 0), f"empty is wrong with {n} words in the FIFO"
    assert read(dut.full, "full") == (n == depth), f"full is wrong with {n} of {depth} words"
    if n:
        got = read(dut.rdata, "rdata")
        assert got == model.q[0], f"rdata is {got:#x}, the oldest word is {model.q[0]:#x}"
    dut.push.value, dut.wdata.value, dut.pop.value = push, wdata, pop
    await RisingEdge(dut.clk)
    model.edge(push, wdata, pop)
    await FallingEdge(dut.clk)


def fifo_params(dut):
    return int(dut.DEPTH.value), int(dut.WIDTH.value)


@cocotb.test(skip=not BENCH.startswith("fifo"))
async def fifo_fill_then_drain(dut):
    depth, width = fifo_params(dut)
    dut.push.value, dut.pop.value, dut.wdata.value = 0, 0, 0
    await start(dut)
    model = FifoModel(depth)
    for i in range(depth + 2):                     # the last two pushes must be refused
        await fifo_cycle(dut, model, 1, (i * 37 + 5) % (1 << width), 0, depth, width)
    for _ in range(depth + 2):                     # the last two pops must be ignored
        await fifo_cycle(dut, model, 0, 0, 1, depth, width)
    await fifo_cycle(dut, model, 0, 0, 0, depth, width)


@cocotb.test(skip=not BENCH.startswith("fifo"))
async def fifo_push_and_pop_together(dut):
    depth, width = fifo_params(dut)
    dut.push.value, dut.pop.value, dut.wdata.value = 0, 0, 0
    await start(dut)
    model = FifoModel(depth)
    await fifo_cycle(dut, model, 1, 1, 1, depth, width)       # empty: only the push happens
    for i in range(depth - 1):
        await fifo_cycle(dut, model, 1, 2 + i, 0, depth, width)
    await fifo_cycle(dut, model, 1, 99, 1, depth, width)      # full: only the pop happens
    for i in range(5):
        await fifo_cycle(dut, model, 1, 50 + i, 1, depth, width)  # neither full nor empty: both
    while model.q:
        await fifo_cycle(dut, model, 0, 0, 1, depth, width)
    await fifo_cycle(dut, model, 0, 0, 0, depth, width)


@cocotb.test(skip=not BENCH.startswith("fifo"))
async def fifo_random_against_a_model(dut):
    depth, width = fifo_params(dut)
    rng = random.Random(6)
    dut.push.value, dut.pop.value, dut.wdata.value = 0, 0, 0
    await start(dut)
    model = FifoModel(depth)
    for phase in range(3000):
        bias = (phase // 500) % 3                  # stretches that fill, drain, and churn
        push = rng.random() < (0.8, 0.2, 0.5)[bias]
        pop = rng.random() < (0.2, 0.8, 0.5)[bias]
        await fifo_cycle(dut, model, int(push), rng.getrandbits(width), int(pop), depth, width)
    dut.rst.value = 1
    await RisingEdge(dut.clk)
    dut.rst.value = 0
    await FallingEdge(dut.clk)
    assert read(dut.empty, "empty") == 1 and read(dut.count, "count") == 0, \
        "reset must empty the FIFO"


# ---------------------------------------------------------------------------
# UART transmitter
# ---------------------------------------------------------------------------

def frame(byte, clks):
    bits = [0] + [(byte >> i) & 1 for i in range(8)] + [1]
    return [b for b in bits for _ in range(clks)]


async def uart_session(dut, plan, clks):
    """plan: (byte, idle cycles before offering it). On every falling edge this
    records tx and ready, then drives valid and data for the next rising edge.
    Returns the records and, for each byte, the falling edge before the rising
    edge that accepted it."""
    line, ready_seen, accepted = [], [], []
    queue = list(plan)
    gap = queue[0][1] if queue else 0
    n = 0
    while queue or n <= accepted[-1][0] + 10 * clks + 3:
        line.append(read(dut.tx, "tx"))
        ready = read(dut.ready, "ready")
        ready_seen.append(ready)
        assert read(dut.busy, "busy") == 1 - ready, "busy must be the opposite of ready"
        if queue and gap == 0:
            dut.valid.value, dut.data.value = 1, queue[0][0]
            if ready:                        # taken at the coming rising edge
                accepted.append((n, queue.pop(0)[0]))
                gap = queue[0][1] if queue else 0
        else:
            dut.valid.value = 0
            gap = max(0, gap - 1)
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        n += 1
    dut.valid.value = 0
    return line, ready_seen, accepted


def check_line(line, ready_seen, accepted, clks):
    want = [1] * len(line)
    busy = [False] * len(line)
    for n, byte in accepted:
        for j, bit in enumerate(frame(byte, clks)):
            if n + 1 + j < len(want):
                want[n + 1 + j] = bit
                busy[n + 1 + j] = True
    for i, (got, w) in enumerate(zip(line, want)):
        if got != w:
            owner = [b for n, b in accepted if n < i <= n + 10 * clks]
            where = ""
            if owner:
                n = [n for n, b in accepted if b == owner[-1] and n < i][-1]
                k = i - n - 1
                part = ["start bit"] + [f"data bit {d}" for d in range(8)] + ["stop bit"]
                where = f" ({part[k // clks]} of byte {owner[-1]:#04x}, its cycle {k % clks + 1} of {clks})"
            raise AssertionError(f"tx at cycle {i} is {got}, expected {w}{where}")
    for i, (r, b) in enumerate(zip(ready_seen, busy)):
        assert r == (not b), f"ready at cycle {i} is {r}, expected {int(not b)}"


@cocotb.test(skip=not BENCH.startswith("uart"))
async def uart_idles_high(dut):
    dut.valid.value, dut.data.value = 0, 0
    await start(dut)
    for i in range(40):
        assert read(dut.tx, "tx") == 1, f"tx must idle high: cycle {i} after reset"
        assert read(dut.ready, "ready") == 1, "ready must be high while idle"
        await FallingEdge(dut.clk)


@cocotb.test(skip=not BENCH.startswith("uart"))
async def uart_one_byte(dut):
    clks = int(dut.CLKS_PER_BIT.value)
    dut.valid.value, dut.data.value = 0, 0
    await start(dut)
    check_line(*await uart_session(dut, [(0xA5, 3)], clks), clks)


@cocotb.test(skip=not BENCH.startswith("uart"))
async def uart_back_to_back(dut):
    clks = int(dut.CLKS_PER_BIT.value)
    dut.valid.value, dut.data.value = 0, 0
    await start(dut)
    plan = [(b, 0) for b in (0x00, 0xFF, 0x55, 0x80, 0x01)]
    check_line(*await uart_session(dut, plan, clks), clks)


@cocotb.test(skip=not BENCH.startswith("uart"))
async def uart_random_bytes_and_gaps(dut):
    clks = int(dut.CLKS_PER_BIT.value)
    rng = random.Random(7)
    dut.valid.value, dut.data.value = 0, 0
    await start(dut)
    plan = [(rng.getrandbits(8), rng.choice((0, 0, 1, 5, 23))) for _ in range(25)]
    check_line(*await uart_session(dut, plan, clks), clks)


# ---------------------------------------------------------------------------
# Tiny Tapeout: bytes in through the pins, out on the serial line
# ---------------------------------------------------------------------------

def decode(line, clks):
    """A UART receiver: find each start bit and sample every bit in its middle."""
    out, i = [], 1
    while i < len(line):
        if line[i - 1] == 1 and line[i] == 0:
            bits = [line[i + clks // 2 + k * clks] for k in range(10)
                    if i + clks // 2 + k * clks < len(line)]
            if len(bits) < 10:
                break
            assert bits[0] == 0 and bits[9] == 1, f"a broken frame at cycle {i}"
            out.append(sum(b << k for k, b in enumerate(bits[1:9])))
            i += 10 * clks
        else:
            i += 1
    return bytes(out)


@cocotb.test(skip=BENCH != "tt")
async def tt_sends_what_it_is_given(dut):
    clks = int(dut.CLKS_PER_BIT.value)
    dut.ui_in.value, dut.uio_in.value, dut.ena.value = 0, 0, 1
    await start(dut, "rst_n", active=0)
    message = b"OpenTPU!"   # 8 bytes, with gaps long enough that nothing is dropped
    line = []

    async def record():
        while True:
            await FallingEdge(dut.clk)
            line.append(read(dut.uo_out, "uo_out") & 1)

    cocotb.start_soon(record())
    assert read(dut.uo_out, "uo_out") & 0b0111 == 0b0101, "after reset: tx high, empty, not full"
    for b in message:
        dut.ui_in.value = b
        await ClockCycles(dut.clk, 2)
        dut.uio_in.value = 1
        await ClockCycles(dut.clk, 3)
        dut.uio_in.value = 0
        await ClockCycles(dut.clk, 6 * clks)
    await ClockCycles(dut.clk, 12 * clks * len(message))
    got = decode(line, clks)
    assert got == message, f"sent {message!r}, the line carried {got!r}"
    assert read(dut.uo_out, "uo_out") & 0b1110 == 0b0100, "at the end: empty, not full, not busy"


@cocotb.test(skip=BENCH != "tt")
async def tt_drops_bytes_when_full(dut):
    clks = int(dut.CLKS_PER_BIT.value)
    dut.ui_in.value, dut.uio_in.value, dut.ena.value = 0, 0, 1
    await start(dut, "rst_n", active=0)
    line = []

    async def record():
        while True:
            await FallingEdge(dut.clk)
            line.append(read(dut.uo_out, "uo_out") & 1)

    cocotb.start_soon(record())
    saw_full = False
    for b in range(10):               # far faster than the line can carry them
        dut.ui_in.value = 0x30 + b
        dut.uio_in.value = 1
        await ClockCycles(dut.clk, 2)
        dut.uio_in.value = 0
        await ClockCycles(dut.clk, 2)
        saw_full |= bool(read(dut.uo_out, "uo_out") & 0b10)
    assert saw_full, "the FIFO should have filled"
    await ClockCycles(dut.clk, 12 * clks * 10)
    got = decode(line, clks)
    # The transmitter takes the first byte at once; 8 more fill the FIFO; the
    # tenth arrives while it is full and is dropped.
    assert got == bytes(range(0x30, 0x39)), f"expected b'012345678', the line carried {got!r}"
