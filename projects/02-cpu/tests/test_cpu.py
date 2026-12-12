# SPDX-License-Identifier: Apache-2.0
"""Module 02 RTL tests: the ALU, the register file, the decoder, the whole CPU
running programs, and the CPU on the Tiny Tapeout pins.

check.py runs this file once per bench in project.json and names the bench in
OPENTPU_BENCH. Programs are assembled with the reference assembler in
hw/02-cpu, so a bug in your assembler cannot make your CPU look broken.
"""
import importlib.util
import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

import isa

BENCH = os.environ.get("OPENTPU_BENCH", "")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
rng = random.Random(2)

_spec = importlib.util.spec_from_file_location("ref_asm", ROOT / "hw" / "02-cpu" / "asm.py")
ref_asm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ref_asm)
assemble = ref_asm.assemble


def read(signal, name):
    value = signal.value
    assert value.is_resolvable, (
        f"{name} is {value}: some bits are X or Z, so something is not driven. "
        "Is there still a TODO in this module?"
    )
    return int(value)


# ---------------------------------------------------------------------------
# Unit benches
# ---------------------------------------------------------------------------

@cocotb.test(skip=BENCH != "alu")
async def alu_add_sub_mul(dut):
    cases = [(0, 0), (1, 0xFFFF), (0x8000, 0x8000), (0x1234, 0x0F0F), (300, 300)]
    cases += [(rng.getrandbits(16), rng.getrandbits(16)) for _ in range(500)]
    for op, name, f in ((0, "add", lambda a, b: a + b), (1, "sub", lambda a, b: a - b),
                        (2, "mul", lambda a, b: a * b)):
        for a, b in cases:
            dut.op.value, dut.a.value, dut.b.value = op, a, b
            await Timer(1, unit="ns")
            got, want = read(dut.y, "y"), f(a, b) & 0xFFFF
            assert got == want, f"{name} {a:#06x}, {b:#06x}: expected {want:#06x}, got {got:#06x}"


