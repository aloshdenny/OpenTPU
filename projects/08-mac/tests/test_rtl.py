# SPDX-License-Identifier: Apache-2.0
"""Module 08 RTL tests: the two multipliers, the MAC and the BF16 FMA, each
bit-exact against the golden models in golden.py.

check.py runs this file once per bench in project.json and names the bench in
OPENTPU_BENCH, so each test knows which design it is driving.
"""
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from golden import Mac, bf16_fma

BENCH = os.environ.get("OPENTPU_BENCH", "")
MUL = BENCH in ("mul_array", "mul_booth")
MAC = BENCH.startswith("mac")
FMA = BENCH == "fma"
ACC_W = 16 if BENCH.startswith("mac16") else 32
SATURATE = BENCH != "mac16_wrap"


def read(signal, name):
    value = signal.value
    assert value.is_resolvable, (
        f"{name} is {value}: some bits are X or Z, so something is not driven or "
        "not reset. Is there still a TODO in this module?"
    )
    return int(value)


def signed(value, bits):
    return value - (1 << bits) if value >> (bits - 1) else value


# --- the multipliers ---------------------------------------------------------

@cocotb.test(skip=not MUL)
async def every_product(dut):
    """All 65,536 pairs of INT8 numbers."""
    wrong = []
    for a in range(-128, 128):
        for b in range(-128, 128):
            dut.a.value, dut.b.value = a & 0xFF, b & 0xFF
            await Timer(1, unit="ns")
            got = signed(read(dut.p, "p"), 16)
            if got != a * b:
                wrong.append((a, b, got))
    assert not wrong, (
        f"{len(wrong)} of 65536 products are wrong, e.g. "
        + ", ".join(f"{a} * {b} gave {g}, not {a * b}" for a, b, g in wrong[:4])
    )


# --- the MAC -----------------------------------------------------------------

