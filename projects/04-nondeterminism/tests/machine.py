# SPDX-License-Identifier: Apache-2.0
"""Module 02's CPU with module 04's cache, as a Python model: given.

run() executes a program exactly as the CPU does and counts its cycles under
module 02's timing contract,

    every instruction:  Li + 4 + W

where W, the wait for data memory, now depends on the cache:

    no cache            W = L for ld and st          (L = memory latency)
    read hit            W = 1
    read miss           W = 2 + L, and the line is filled
    write               W = 2 + L (write-through); a write hit updates the line
    anything else       W = 1
"""
MASK = 0xFFFF


def sext(value, bits):
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


class Cache:
    """Direct-mapped, one word per line. Holds tags only: timing needs no data."""

    def __init__(self, lines):
        assert lines >= 2 and lines & (lines - 1) == 0, "LINES must be a power of two"
        self.lines = lines
        self.tags = [None] * lines
        self.hits = self.misses = 0

    def access(self, addr, write, latency):
        index, tag = addr % self.lines, addr // self.lines
        hit = self.tags[index] == tag
        if write:
            return 2 + latency
        if hit:
            self.hits += 1
            return 1
        self.misses += 1
        self.tags[index] = tag
        return 2 + latency


def run(program, data=None, li=1, latency=4, cache=None, max_instructions=100_000):
    """Run until halt. Returns (data memory, cycles). `cache` is updated in place,
    so passing the same Cache to a second run() models a warm cache."""
    regs = [0] * 8
    mem = dict(data or {})
    pc = executed = cycles = 0
    while True:
        if executed >= max_instructions:
            raise RuntimeError("program did not halt")
        word = program[pc] if pc < len(program) else 0xE000
        op = (word >> 13) & 7
        rd, rs, rt = (word >> 10) & 7, (word >> 7) & 7, (word >> 4) & 7
        executed += 1
        wait = 1
        next_pc = (pc + 1) & 0xFF
        if op in (4, 5):
            addr = (regs[rs] + sext(word, 7)) & MASK
            wait = cache.access(addr, op == 5, latency) if cache else latency
            if op == 4:
                regs[rd] = mem.get(addr, 0)
            else:
                mem[addr] = regs[rd]
        elif op == 0:
            regs[rd] = (regs[rs] + regs[rt]) & MASK
        elif op == 1:
            regs[rd] = (regs[rs] - regs[rt]) & MASK
        elif op == 2:
            regs[rd] = (regs[rs] * regs[rt]) & MASK
        elif op == 3:
            regs[rd] = sext(word, 10) & MASK
        elif op == 6:
            if regs[rd] != 0:
                next_pc = (pc + 1 + sext(word, 10)) & 0xFF
        cycles += li + 4 + wait
        if op == 7:
            return mem, cycles
        pc = next_pc
