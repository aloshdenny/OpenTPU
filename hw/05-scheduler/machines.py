"""Module 05: three machines on the ladder from hardware to software scheduling.

All three share one instruction set, one register file and the same
functional units. What changes is who makes sure an instruction's inputs are
ready when it runs.

    rung 2  InOrder   the hardware: it checks every operand and stalls
    rung 3  VLIW      the compiler packs bundles; the hardware checks nothing,
                      but a cache miss still freezes the whole machine
    rung 6  Static    the compiler writes a timetable: every unit, every
                      cycle. Memory is a scratchpad with one fixed latency,
                      and the simulator proves the timetable is legal

The instruction set (16 registers r0..r15, 32-bit integers):

    li   rd, imm             rd = imm                      ALU
    add  rd, rs, rt          rd = rs + rt                  ALU
    sub  rd, rs, rt          rd = rs - rt                  ALU
    addi rd, rs, imm         rd = rs + imm                 ALU
    mul  rd, rs, rt          rd = rs * rt                  MUL
    ld   rd, off(rs)         rd = mem[rs + off]            MEM
    st   rt, off(rs)         mem[rs + off] = rt            MEM
    bnz  rs, label           if rs != 0, go to label       BRANCH (rungs 2, 3)
    halt                     stop once every result is in  (rungs 2, 3)

Latency is the number of cycles from issue until an instruction that needs
the result can issue:

    ALU 1     MUL 3 (pipelined: a new mul may start every cycle)
    MEM: ld 2, plus MISS_PENALTY on a cache miss (rungs 2, 3); st 1
    A taken branch costs one empty cycle before its target issues.

Every machine counts cycles from the first issue (cycle 0) until the last
result has been written: its `cycles` is the first cycle in which nothing is
left to do.
"""

import re

MASK = 0xFFFFFFFF
LATENCY = {"ALU": 1, "MUL": 3, "LD": 2, "ST": 1}
MISS_PENALTY = 8
UNITS = {"li": "ALU", "add": "ALU", "sub": "ALU", "addi": "ALU", "mul": "MUL",
         "ld": "MEM", "st": "MEM", "bnz": "BRANCH", "halt": "BRANCH"}


class ProgramError(Exception):
    """The program is not valid for this machine. The message says why."""


def wrap(x):
    x &= MASK
    return x - (1 << 32) if x >> 31 else x


# --- Instructions -------------------------------------------------------------

class Op:
    """One parsed instruction."""

    def __init__(self, text, line=0):
        self.text, self.line = text.strip(), line
        m = re.fullmatch(r"(\w+)\s*(.*)", self.text)
        if not m or m.group(1) not in UNITS:
            raise ProgramError(f"line {line}: unknown instruction '{self.text}'")
        self.name = m.group(1)
        self.unit = UNITS[self.name]
        args = [a.strip() for a in m.group(2).split(",")] if m.group(2).strip() else []
        self.dest, self.srcs, self.imm, self.label = None, [], 0, None
        try:
            self._parse(args)
        except (ValueError, IndexError):
            raise ProgramError(f"line {line}: cannot read '{self.text}'") from None

    def _parse(self, a):
        n = self.name
        reg = self._reg
        if n == "li":
            self.dest, self.imm = reg(a[0]), int(a[1], 0)
        elif n in ("add", "sub", "mul"):
            self.dest, self.srcs = reg(a[0]), [reg(a[1]), reg(a[2])]
        elif n == "addi":
            self.dest, self.srcs, self.imm = reg(a[0]), [reg(a[1])], int(a[2], 0)
        elif n in ("ld", "st"):
            m = re.fullmatch(r"(-?\w+)\((\w+)\)", a[1].replace(" ", ""))
            if not m:
                raise ValueError
            self.imm, base = int(m.group(1), 0), reg(m.group(2))
            if n == "ld":
                self.dest, self.srcs = reg(a[0]), [base]
            else:
                self.srcs = [base, reg(a[0])]
        elif n == "bnz":
            self.srcs, self.label = [reg(a[0])], a[1]
        elif a:
            raise ValueError
        if len(a) != {"li": 2, "add": 3, "sub": 3, "mul": 3, "addi": 3, "ld": 2,
                      "st": 2, "bnz": 2, "halt": 0}[n]:
            raise ValueError

    @staticmethod
    def _reg(s):
        m = re.fullmatch(r"r(\d+)", s)
        if not m or int(m.group(1)) > 15:
            raise ValueError
        return int(m.group(1))

    def latency(self, miss=False):
        if self.name == "ld":
            return LATENCY["LD"] + (MISS_PENALTY if miss else 0)
        if self.name == "st":
            return LATENCY["ST"]
        return LATENCY.get(self.unit, 1)

    def address(self, regs):
        return wrap(regs[self.srcs[0]] + self.imm)

    def compute(self, regs, mem):
        """The value written to dest (or stored), from register values now."""
        n, s = self.name, [regs[r] for r in self.srcs]
        if n == "li":
            return wrap(self.imm)
        if n == "add":
            return wrap(s[0] + s[1])
        if n == "sub":
            return wrap(s[0] - s[1])
        if n == "addi":
            return wrap(s[0] + self.imm)
        if n == "mul":
            return wrap(s[0] * s[1])
        if n == "ld":
            return mem.get(self.address(regs), 0)
        if n == "st":
            return s[1]
        return None