@cocotb.test(skip=BENCH != "regfile")
async def regfile_reads_writes_and_resets(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.we.value, dut.ra1.value, dut.ra2.value = 0, 0, 0
    dut.rst.value = 1
    await ClockCycles(dut.clk, 2)
    dut.rst.value = 0
    for r in range(8):
        dut.ra1.value = r
        await Timer(1, unit="ns")
        assert read(dut.rd1, "rd1") == 0, f"r{r} must be 0 after reset"
    model = [0] * 8
    for _ in range(300):
        await FallingEdge(dut.clk)
        wa, wd, we = rng.randrange(8), rng.getrandbits(16), rng.random() < 0.6
        ra1, ra2 = rng.randrange(8), rng.randrange(8)
        dut.we.value, dut.wa.value, dut.wd.value = int(we), wa, wd
        dut.ra1.value, dut.ra2.value = ra1, ra2
        await Timer(1, unit="ns")
        # Reads are combinational: they show the value before this edge's write.
        assert read(dut.rd1, "rd1") == model[ra1], f"read r{ra1} on port 1"
        assert read(dut.rd2, "rd2") == model[ra2], f"read r{ra2} on port 2"
        await RisingEdge(dut.clk)
        if we:
            model[wa] = wd


DECODE_CASES = [
    # source,          fields the decoder must produce
    ("add r1, r2, r3", dict(rd=1, ra1=2, ra2=3, alu_op=0, wb_sel=0, reg_write=1)),
    ("sub r4, r5, r6", dict(rd=4, ra1=5, ra2=6, alu_op=1, wb_sel=0, reg_write=1)),
    ("mul r7, r0, r1", dict(rd=7, ra1=0, ra2=1, alu_op=2, wb_sel=0, reg_write=1)),
    ("ldi r2, -3", dict(rd=2, imm=0xFFFD, wb_sel=1, reg_write=1)),
    ("ldi r2, 300", dict(rd=2, imm=300, wb_sel=1, reg_write=1)),
    ("ld r3, -2(r4)", dict(rd=3, ra1=4, imm=0xFFFE, wb_sel=2, reg_write=1, mem_read=1)),
    ("st r5, 7(r6)", dict(ra1=6, ra2=5, imm=7, mem_write=1)),
    ("bnz r1, -4", dict(ra1=1, imm=0xFFFC, branch=1)),
    ("halt", dict(halt=1)),
]


@cocotb.test(skip=BENCH != "decoder")
async def decoder_control_signals(dut):
    flags = ("reg_write", "mem_read", "mem_write", "branch", "halt")
    for src, want in DECODE_CASES:
        (word,) = assemble(src)
        dut.instr.value = word
        await Timer(1, unit="ns")
        for name, value in want.items():
            got = read(getattr(dut, name), name)
            assert got == value, f"{src!r}: {name} should be {value}, got {got}"
        for name in flags:
            if name not in want:
                got = read(getattr(dut, name), name)
                assert got == 0, f"{src!r}: {name} should be 0, got {got}"


# ---------------------------------------------------------------------------
# The whole CPU
# ---------------------------------------------------------------------------

async def memory(dut, prefix, contents, latency, writes=None):
    """A memory with a fixed latency: ready rises `latency` cycles after valid.

    It acts on falling edges, so the CPU always sees stable inputs at the
    rising edge.
    """
    valid = getattr(dut, f"{prefix}_valid")
    ready = getattr(dut, f"{prefix}_ready")
    data = getattr(dut, f"{prefix}_data" if prefix == "imem" else "dmem_rdata")
    ready.value, data.value = 0, 0
    count = 0
    while True:
        await FallingEdge(dut.clk)
        if int(dut.rst.value):  # a memory does not answer a CPU held in reset
            ready.value, count = 0, 0
            continue
        if int(ready.value):  # the word was taken at the last rising edge
            ready.value, count = 0, 0
            continue
        if not valid.value.is_resolvable or not int(valid.value):
            count = 0
            continue
        count += 1
        if count < latency:
            continue
        addr = read(dut.imem_addr if prefix == "imem" else dut.dmem_addr, f"{prefix}_addr")
        if prefix == "dmem" and read(dut.dmem_we, "dmem_we"):
            contents[addr] = read(dut.dmem_wdata, "dmem_wdata")
            if writes is not None:
                writes.append(addr)
        data.value = contents.get(addr, 0 if prefix == "dmem" else 0xE000)
        ready.value = 1


async def run_program(dut, words, data=None, li=1, ld=1, limit=200_000):
    """Run a program on the CPU. Returns (data memory, cycles from reset to halted)."""
    program = {i: w for i, w in enumerate(words)}
    mem = dict(data or {})
    tasks = [
        cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start()),
        cocotb.start_soon(memory(dut, "imem", program, li)),
        cocotb.start_soon(memory(dut, "dmem", mem, ld)),
    ]
    try:
        dut.rst.value = 1
        await ClockCycles(dut.clk, 3)
        # Release reset just after a rising edge: the CPU leaves reset at the
        # next edge, and cycles are counted from there.
        await RisingEdge(dut.clk)
        dut.rst.value = 0
        cycles = 0
        while True:
            await RisingEdge(dut.clk)
            cycles += 1
            await ReadOnly()
            if dut.halted.value.is_resolvable and int(dut.halted.value):
                return mem, cycles
            assert cycles < limit, f"no halt after {limit} cycles (pc = {dut.pc_out.value})"
    finally:
        await Timer(1, unit="ns")  # leave the read-only phase before cancelling
        for t in tasks:
            t.cancel()


async def check_program(dut, src, data=None, li=1, ld=1):
    words = assemble(src)
    want_regs, want_mem, executed, want_cycles = isa.run(words, data, li, ld)
    got_mem, got_cycles = await run_program(dut, words, data, li, ld)
    for addr in sorted(set(want_mem) | set(got_mem)):
        assert got_mem.get(addr, 0) == want_mem.get(addr, 0), (
            f"data memory[{addr}]: expected {want_mem.get(addr, 0):#06x}, got {got_mem.get(addr, 0):#06x}"
        )
    assert got_cycles == want_cycles, (
        f"{executed} instructions should take {want_cycles} cycles with memory latencies "
        f"Li={li}, Ld={ld}; the CPU took {got_cycles}. See the timing contract in README.md."
    )


ONE_EACH = {
    "ldi and st": "ldi r1, 42\n ldi r2, -7\n ldi r0, 0\n st r1, 0(r0)\n st r2, 1(r0)\n halt",
    "add": "ldi r1, 300\n ldi r2, 211\n add r3, r1, r2\n ldi r0, 0\n st r3, 0(r0)\n halt",
    "sub": "ldi r1, 5\n ldi r2, 9\n sub r3, r1, r2\n ldi r0, 0\n st r3, 0(r0)\n halt",
    "mul": "ldi r1, 300\n ldi r2, 300\n mul r3, r1, r2\n ldi r0, 0\n st r3, 0(r0)\n halt",
    "ld": "ldi r1, 10\n ld r2, -3(r1)\n ld r3, 3(r1)\n st r2, 0(r1)\n st r3, 1(r1)\n halt",
    "bnz taken and not taken": """
            ldi r1, 1
            ldi r2, 0
            ldi r0, 0
            bnz r2, skip_a      ; not taken
            ldi r3, 11
            st  r3, 0(r0)
    skip_a: bnz r1, skip_b      ; taken
            ldi r3, 22
            st  r3, 1(r0)
    skip_b: halt
    """,
}


