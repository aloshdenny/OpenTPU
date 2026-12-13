# SPDX-License-Identifier: Apache-2.0
"""Module 04 RTL tests: the cache on its own, then module 02's CPU running the
same dot product with no cache and with caches of 8 and 16 lines.

Every cycle count is checked against machine.py, the Python model of the CPU
and cache. The CPU is module 02's reference solution (hw/02-cpu), so only the
cache is yours.
"""
import importlib.util
import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

import machine

BENCH = os.environ.get("OPENTPU_BENCH", "")
ROOT = Path(__file__).resolve().parents[3]

_spec = importlib.util.spec_from_file_location("ref_asm", ROOT / "hw" / "02-cpu" / "asm.py")
ref_asm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ref_asm)
assemble = ref_asm.assemble


def read(signal, name):
    value = signal.value
    assert value.is_resolvable, (
        f"{name} is {value}: some bits are X or Z, so something is not driven. "
        "Is there still a TODO in cache.sv?"
    )
    return int(value)


async def memory(dut, valid, ready, addr, rdata, contents, latency, rst=None, we=None, wdata=None):
    """A memory with a fixed latency, acting on falling edges (as in module 02)."""
    ready.value, rdata.value = 0, 0
    count = 0
    while True:
        await FallingEdge(dut.clk)
        if rst is not None and int(rst.value):
            ready.value, count = 0, 0
            continue
        if int(ready.value):
            ready.value, count = 0, 0
            continue
        if not valid.value.is_resolvable or not int(valid.value):
            count = 0
            continue
        count += 1
        if count < latency:
            continue
        a = read(addr, "address")
        if we is not None and read(we, "write enable"):
            contents[a] = read(wdata, "write data")
        rdata.value = contents.get(a, 0xE000 if we is None else 0)
        ready.value = 1


# ---------------------------------------------------------------------------
# The cache on its own (LINES = 4)
# ---------------------------------------------------------------------------

async def access(dut, addr, write=False, value=0):
    """One CPU access. Returns (cycles the CPU would wait, word read)."""
    await RisingEdge(dut.clk)
    dut.c_valid.value, dut.c_we.value = 1, int(write)
    dut.c_addr.value, dut.c_wdata.value = addr, value
    waited = 0
    while True:
        await FallingEdge(dut.clk)
        waited += 1
        assert waited < 100, f"no c_ready for address {addr} after 100 cycles"
        if read(dut.c_ready, "c_ready"):
            word = None if write else read(dut.c_rdata, "c_rdata")
            await RisingEdge(dut.clk)    # the CPU takes it at this edge
            dut.c_valid.value = 0
            return waited, word


@cocotb.test(skip=BENCH != "cache")
async def cache_hits_misses_and_writes(dut):
    L = 3
    mem = {a: 1000 + a for a in range(64)}
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    cocotb.start_soon(memory(dut, dut.m_valid, dut.m_ready, dut.m_addr, dut.m_rdata, mem, L,
                             we=dut.m_we, wdata=dut.m_wdata))
    dut.c_valid.value, dut.c_we.value, dut.c_addr.value, dut.c_wdata.value = 0, 0, 0, 0
    dut.rst.value = 1
    await ClockCycles(dut.clk, 3)
    dut.rst.value = 0

    steps = [  # (address, write, value, expected wait, expected word, why)
        (5, False, 0, 2 + L, 1005, "a read miss"),
        (5, False, 0, 1, 1005, "the same address again: a hit"),
        (9, False, 0, 2 + L, 1009, "9 maps to line 1, like 5: a miss that evicts 5"),
        (5, False, 0, 2 + L, 1005, "5 again: evicted, so a miss"),
        (5, True, 77, 2 + L, None, "a write: always goes to memory"),
        (5, False, 0, 1, 77, "the write hit, so the line holds the new value"),
        (2, False, 0, 2 + L, 1002, "a read miss into line 2"),
        (6, True, 88, 2 + L, None, "a write miss: 6 maps to line 2 too"),
        (2, False, 0, 1, 1002, "the write missed, so line 2 must still hold address 2"),
        (6, False, 0, 2 + L, 88, "a write miss does not allocate: this read misses"),
    ]
    for addr, write, value, want_wait, want_word, why in steps:
        waited, word = await access(dut, addr, write, value)
        assert waited == want_wait, f"{why}: expected a wait of {want_wait} cycles, got {waited}"
        if want_word is not None:
            assert word == want_word, f"{why}: expected {want_word}, got {word}"
    assert mem[5] == 77 and mem[6] == 88, "writes must reach memory"
    assert read(dut.hits, "hits") == 3, f"expected 3 hits, got {int(dut.hits.value)}"
    assert read(dut.misses, "misses") == 5, f"expected 5 misses, got {int(dut.misses.value)}"

    dut.rst.value = 1
    await ClockCycles(dut.clk, 2)
    dut.rst.value = 0
    assert read(dut.hits, "hits") == 0 and read(dut.misses, "misses") == 0
    waited, _ = await access(dut, 5)
    assert waited == 2 + L, "after reset every line must be empty"


# ---------------------------------------------------------------------------
# The CPU with and without the cache
# ---------------------------------------------------------------------------

def dot_src(b_offset=8, out=16):
    return f"""
            ldi r1, 0
            ldi r2, 8
            ldi r3, 0
            ldi r7, 1
    loop:   ld  r4, 0(r1)
            ld  r5, {b_offset}(r1)
            mul r6, r4, r5
            add r3, r3, r6
            add r1, r1, r7
            sub r2, r2, r7
            bnz r2, loop
            ldi r6, 0
            st  r3, {out}(r6)
            halt
    """