def split_lines(source):
    """(line number, text) for each non-empty line, comments (;) removed."""
    out = []
    for i, line in enumerate(source.splitlines(), 1):
        line = line.split(";")[0].strip()
        if line:
            out.append((i, line))
    return out


def take_label(text):
    m = re.match(r"(\w+):\s*(.*)", text)
    return (m.group(1), m.group(2).strip()) if m else (None, text)


class Cache:
    """Direct-mapped, one word per line, for loads only (as in module 04).
    Stores write through and do not allocate."""

    def __init__(self, lines=16):
        self.lines, self.tags = lines, [None] * lines

    def load(self, addr):
        """True if this load misses. A miss fills the line."""
        i, tag = addr % self.lines, addr // self.lines
        if self.tags[i] == tag:
            return False
        self.tags[i] = tag
        return True


class Result:
    def __init__(self, regs, mem, cycles, stalls=0):
        self.regs, self.mem, self.cycles, self.stalls = regs, mem, cycles, stalls


# --- Rung 2: in-order, with interlocks ----------------------------------------

def run_inorder(source, data=None, cache=None, limit=100_000, trace=None):
    """One instruction may issue per cycle, in program order. Before issuing,
    the hardware checks that every source register (and the destination) has
    no result still on its way; if one has, it stalls for a cycle and checks
    again. halt waits for every result.

    Pass a list as trace to get (cycle, what happened) for every cycle."""
    cache = cache if cache is not None else Cache()
    log = trace.append if trace is not None else (lambda item: None)
    program, labels = [], {}
    for line, text in split_lines(source):
        label, text = take_label(text)
        if label:
            labels[label] = len(program)
        if text:
            program.append(Op(text, line))
    for op in program:
        if op.label is not None and op.label not in labels:
            raise ProgramError(f"line {op.line}: no label '{op.label}'")
    regs, mem = [0] * 16, dict(data or {})
    ready = [0] * 16           # the cycle each register's newest value arrives
    pending = []               # (cycle, reg, value) results on their way
    pc = cycle = stalls = 0
    while True:
        if cycle > limit:
            raise ProgramError("no halt: is there an endless loop?")
        for item in [p for p in pending if p[0] <= cycle]:
            regs[item[1]] = item[2]
            pending.remove(item)
        op = program[pc] if pc < len(program) else Op("halt")
        need = op.srcs + ([op.dest] if op.dest is not None else [])
        if op.name == "halt":
            if pending:
                log((cycle, "halt: waiting for results"))
                cycle, stalls = cycle + 1, stalls + 1
                continue
            log((cycle, "done"))
            return Result(regs, mem, cycle, stalls)
        waiting = [r for r in need if ready[r] > cycle]
        if waiting:
            log((cycle, f"stall: {op.text} waits for r{waiting[0]} (cycle {ready[waiting[0]]})"))
            cycle, stalls = cycle + 1, stalls + 1
            continue
        pc += 1
        if op.name == "st":
            mem[op.address(regs)] = op.compute(regs, mem)
        elif op.name == "bnz":
            if regs[op.srcs[0]] != 0:
                pc = labels[op.label]
                log((cycle, f"{op.text}: taken"))
                cycle += 1                       # the taken-branch bubble
                log((cycle, "bubble"))
                cycle += 1
                continue
        else:
            miss = op.name == "ld" and cache.load(op.address(regs))
            done = cycle + op.latency(miss)
            log((cycle, f"{op.text}" + (" (miss)" if miss else "") + f": r{op.dest} at {done}"))
            pending.append((done, op.dest, op.compute(regs, mem)))
            ready[op.dest] = done
            cycle += 1
            continue
        log((cycle, op.text))
        cycle += 1


# --- Rung 3: VLIW -------------------------------------------------------------

SLOTS = {"ALU": 2, "MUL": 1, "MEM": 1, "BRANCH": 1}


def parse_bundles(source):
    bundles, labels = [], {}
    for line, text in split_lines(source):
        label, text = take_label(text)
        if label:
            labels[label] = len(bundles)
        if not text:
            continue
        ops = [] if text == "nop" else [Op(t, line) for t in text.split("|")]
        used = {}
        for op in ops:
            used[op.unit] = used.get(op.unit, 0) + 1
            if used[op.unit] > SLOTS[op.unit]:
                raise ProgramError(f"line {line}: more than {SLOTS[op.unit]} {op.unit} "
                                   f"op(s) in one bundle")
        bundles.append(ops)
    for ops in bundles:
        for op in ops:
            if op.label is not None and op.label not in labels:
                raise ProgramError(f"line {op.line}: no label '{op.label}'")
    return bundles, labels