@cocotb.test(skip=BENCH != "cpu")
async def cpu_runs_each_instruction(dut):
    data = {7: 0x1111, 13: 0x2222}
    for name, src in ONE_EACH.items():
        dut._log.info(f"program: {name}")
        await check_program(dut, src, data)


@cocotb.test(skip=BENCH != "cpu")
async def cpu_dot_product(dut):
    a = [rng.randint(-100, 100) & 0xFFFF for _ in range(8)]
    b = [rng.randint(-100, 100) & 0xFFFF for _ in range(8)]
    data = {i: a[i] for i in range(8)} | {8 + i: b[i] for i in range(8)}
    await check_program(dut, (HERE / "programs" / "dot.s").read_text(), data)


@cocotb.test(skip=BENCH != "cpu")
async def cpu_timing_contract_with_slow_memories(dut):
    """The same program must take exactly the predicted number of cycles for any latency."""
    data = {i: i + 1 for i in range(16)}
    for li, ld in ((2, 1), (1, 3), (3, 2)):
        dut._log.info(f"latencies Li={li} Ld={ld}")
        await check_program(dut, (HERE / "programs" / "dot.s").read_text(), data, li, ld)


@cocotb.test(skip=BENCH != "cpu")
async def cpu_fibonacci_loop(dut):
    src = """
            ldi r1, 0          ; fib(0)
            ldi r2, 1          ; fib(1)
            ldi r3, 20         ; how many to write
            ldi r4, 0          ; address
            ldi r7, 1
    next:   st  r1, 0(r4)
            add r5, r1, r2
            add r1, r2, r0     ; r0 is 0: nothing ever writes it here
            add r2, r5, r0
            add r4, r4, r7
            sub r3, r3, r7
            bnz r3, next
            halt
    """
    await check_program(dut, src)


# ---------------------------------------------------------------------------
# The Tiny Tapeout top: load through the pins, run, read back
# ---------------------------------------------------------------------------

TT_DOT = """
; dot product of two 4-element vectors: a at 0..3, b at 4..7, result to 0
        ldi r1, 0
        ldi r2, 4
        ldi r3, 0
        ldi r7, 1
loop:   ld  r4, 0(r1)
        ld  r5, 4(r1)
        mul r6, r4, r5
        add r3, r3, r6
        add r1, r1, r7
        sub r2, r2, r7
        bnz r2, loop
        ldi r6, 0
        st  r3, 0(r6)
        halt
"""


async def tt_command(dut, cmd, byte=0, read_sel=0):
    dut.uio_in.value = (read_sel << 2) | cmd
    dut.ui_in.value = byte
    await RisingEdge(dut.clk)


@cocotb.test(skip=BENCH != "tt")
async def tt_load_run_read(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.ena.value, dut.ui_in.value, dut.uio_in.value = 1, 0, 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    dut.rst_n.value = 1

    words = assemble(TT_DOT)
    a = [rng.randint(-50, 50) & 0xFFFF for _ in range(4)]
    b = [rng.randint(-50, 50) & 0xFFFF for _ in range(4)]
    data = a + b

    await FallingEdge(dut.clk)
    await tt_command(dut, 3)                      # reset the load pointer
    for w in words:                               # program, low byte first
        await tt_command(dut, 1, w & 0xFF)
        await tt_command(dut, 1, w >> 8)
    await tt_command(dut, 3)
    for w in data:                                # data
        await tt_command(dut, 2, w & 0xFF)
        await tt_command(dut, 2, w >> 8)

    # Run: command 0, and watch the status byte (bit 7 = halted).
    dut.uio_in.value = 0b100
    for cycle in range(5000):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.uo_out.value) & 0x80:
            break
    else:
        assert False, "the CPU did not halt"
    await FallingEdge(dut.clk)

    _, want_mem, _, _ = isa.run(words, dict(enumerate(data)))
    for addr in range(8):
        got = 0
        for byte in (0, 1):
            dut.uio_in.value = (addr << 5) | (byte << 4)
            await Timer(1, unit="ns")
            got |= read(dut.uo_out, "uo_out") << (8 * byte)
        assert got == want_mem.get(addr, 0), (
            f"data[{addr}]: expected {want_mem.get(addr, 0):#06x}, got {got:#06x}"
        )
    assert read(dut.uio_oe, "uio_oe") == 0