async def mac_start(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst.value, dut.en.value, dut.clear.value = 1, 0, 0
    dut.a.value, dut.b.value = 0, 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    model = Mac(ACC_W, SATURATE)
    assert signed(read(dut.acc, "acc"), ACC_W) == 0, "acc must be 0 after reset"
    assert read(dut.sat, "sat") == 0, "sat must be 0 after reset"
    return model


async def mac_step(dut, model, a, b, en=1, clear=0, what=""):
    dut.a.value, dut.b.value = a & 0xFF, b & 0xFF
    dut.en.value, dut.clear.value = en, clear
    model.step(a, b, en, clear)
    await FallingEdge(dut.clk)
    acc, sat = signed(read(dut.acc, "acc"), ACC_W), read(dut.sat, "sat")
    step = f"after a={a}, b={b}, en={en}, clear={clear}{what}"
    assert acc == model.acc, f"acc is {acc}, expected {model.acc} {step}"
    assert sat == int(model.sat), f"sat is {sat}, expected {int(model.sat)} {step}"


@cocotb.test(skip=not MAC)
async def mac_dot_products(dut):
    """Random dot products of random lengths, with idle cycles in between."""
    rng = random.Random(8)
    model = await mac_start(dut)
    for n in range(40):
        length = rng.choice([1, 2, 3, 8, 16, 64, 200])
        for i in range(length):
            if rng.random() < 0.15:
                await mac_step(dut, model, rng.randrange(-128, 128), rng.randrange(-128, 128),
                               en=0, clear=rng.randrange(2), what=" (an idle cycle)")
            await mac_step(dut, model, rng.randrange(-128, 128), rng.randrange(-128, 128),
                           clear=int(i == 0), what=f" (product {i} of dot product {n})")


@cocotb.test(skip=not MAC)
async def mac_extremes(dut):
    """The largest products, in both directions, until the accumulator is full."""
    model = await mac_start(dut)
    # (-128) * (-128) = 16384 is the largest product, and -128 * 127 the most negative.
    for a, b in ((-128, -128), (-128, 127), (127, 127)):
        await mac_step(dut, model, a, b, clear=1)
        steps = 6 if ACC_W == 16 else 40
        for i in range(steps):
            await mac_step(dut, model, a, b, what=f" ({i + 2} products of {a} * {b})")
        await mac_step(dut, model, 0, 0, clear=1, what=" (clear must reset sat)")


@cocotb.test(skip=not MAC or ACC_W != 16)
async def mac_overflow(dut):
    """A 16-bit accumulator overflows after two large products: saturate or wrap,
    in both directions, then come back."""
    model = await mac_start(dut)
    seq = [(-128, -128, 1), (-128, -128, 0), (-128, -128, 0),   # past +32767
           (-128, 127, 0), (-128, 127, 0), (-128, 127, 0),     # back down, sat stays 1
           (-128, 127, 1), (-128, 127, 0), (-128, 127, 0),     # past -32768
           (100, 100, 0), (1, 1, 1), (2, 3, 0)]
    for a, b, clear in seq:
        await mac_step(dut, model, a, b, clear=clear)


@cocotb.test(skip=not MAC)
async def mac_reset_in_the_middle(dut):
    model = await mac_start(dut)
    for a, b in ((5, 7), (-3, 9), (127, -128)):
        await mac_step(dut, model, a, b, clear=int(a == 5))
    dut.rst.value = 1
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    assert signed(read(dut.acc, "acc"), ACC_W) == 0, "reset must clear acc"
    model = Mac(ACC_W, SATURATE)
    await mac_step(dut, model, 3, 4)


# --- the FMA -----------------------------------------------------------------

CORNERS = [
    0x0000, 0x8000,                  # +0, -0
    0x0001, 0x807F, 0x0040,          # subnormals: they count as zero
    0x0080, 0x8080, 0x00FF,          # the smallest normals
    0x3F80, 0xBF80, 0x3F81, 0x3FFF,  # 1, -1, 1 + 1 ulp, 1.9921875
    0x4000, 0xC040, 0x3F00, 0x3B80,  # 2, -3, 0.5, 2^-8
    0x7F7F, 0xFF7F, 0x7F00, 0x5F80,  # the largest finite, its neighbours, 2^64
    0x1F80, 0x2000,                  # 2^-64, 2^-63
    0x7F80, 0xFF80,                  # +inf, -inf
    0x7FC0, 0xFFC1, 0x7F81,          # NaNs
]


def tie_cases(rng, count):
    """Cases whose exact result is exactly halfway between two BF16 numbers."""
    from golden import _classify
    found = []
    while len(found) < count:
        a, b = rng.randrange(0x3000, 0x5000), rng.randrange(0x3000, 0x5000)
        if rng.random() < 0.5:
            c = rng.choice([0x0000, 0x8000])
        else:
            # c a few binades above or below the product, either sign
            e = ((a >> 7) & 255) + ((b >> 7) & 255) - 127 + rng.randrange(-10, 11)
            c = (rng.randrange(2) << 15) | (min(max(e, 1), 254) << 7) | rng.randrange(128)
        _, sa, ea, ma = _classify(a)
        _, sb, eb, mb = _classify(b)
        kc, sc, ec, mc = _classify(c)
        ep = ea + eb - 268
        if kc == "zero":
            total, base = ma * mb, ep
        else:
            base = min(ep, ec - 134)
            total = abs((-1) ** (sa ^ sb) * (ma * mb << (ep - base)) + (-1) ** sc * (mc << (ec - 134 - base)))
        shift = total.bit_length() - 9
        if total and shift > 0 and total & ((1 << shift) - 1) == 1 << (shift - 1):
            found.append((a, b, c))
    return found


async def fma_check(dut, cases, label):
    wrong = []
    for a, b, c in cases:
        dut.a.value, dut.b.value, dut.c.value = a, b, c
        await Timer(1, unit="ns")
        got, want = read(dut.y, "y"), bf16_fma(a, b, c)
        if got != want:
            wrong.append(f"{a:04x} * {b:04x} + {c:04x} gave {got:04x}, not {want:04x}")
    assert not wrong, f"{len(wrong)} of {len(cases)} {label} cases are wrong:\n  " + "\n  ".join(wrong[:6])


@cocotb.test(skip=not FMA)
async def fma_corners(dut):
    """Every combination of 27 special values: 19,683 cases."""
    await fma_check(dut, [(a, b, c) for a in CORNERS for b in CORNERS for c in CORNERS], "corner")


@cocotb.test(skip=not FMA)
async def fma_random(dut):
    rng = random.Random(1)
    await fma_check(dut, [(rng.randrange(65536), rng.randrange(65536), rng.randrange(65536))
                          for _ in range(15000)], "random")


@cocotb.test(skip=not FMA)
async def fma_cancellation(dut):
    """c is close to -(a * b), so most of the leading bits cancel."""
    rng = random.Random(2)
    cases = []
    while len(cases) < 15000:
        a, b = rng.randrange(65536), rng.randrange(65536)
        e = ((a >> 7) & 255) + ((b >> 7) & 255) - 127 + rng.randrange(-3, 4)
        if 1 <= e <= 254:
            sign = 1 - ((a ^ b) >> 15)  # the opposite of the product's sign
            cases.append((a, b, (sign << 15) | (e << 7) | rng.randrange(128)))
    await fma_check(dut, cases, "cancellation")


@cocotb.test(skip=not FMA)
async def fma_ties(dut):
    """Results exactly halfway between two BF16 numbers: round to the even one."""
    rng = random.Random(3)
    hand = [(0x3B80, 0x3F80, 0x3F80),   # 1 + 2^-8: a tie, stays at 1
            (0x3B80, 0x3F80, 0x3F81),   # 1 + 2^-7 + 2^-8: a tie, rounds up to 1 + 2^-6
            (0xBB80, 0x3F80, 0x3F81)]   # 1 + 2^-7 - 2^-8: a tie, rounds down to 1
    await fma_check(dut, hand + tie_cases(rng, 3000), "tie")


@cocotb.test(skip=not FMA)
async def fma_overflow_and_underflow(dut):
    rng = random.Random(4)
    cases = []
    for _ in range(6000):
        big = rng.randrange(0x5F00, 0x7F80) | (rng.randrange(2) << 15)
        tiny = rng.randrange(0x0080, 0x2000) | (rng.randrange(2) << 15)
        mid = rng.randrange(0x3F00, 0x4080) | (rng.randrange(2) << 15)
        cases += [(big, big, rng.choice([0, 0x7F7F, 0xFF7F])),
                  (tiny, tiny, rng.choice([0, 0x8000, 0x0080, 0x8080])),
                  (tiny, mid, tiny ^ 0x8000)]
    await fma_check(dut, cases, "overflow and underflow")