def run_vliw(source, data=None, cache=None, limit=100_000, trace=None):
    """One bundle issues per cycle. Up to 2 ALU ops, 1 mul, 1 ld or st and 1
    bnz or halt, separated by '|'; 'nop' is an empty bundle. Every op in a
    bundle reads its registers as they are at issue. The hardware checks
    nothing: an op that reads a register before an earlier op's result has
    arrived gets the old value. A load that misses the cache freezes the whole
    machine for MISS_PENALTY cycles. halt waits for every result.

    Pass a list as trace to get (cycle, what happened) for every cycle."""
    cache = cache if cache is not None else Cache()
    log = trace.append if trace is not None else (lambda item: None)
    bundles, labels = parse_bundles(source)
    regs, mem = [0] * 16, dict(data or {})
    pending = []
    pc = cycle = stalls = 0

    def arrive(now):
        for item in [p for p in pending if p[0] <= now]:
            regs[item[1]] = item[2]
            pending.remove(item)

    while True:
        if cycle > limit:
            raise ProgramError("no halt: is there an endless loop?")
        arrive(cycle)
        ops = bundles[pc] if pc < len(bundles) else [Op("halt")]
        if any(op.name == "halt" for op in ops) and len(ops) > 1:
            raise ProgramError("halt must be alone in its bundle")
        if ops and ops[0].name == "halt":
            if pending:
                log((cycle, "halt: waiting for results"))
                cycle, stalls = cycle + 1, stalls + 1
                continue
            log((cycle, "done"))
            return Result(regs, mem, cycle, stalls)
        freeze = 0
        for op in ops:
            if op.name == "ld" and cache.load(op.address(regs)):
                freeze = MISS_PENALTY
        if freeze:                         # every unit waits; results in flight wait too
            log((cycle, f"cache miss: frozen for {freeze} cycles"))
            pending[:] = [(c + freeze, r, v) for c, r, v in pending]
            cycle, stalls = cycle + freeze, stalls + freeze
        log((cycle, " | ".join(op.text for op in ops) or "nop"))
        values = [(op, op.compute(regs, mem)) for op in ops]
        next_pc = pc + 1
        for op, value in values:
            if op.name == "st":
                mem[op.address(regs)] = value
            elif op.name == "bnz":
                if regs[op.srcs[0]] != 0:
                    next_pc = labels[op.label]
            else:
                pending.append((cycle + op.latency(), op.dest, value))
        if next_pc != pc + 1:
            cycle += 1                     # the taken-branch bubble
            log((cycle, "bubble"))
        pc = next_pc
        cycle += 1


# --- Rung 6: a static timetable -----------------------------------------------

def run_static(source, data=None):
    """Each line is '@cycle op'. Any number of lines may share a cycle, up to
    the unit limits (2 ALU, 1 MUL, 1 MEM). There is no program counter, no
    branch and no halt: the timetable is the program. Memory is a scratchpad,
    so a load always takes 2 cycles.

    Instead of stalling or returning old values, the simulator refuses any
    timetable that reads a register whose newest value has not arrived, or
    that lets two results land in the same register out of order."""
    by_cycle = {}
    for line, text in split_lines(source):
        m = re.fullmatch(r"@(\d+)\s+(.+)", text)
        if not m:
            raise ProgramError(f"line {line}: expected '@cycle op', got '{text}'")
        op = Op(m.group(2), line)
        if op.unit == "BRANCH":
            raise ProgramError(f"line {line}: a timetable has no {op.name}")
        by_cycle.setdefault(int(m.group(1)), []).append(op)
    regs, mem = [0] * 16, dict(data or {})
    ready = [0] * 16
    writer = [None] * 16
    pending = []
    end = 0
    for cycle in sorted(by_cycle):
        for item in [p for p in pending if p[0] <= cycle]:
            regs[item[1]] = item[2]
            pending.remove(item)
        ops = by_cycle[cycle]
        used = {}
        for op in ops:
            used[op.unit] = used.get(op.unit, 0) + 1
            if used[op.unit] > SLOTS[op.unit]:
                raise ProgramError(f"cycle {cycle}: more than {SLOTS[op.unit]} "
                                   f"{op.unit} op(s)")
            for r in op.srcs:
                if ready[r] > cycle:
                    raise ProgramError(
                        f"line {op.line}, cycle {cycle}: '{op.text}' reads r{r}, but "
                        f"'{writer[r].text}' (line {writer[r].line}) writes it at "
                        f"cycle {ready[r]}")
        values = [(op, op.compute(regs, mem)) for op in ops]
        for op, value in values:
            done = cycle + op.latency()
            end = max(end, done)
            if op.name == "st":
                mem[op.address(regs)] = value
                continue
            if ready[op.dest] > done:
                raise ProgramError(
                    f"line {op.line}, cycle {cycle}: '{op.text}' would land in r{op.dest} "
                    f"at cycle {done}, before '{writer[op.dest].text}' lands at "
                    f"{ready[op.dest]}")
            ready[op.dest], writer[op.dest] = done, op
            pending.append((done, op.dest, value))
    for _, r, v in sorted(pending):
        regs[r] = v
    return Result(regs, mem, end)