def noise_src(seed, loads=12):
    """Another program that runs first and leaves its own lines in the cache."""
    r = random.Random(seed)
    return "ldi r0, 0\n" + "".join(f"ld r1, {r.randrange(64)}(r0)\n" for _ in range(loads)) + "halt\n"


DATA = {i: i + 1 for i in range(8)} | {8 + i: 2 * i + 3 for i in range(8)}
DOT = sum((i + 1) * (2 * i + 3) for i in range(8))


async def run(dut, words, mem, li=1, latency=4, cold=True):
    """Run a program. Returns (cycles, read hits, read misses) for this run.
    cold=False resets only the CPU, so the cache keeps its lines."""
    program = dict(enumerate(words))
    tasks = [
        cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start()),
        cocotb.start_soon(memory(dut, dut.imem_valid, dut.imem_ready, dut.imem_addr,
                                 dut.imem_data, program, li, rst=dut.rst)),
        cocotb.start_soon(memory(dut, dut.mem_valid, dut.mem_ready, dut.mem_addr,
                                 dut.mem_rdata, mem, latency, rst=dut.rst,
                                 we=dut.mem_we, wdata=dut.mem_wdata)),
    ]
    try:
        dut.rst.value = 1
        dut.cache_rst.value = int(cold)
        await ClockCycles(dut.clk, 3)
        dut.cache_rst.value = 0
        await RisingEdge(dut.clk)
        hits0, misses0 = read(dut.hits, "hits"), read(dut.misses, "misses")
        dut.rst.value = 0
        cycles = 0
        while True:
            await RisingEdge(dut.clk)
            cycles += 1
            await ReadOnly()
            if dut.halted.value.is_resolvable and int(dut.halted.value):
                return (cycles, read(dut.hits, "hits") - hits0,
                        read(dut.misses, "misses") - misses0)
            assert cycles < 100_000, "the program did not halt"
    finally:
        await Timer(1, unit="ns")
        for t in tasks:
            t.cancel()


def model_cache():
    lines = {"cache8": 8, "cache16": 16}.get(BENCH)
    return machine.Cache(lines) if lines else None


async def check(dut, src, mem, cache, latency=4, cold=True, label=""):
    words = assemble(src)
    want_mem, want_cycles = machine.run(words, dict(mem), latency=latency, cache=cache)
    cycles, hits, misses = await run(dut, words, mem, latency=latency, cold=cold)
    assert cycles == want_cycles, (
        f"{label}: expected {want_cycles} cycles, got {cycles}. Check the wait for a hit (1), "
        f"a miss (2 + L) and a write (2 + L)."
    )
    for a, v in want_mem.items():
        assert mem.get(a, 0) == v, f"{label}: data memory[{a}] should be {v}, is {mem.get(a, 0)}"
    return cycles, hits, misses


@cocotb.test(skip=BENCH not in ("nocache", "cache8", "cache16"))
async def dot_product_cold_then_warm(dut):
    cache = model_cache()
    mem = dict(DATA)
    cold, h1, m1 = await check(dut, dot_src(), mem, cache, label="cold run")
    assert mem[16] == DOT
    warm, h2, m2 = await check(dut, dot_src(), mem, cache, cold=False, label="warm run")
    dut._log.info(f"{BENCH}: cold {cold} cycles ({h1} hits, {m1} misses), "
                  f"warm {warm} cycles ({h2} hits, {m2} misses)")
    if BENCH == "nocache":
        assert cold == warm, "with no cache, history cannot matter"
    if BENCH == "cache8":
        # a[i] at i and b[i] at 8 + i share line i: every read evicts the other.
        assert h1 == h2 == 0 and cold == warm, "a and b should thrash an 8-line cache"
    if BENCH == "cache16":
        assert (h2, m2) == (16, 0), f"a warm 16-line cache should hit all 16 reads, got {h2} hits"
        assert warm < cold


@cocotb.test(skip=BENCH not in ("nocache", "cache8", "cache16"))
async def dot_product_after_other_programs(dut):
    """The same program, after five different programs ran before it."""
    counts = set()
    for seed in range(5):
        cache = model_cache()
        mem = dict(DATA)
        await check(dut, noise_src(seed), mem, cache, label=f"other program {seed}")
        cycles, _, _ = await check(dut, dot_src(), mem, cache, cold=False,
                                   label=f"dot product after program {seed}")
        counts.add(cycles)
    dut._log.info(f"{BENCH}: cycle counts seen: {sorted(counts)}")
    if BENCH == "nocache":
        assert len(counts) == 1
    if BENCH == "cache16":
        assert len(counts) > 1, "the cache should make the dot product's time depend on history"


@cocotb.test(skip=BENCH not in ("nocache", "cache8", "cache16"))
async def dot_product_with_b_moved(dut):
    """Move b to address 24: in a 16-line cache, a[i] and b[i] no longer collide."""
    cache = model_cache()
    mem = {i: i + 1 for i in range(8)} | {24 + i: 2 * i + 3 for i in range(8)}
    await check(dut, dot_src(b_offset=24, out=40), mem, cache, label="cold run")
    assert mem[40] == DOT
    _, hits, _ = await check(dut, dot_src(b_offset=24, out=40), mem, cache, cold=False,
                             label="warm run")
    if BENCH == "cache8":
        assert hits == 0, "24 + i still maps to line i of 8"
