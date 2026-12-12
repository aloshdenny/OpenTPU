# SPDX-License-Identifier: Apache-2.0
"""The ISA of the module 02 CPU as a Python model: given, and used by the tests.

run() executes machine words exactly as the CPU must, and also counts the
cycles the CPU must take under the timing contract (see README.md):

    every instruction:  Li (fetch) + 1 (decode) + 1 (request) + W (wait)
                        + 1 (execute) + 1 (update)
    W = Ld for ld and st, else 1

where Li and Ld are the program and data memory latencies in cycles.
"""
MASK = 0xFFFF


def sext(value: int, bits: int) -> int:
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


def decode(word: int) -> dict:
    return {
        "op": (word >> 13) & 7,
        "rd": (word >> 10) & 7,
        "rs": (word >> 7) & 7,
        "rt": (word >> 4) & 7,
        "imm10": sext(word, 10),
        "off7": sext(word, 7),
    }


class Halt(Exception):
    pass


def run(program, data=None, li=1, ld=1, max_instructions=100_000):
    """Run until halt. Returns (registers, data memory dict, executed count, cycles)."""
    regs = [0] * 8
    mem = dict(data or {})
    pc = executed = cycles = 0
    while True:
        if executed >= max_instructions:
            raise RuntimeError("program did not halt")
        word = program[pc] if pc < len(program) else 0xE000  # past the end: halt
        f = decode(word)
        op, executed = f["op"], executed + 1
        is_mem = op in (4, 5)
        cycles += li + 4 + (ld if is_mem else 1)
        next_pc = (pc + 1) & 0xFF
        if op == 0:
            regs[f["rd"]] = (regs[f["rs"]] + regs[f["rt"]]) & MASK
        elif op == 1:
            regs[f["rd"]] = (regs[f["rs"]] - regs[f["rt"]]) & MASK
        elif op == 2:
            regs[f["rd"]] = (regs[f["rs"]] * regs[f["rt"]]) & MASK
        elif op == 3:
            regs[f["rd"]] = f["imm10"] & MASK
        elif op == 4:
            regs[f["rd"]] = mem.get((regs[f["rs"]] + f["off7"]) & MASK, 0)
        elif op == 5:
            mem[(regs[f["rs"]] + f["off7"]) & MASK] = regs[f["rd"]]
        elif op == 6:
            if regs[f["rd"]] != 0:
                next_pc = (pc + 1 + f["imm10"]) & 0xFF
        else:
            return regs, mem, executed, cycles
        pc = next_pc
