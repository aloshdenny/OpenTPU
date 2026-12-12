# SPDX-License-Identifier: Apache-2.0
"""Module 01 RTL tests: the full adder, the ripple-carry and carry-lookahead
adders, and the 8-bit adder on the Tiny Tapeout pins.

check.py runs this file once per bench in project.json and names the bench in
OPENTPU_BENCH, so each test knows which design it is driving.
"""
import os
import random

import cocotb
from cocotb.triggers import Timer

BENCH = os.environ.get("OPENTPU_BENCH", "")
WIDTH = {"rca4": 4, "rca32": 32, "cla4": 4, "cla32": 32}.get(BENCH)
rng = random.Random(1)


def read(signal, name):
    value = signal.value
    assert value.is_resolvable, (
        f"{name} is {value}: some bits are X or Z, so something is not driven. "
        "Is there still a TODO in this module?"
    )
    return int(value)


async def add(dut, a, b, cin):
    dut.a.value, dut.b.value, dut.cin.value = a, b, cin
    await Timer(1, unit="ns")
    return read(dut.sum, "sum"), read(dut.cout, "cout")


@cocotb.test(skip=BENCH != "full_adder")
async def full_adder_truth_table(dut):
    for a in (0, 1):
        for b in (0, 1):
            for cin in (0, 1):
                s, c = await add(dut, a, b, cin)
                total = a + b + cin
                assert (c, s) == (total >> 1, total & 1), (
                    f"a={a} b={b} cin={cin}: expected sum={total & 1} cout={total >> 1}, "
                    f"got sum={s} cout={c}"
                )


@cocotb.test(skip=WIDTH != 4)
async def every_4_bit_sum(dut):
    for a in range(16):
        for b in range(16):
            for cin in (0, 1):
                s, c = await add(dut, a, b, cin)
                want = a + b + cin
                assert (c << 4 | s) == want, f"{a} + {b} + {cin}: expected {want}, got {c << 4 | s}"


@cocotb.test(skip=WIDTH != 32)
async def random_32_bit_sums(dut):
    cases = [(0, 0, 0), (0xFFFFFFFF, 1, 0), (0xFFFFFFFF, 0, 1), (0xFFFFFFFF, 0xFFFFFFFF, 1),
             (0x80000000, 0x80000000, 0), (0x0F0F0F0F, 0xF0F0F0F0, 1)]
    cases += [(rng.getrandbits(32), rng.getrandbits(32), rng.getrandbits(1)) for _ in range(2000)]
    for a, b, cin in cases:
        s, c = await add(dut, a, b, cin)
        want = a + b + cin
        got = c << 32 | s
        assert got == want, f"{a:#x} + {b:#x} + {cin}: expected {want:#x}, got {got:#x}"


@cocotb.test(skip=WIDTH != 32)
async def carry_ripples_through_every_bit(dut):
    # 0x7FFFFFFF + 1 and similar: a carry born in bit i must travel to the top.
    for i in range(32):
        a = (1 << 32) - (1 << i)
        s, c = await add(dut, a, 1 << i, 0)
        assert (c, s) == (1, 0), f"{a:#x} + {1 << i:#x}: expected 0x100000000, got {c << 32 | s:#x}"


@cocotb.test(skip=BENCH != "tt")
async def tt_pins_add(dut):
    for _ in range(500):
        a, b = rng.getrandbits(8), rng.getrandbits(8)
        dut.ui_in.value, dut.uio_in.value = a, b
        dut.ena.value, dut.clk.value, dut.rst_n.value = 1, 0, 1
        await Timer(1, unit="ns")
        got = read(dut.uo_out, "uo_out")
        assert got == (a + b) & 0xFF, f"{a} + {b}: expected {(a + b) & 0xFF}, got {got}"
    assert read(dut.uio_oe, "uio_oe") == 0, "uio_oe must be 0: the bidirectional pins are inputs"
