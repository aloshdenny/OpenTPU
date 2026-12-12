# SPDX-License-Identifier: Apache-2.0
"""Module 00 tests: the counter on the Tiny Tapeout pins."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, ReadOnly

ENABLE, DOWN = 0b01, 0b10


async def start(dut):
    """Start a 50 MHz clock and hold reset for 2 cycles."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 2)
    dut.rst_n.value = 1


def read_count(dut):
    value = dut.uo_out.value
    assert value.is_resolvable, (
        f"uo_out is {value}: some bits are X (unknown), so count was never given a value. "
        "Is the always_ff block still empty?"
    )
    return int(value)


async def count_after(dut, cycles):
    await ClockCycles(dut.clk, cycles)
    await ReadOnly()
    return read_count(dut)


@cocotb.test()
async def reset_clears_the_count(dut):
    await start(dut)
    assert await count_after(dut, 1) == 0, "after reset the count must be 0"


@cocotb.test()
async def counts_up_when_enabled(dut):
    await start(dut)
    dut.ui_in.value = ENABLE
    await RisingEdge(dut.clk)
    start_value = await count_after(dut, 0)
    got = await count_after(dut, 10)
    assert got == (start_value + 10) % 256, f"10 cycles later: expected {start_value + 10}, got {got}"


@cocotb.test()
async def holds_when_disabled(dut):
    await start(dut)
    dut.ui_in.value = ENABLE
    await ClockCycles(dut.clk, 5)
    dut.ui_in.value = 0
    held = await count_after(dut, 1)
    assert held != 0, "the count did not move while enabled"
    assert await count_after(dut, 20) == held, "the count changed while ui_in[0] was low"


@cocotb.test()
async def wraps_from_255_to_0(dut):
    await start(dut)
    dut.ui_in.value = ENABLE
    await ClockCycles(dut.clk, 255)
    await ReadOnly()
    got = read_count(dut)
    assert got == 255, f"expected 255 after 255 enabled cycles, got {got}"
    assert await count_after(dut, 1) == 0, "255 + 1 must wrap to 0"


@cocotb.test()
async def counts_down(dut):
    await start(dut)
    dut.ui_in.value = ENABLE | DOWN
    assert await count_after(dut, 3) == 253, "counting down from 0 for 3 cycles must give 253"


@cocotb.test()
async def bidirectional_pins_are_inputs(dut):
    await start(dut)
    await ReadOnly()
    assert int(dut.uio_oe.value) == 0, "uio_oe must be 0: this design drives no bidirectional pins"
