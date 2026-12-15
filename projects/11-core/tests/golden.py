# SPDX-License-Identifier: Apache-2.0
"""Golden model for module 11: the core.

The core is the module 02 CPU, unchanged, with three things on its data bus:
a scratchpad, the MXU of module 10 and a DMA engine. Everything here is a
cycle-accurate model of it:

  - run() executes a program and returns the cycle on which the core
    reports halted, every MXU and DMA instruction with the edge it issued
    on, any rule the program broke, and main memory afterwards;
  - mlp_program() is the compiler for module 11's MNIST MLP: it writes the
    assembly that runs both layers.

The memory map (16-bit data addresses):

  0x0000 .. SPAD-1    the scratchpad: SPAD words of 16 bits
  0xFFC0 .. 0xFFFF    the control registers below; a program reaches them
                      as negative offsets from r0, which it keeps at 0:
                      st r1, -1(r0) writes 0xFFFF

    issue: a store here starts an instruction on the store's edge, with
    the stored value as its first operand
      -1  MX_LOAD_W   LOAD_W  a1 = value
      -2  MX_MATMUL   MATMUL  a1 = value, a2 = MX_DST, m = MX_ROWS
      -3  MX_ACC      ACC     a1 = value, a2 = MX_DST, m = MX_ROWS
      -4  MX_POP      POP     a1 = value, a2 = MX_DST, m = MX_ROWS,
                              scale, shift and activation from below
      -5  DMA_TO_W    DMA_ROWS rows, main row DMA_MAIN on -> W row value on
      -6  DMA_TO_A    the same, into A
      -7  DMA_FROM_A  A row value on -> main row DMA_MAIN on
    settings: a store here only sets the register
      -8  MX_DST      8 bits     -11  MX_SHIFT  5 bits     -13  DMA_MAIN  16 bits
      -9  MX_ROWS     8 bits     -12  MX_ACT    2 bits     -14  DMA_ROWS   8 bits
      -10 MX_SCALE   16 bits
  anything else       reads 0, writes do nothing

Every read of the data bus returns on the cycle it is asked for (Ld = 1), so
every CPU instruction takes Li + 5 cycles. Instruction k's store, if it is
one, happens on edge S + Li + 3, where S is the number of cycles the
instructions before it took. Nothing on the bus can make the CPU wait, and
the CPU cannot read whether the MXU or the DMA is busy: there is no status
register to poll. The program has to know.

Main memory is outside the core. Each row is N bytes. It answers a read
asked for on edge e on edge e + LAT exactly, and takes a write on its edge.

The DMA engine, for an instruction issued on edge g with R rows:
  DMA_TO_W / DMA_TO_A   asks main memory for row DMA_MAIN + j on edge
                        g + 1 + j and writes buffer row b + j on edge
                        g + 1 + j + LAT; it is free again on edge g + R
  DMA_FROM_A            reads A row b + j on edge g + 1 + j and writes main
                        row DMA_MAIN + j on edge g + 2 + j; it is free again
                        on edge g + R + 1
The MXU keeps module 10's latency table (projects/10-mxu/tests/golden.py).

The core's err output goes to 1 if an instruction arrives while its unit is
busy. The other rules (a read comes after the write it needs, a buffer row is
written before it is read at all, and the two weight rules of module 10)
the hardware does not check: break one and the answer is wrong. run()
reports them as hazards. The core's halted output
goes to 1 once the CPU has halted and nothing is still to happen.
"""
import importlib.util
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mx = _load("mxu_golden", "projects/10-mxu/tests/golden.py")  # module 10's MXU
asm = _load("asm02", "hw/02-cpu/asm.py")                      # module 02's assembler
isa = _load("isa02", "projects/02-cpu/tests/isa.py")          # module 02's ISA

MX_LOAD_W, MX_MATMUL, MX_ACC, MX_POP = -1, -2, -3, -4
DMA_TO_W, DMA_TO_A, DMA_FROM_A = -5, -6, -7
MX_DST, MX_ROWS, MX_SCALE, MX_SHIFT, MX_ACT = -8, -9, -10, -11, -12
DMA_MAIN, DMA_ROWS = -13, -14
SETTINGS = {MX_DST: 8, MX_ROWS: 8, MX_SCALE: 16, MX_SHIFT: 5, MX_ACT: 2,
            DMA_MAIN: 16, DMA_ROWS: 8}
MX_OPS = {MX_LOAD_W: mx.OP_LOAD_W, MX_MATMUL: mx.OP_MATMUL, MX_ACC: mx.OP_ACC, MX_POP: mx.OP_POP}
TO_W, TO_A, FROM_A = 0, 1, 2
DMA_KINDS = {DMA_TO_W: TO_W, DMA_TO_A: TO_A, DMA_FROM_A: FROM_A}
DMA_NAMES = {TO_W: "DMA_TO_W", TO_A: "DMA_TO_A", FROM_A: "DMA_FROM_A"}


def assemble(src):
    return asm.assemble(src)


def dma_accesses(kind, buf, main, rows, g, lat):
    """(reads, writes) of a DMA instruction issued on edge g, as module 10's
    accesses() gives them: lists of (memory, row, edge)."""
    if kind == FROM_A:
        return ([("A", buf + j, g + 1 + j) for j in range(rows)],
                [("M", main + j, g + 2 + j) for j in range(rows)])
    dst = "W" if kind == TO_W else "A"
    return ([("M", main + j, g + 1 + j) for j in range(rows)],
            [(dst, buf + j, g + 1 + j + lat) for j in range(rows)])


class Result:
    """What run() found. events: (edge, name, operands) per MXU and DMA
    instruction the units accepted, in issue order (one that arrives while
    its unit is busy is dropped, and sets err)."""

    def __init__(self):
        self.events, self.hazards, self.err = [], [], False
        self.cycles = self.halt_edge = self.instructions = 0
        self.main, self.mxu, self.spad = None, None, None


def run(words, main=None, n=8, wd=32, ad=256, cd=128, spad=256, li=1, lat=1,
        max_instructions=2_000_000):
    """Run a program on the core. main: {row: list of N INT8}."""
    res = Result()
    mem = {r: list(v) for r, v in (main or {}).items()}
    sp = [0] * spad
    regs = [0] * 8
    cfg = {k: 0 for k in SETTINGS}
    issued = []  # ("mxu", edge, instruction) or ("dma", edge, (kind, buf, main, rows))
    pc = cycles = executed = 0
    while True:
        if executed >= max_instructions:
            raise RuntimeError("program did not halt")
        word = words[pc] if pc < len(words) else 0xE000
        f = isa.decode(word)
        op = f["op"]
        executed += 1
        store_edge = cycles + li + 3
        cycles += li + 5
        next_pc = pc + 1
        if op == 0:
            regs[f["rd"]] = (regs[f["rs"]] + regs[f["rt"]]) & 0xFFFF
        elif op == 1:
            regs[f["rd"]] = (regs[f["rs"]] - regs[f["rt"]]) & 0xFFFF
        elif op == 2:
            regs[f["rd"]] = (regs[f["rs"]] * regs[f["rt"]]) & 0xFFFF
        elif op == 3:
            regs[f["rd"]] = f["imm10"] & 0xFFFF
        elif op == 4:
            addr = (regs[f["rs"]] + f["off7"]) & 0xFFFF
            regs[f["rd"]] = sp[addr] if addr < spad else 0
        elif op == 5:
            addr = (regs[f["rs"]] + f["off7"]) & 0xFFFF
            value = regs[f["rd"]]
            if addr < spad:
                sp[addr] = value
            elif addr >= 0xFFC0:
                reg = addr - 0x10000
                if reg in SETTINGS:
                    cfg[reg] = value & ((1 << SETTINGS[reg]) - 1)
                elif reg in MX_OPS:
                    ins = (MX_OPS[reg], value & 0xFF, cfg[MX_DST], cfg[MX_ROWS],
                           cfg[MX_SHIFT], cfg[MX_ACT], cfg[MX_SCALE])
                    issued.append(("mxu", store_edge, ins))
                elif reg in DMA_KINDS:
                    issued.append(("dma", store_edge,
                                   (DMA_KINDS[reg], value & 0xFF, cfg[DMA_MAIN], cfg[DMA_ROWS])))
        elif op == 6:
            if regs[f["rd"]] != 0:
                next_pc = pc + 1 + f["imm10"]
        else:
            break
        pc = next_pc & 0xFFFF
    res.halt_edge, res.instructions = cycles, executed
    res.spad = sp

    # The units and the rules, in issue order.
    free = {"w": 0, "s": 0, "dma": 0}
    last_write, last_read = {}, {}
    last_load = last_mm = None
    end = cycles
    accepted = []
    for kind, p, ins in issued:
        if kind == "mxu":
            op = ins[0]
            name = mx.NAMES[op]
            unit = "w" if op == mx.OP_LOAD_W else "s"
            if p < free[unit]:
                # The hardware drops it and raises err.
                res.err = True
                res.hazards.append(f"{name} on edge {p}: its unit is busy until edge {free[unit]}")
                continue
            res.events.append((p, name, ins[1:4] if op != mx.OP_POP else ins[1:4] + ins[4:7]))
            if op in (mx.OP_MATMUL, mx.OP_ACC) and last_load is not None and p < last_load + n:
                res.hazards.append(f"{name} on edge {p}: the LOAD_W on edge {last_load} "
                                   f"is not complete until edge {last_load + n}")
            if op == mx.OP_LOAD_W and last_mm is not None and p < last_mm + 2 * n - 2:
                res.hazards.append(f"LOAD_W on edge {p}: the switch of the MATMUL on edge "
                                   f"{last_mm} has not reached every PE until edge {last_mm + 2 * n - 2}")
            reads, writes = mx.accesses(ins, p, n)
            free[unit] = p + mx.busy_edges(ins, n)
            if op == mx.OP_LOAD_W:
                last_load = p
                end = max(end, p + n + 1)
            if op in (mx.OP_MATMUL, mx.OP_ACC):
                last_mm = p
        else:
            dk, buf, mrow, rows = ins
            name = DMA_NAMES[dk]
            if p < free["dma"]:
                res.err = True
                res.hazards.append(f"{name} on edge {p}: the DMA is busy until edge {free['dma']}")
                continue
            res.events.append((p, name, ins[1:]))
            reads, writes = dma_accesses(dk, buf, mrow, rows, p, lat)
            free["dma"] = p + rows + (1 if dk == FROM_A and rows else 0)
        accepted.append((kind, p, ins))
        for mem_, row, e in reads:
            w = last_write.get((mem_, row))
            if w is None and mem_ != "M":
                # A buffer row holds nothing yet: X in the RTL.
                res.hazards.append(f"{res.events[-1][1]} on edge {p} reads {mem_}[{row}], "
                                   "which nothing has written")
            if w is not None and e <= w:
                res.hazards.append(f"{res.events[-1][1]} on edge {p} reads {mem_}[{row}] on edge "
                                   f"{e}, before it is written on edge {w}")
        for mem_, row, e in writes:
            r = last_read.get((mem_, row))
            if r is not None and e < r:
                res.hazards.append(f"{res.events[-1][1]} on edge {p} writes {mem_}[{row}] on edge "
                                   f"{e}, before it is read on edge {r}")
            w = last_write.get((mem_, row))
            if w is not None and e <= w:
                res.hazards.append(f"{res.events[-1][1]} on edge {p} writes {mem_}[{row}] on edge "
                                   f"{e}, not after its write on edge {w}")
        for mem_, row, e in reads:
            last_read[mem_, row] = max(last_read.get((mem_, row), -1), e)
        for mem_, row, e in writes:
            last_write[mem_, row] = max(last_write.get((mem_, row), -1), e)
            end = max(end, e)
    res.cycles = end

    # What the program does, in issue order: right whenever there are no hazards.
    m = mx.Mxu(n, wd, ad, cd)
    m.shadow = np.zeros((n, n), dtype=np.int64)
    for kind, p, ins in accepted:
        if kind == "mxu":
            op, a1, a2, rows = ins[:4]
            # The buffers' addresses wrap at their depth, as in the RTL.
            if op == mx.OP_LOAD_W:
                m.shadow = m.W[[(a1 + k) % wd for k in range(n)]].copy()
            elif op in (mx.OP_MATMUL, mx.OP_ACC):
                m.weights = m.shadow
                for i in range(rows):
                    y = m.A[(a1 + i) % ad] @ m.weights
                    if op == mx.OP_ACC:
                        y = y + m.C[(a2 + i) % cd]
                    m.C[(a2 + i) % cd] = [mx.wrap(int(v), 32) for v in y]
            elif op == mx.OP_POP:
                shift, act, scale = ins[4:7]
                for j in range(rows):
                    m.A[(a2 + j) % ad] = [mx.act(act, mx.requant(int(v), scale, shift))
                                         for v in m.C[(a1 + j) % cd]]
        else:
            dk, buf, mrow, rows = ins
            for j in range(rows):
                r = (mrow + j) & 0xFFFF
                if dk == FROM_A:
                    mem[r] = [int(v) for v in m.A[(buf + j) % ad]]
                else:
                    row = mem.get(r, [0] * n)
                    if dk == TO_W:
                        m.W[(buf + j) % wd] = row
                    else:
                        m.A[(buf + j) % ad] = row
    res.main, res.mxu = mem, m
    return res


NOP = "add r0, r0, r0"   # does nothing for Li + 5 cycles (r0 stays 0)


def pad_until_legal(lines, run_kw):
    """A straight-line program (a list of assembly lines, no labels) with
    NOPs put in front of any store that would break a rule, found by
    running it: the simulator is the compiler's oracle. Each store waits
    only as long as it must."""
    out = []
    for line in lines:
        out.append(line)
        if not line.split() or line.split()[0] != "st":
            continue
        waited = 0
        while run(assemble("\n".join(out + ["halt"])), **run_kw).hazards:
            out.insert(len(out) - 1, NOP)
            waited += 1
            if waited > 300:
                raise ValueError(f"no wait makes {line!r} legal: "
                                 + run(assemble("\n".join(out + ["halt"])), **run_kw).hazards[-1])
    return out


# --- the MNIST MLP ------------------------------------------------------------

DATA = ROOT / "projects" / "11-core" / "data" / "mnist_mlp.npz"


def load_mlp():
    """The trained, quantised MLP and 64 test digits: see data/README.md."""
    return dict(np.load(DATA))


def mlp_numpy(x, d):
    """The MLP in NumPy: x is (B, 784) INT8. Returns the INT8 logits (B, 10)."""
    rq = np.vectorize(mx.requant)
    h = np.maximum(rq(x.astype(np.int64) @ d["w1"].astype(np.int64), int(d["scale1"]), int(d["shift1"])), 0)
    return rq(h @ d["w2"].astype(np.int64), int(d["scale2"]), int(d["shift2"]))


class MlpLayout:
    """Where everything lives. B images at a time, N = 8."""

    def __init__(self, n=8, b=32, k1=784, h=32, k2out=10):
        self.n, self.b = n, b
        self.k1, self.h, self.out = k1, h, k2out
        self.kt1, self.nt1 = k1 // n, h // n            # layer 1 tiles: 98 x 4
        self.kt2, self.nt2 = h // n, -(-k2out // n)      # layer 2 tiles: 4 x 2
        # main memory rows
        self.w_main = 0                                   # every W tile, in the order they are used
        self.x_main = 4096                                # X, block-column by block-column
        self.out_main = 8192                              # the logits, block-column by block-column
        # buffer rows
        self.x_slot = (0, b)                              # A: two slots for X blocks
        self.h_a = 2 * b                                  # A: the hidden layer, nt1 blocks
        self.y_a = self.h_a + self.nt1 * b                # A: the logits, nt2 blocks
        assert self.y_a + self.nt2 * b <= 256 and self.nt1 * b <= 128

    def main_image(self, x, d):
        """Main memory for images x (B, 784) and the model d."""
        n, b = self.n, self.b
        mem = {}
        row = self.w_main
        w2 = np.zeros((self.h, self.nt2 * n), dtype=np.int64)
        w2[:, :self.out] = d["w2"]
        for w, kt, nt in ((d["w1"], self.kt1, self.nt1), (w2, self.kt2, self.nt2)):
            for kb in range(kt):
                for nb in range(nt):
                    for k in range(n):
                        mem[row] = [int(v) for v in w[kb * n + k, nb * n:(nb + 1) * n]]
                        row += 1
        for kb in range(self.kt1):
            for i in range(b):
                mem[self.x_main + kb * b + i] = [int(v) for v in x[i, kb * n:(kb + 1) * n]]
        return mem

    def logits(self, mem):
        n, b = self.n, self.b
        y = np.zeros((b, self.nt2 * n), dtype=np.int64)
        for nb in range(self.nt2):
            for i in range(b):
                y[i, nb * n:(nb + 1) * n] = mem.get(self.out_main + nb * b + i, [0] * n)
        return y[:, :self.out]


def mlp_program(lay, d, pad=0):
    """The assembly for both layers. pad: extra do-nothing instructions in
    front of each X prefetch's first W DMA (for a slow main memory).

    Registers: r0 = 0, r1 a temporary, r2 the main row of the next W tile,
    r3 the main row of the next X block, r4 the A row of the X block in use,
    r5 the issue register for MATMUL then ACC, r6 the loop counter, r7 = N.
    """
    n, b = lay.n, lay.b
    s1, s0 = lay.x_slot[1], lay.x_slot[0]
    nop = "        add  r0, r0, r0          ; wait 6 cycles\n"
    out = []
    w = out.append

    def tile(nb, slot, other, dst):
        # Prefetch the next W tile into the other slot, then load this one
        # and stream the X block through it.
        w(f"        st   r2, {DMA_MAIN}(r0)        ; next W tile\n")
        w(f"        ldi  r1, {other * n}\n")
        w(f"        st   r1, {DMA_TO_W}(r0)         ; DMA it into W slot {other}\n")
        w(f"        add  r2, r2, r7\n")
        w(f"        ldi  r1, {slot * n}\n")
        w(f"        st   r1, {MX_LOAD_W}(r0)         ; LOAD_W slot {slot}\n")
        w(f"        ldi  r1, {dst}\n")
        w(f"        st   r1, {MX_DST}(r0)         ; C block {nb}\n")
        w(f"        st   r4, 0(r5)          ; MATMUL or ACC\n")

    def const(reg, value, tmp=1):
        """reg = value (0 .. 65535), using tmp as well if it does not fit ldi."""
        if -512 <= value < 512:
            w(f"        ldi  r{reg}, {value}\n")
            return
        hi, lo = divmod(value, 256)
        w(f"        ldi  r{reg}, {hi}\n")
        w(f"        ldi  r{tmp}, 256\n")
        w(f"        mul  r{reg}, r{reg}, r{tmp}\n")
        if lo:
            w(f"        ldi  r{tmp}, {lo}\n")
            w(f"        add  r{reg}, r{reg}, r{tmp}\n")

    w("; The MNIST MLP on the core, written by golden.mlp_program.\n")
    w(f"; Layer 1: {lay.kt1} x {lay.nt1} tiles; layer 2: {lay.kt2} x {lay.nt2}; B = {b}.\n")
    const(7, n)
    const(3, lay.x_main)
    w(f"        ldi  r1, {b}\n")
    w(f"        st   r1, {MX_ROWS}(r0)         ; every MATMUL and POP is B rows\n")
    # X block 0 into slot 0, and the first W tile into W slot 0.
    w(f"        st   r1, {DMA_ROWS}(r0)        ; B rows\n")
    w(f"        st   r3, {DMA_MAIN}(r0)\n")
    w(f"        st   r0, {DMA_TO_A}(r0)         ; X block 0 into A slot 0\n")
    w(f"        ldi  r1, {b}\n")
    w(f"        add  r3, r3, r1\n")
    for _ in range(-(-b // 6) + pad):
        w(nop)
    w(f"        st   r7, {DMA_ROWS}(r0)        ; N rows from now on\n")
    const(2, lay.w_main)
    w(f"        st   r2, {DMA_MAIN}(r0)\n")
    w(f"        st   r0, {DMA_TO_W}(r0)         ; W tile 0 into slot 0\n")
    w(f"        add  r2, r2, r7\n")
    w(f"        ldi  r4, {s0}\n")
    w(f"        ldi  r5, {MX_MATMUL}             ; the first pass writes C, the rest add to it\n")
    w(f"        ldi  r6, {lay.kt1}\n")
    for _ in range(pad):
        w(nop)
    # Layer 1.
    w("layer1:\n")
    for nb in range(lay.nt1):
        slot = nb % 2
        tile(nb, slot, 1 - slot, nb * b)
        if nb == 0:
            # Prefetch the next X block into the other slot. The W DMA just
            # issued must finish first, and the next one waits for this one.
            w(f"        ldi  r1, {b}\n")
            w(f"        st   r1, {DMA_ROWS}(r0)\n")
            w(f"        st   r3, {DMA_MAIN}(r0)\n")
            w(f"        add  r3, r3, r1\n")
            w(f"        ldi  r1, {s0 + s1}\n")
            w(f"        sub  r1, r1, r4\n")
            w(f"        st   r1, {DMA_TO_A}(r0)         ; next X block into the other slot\n")
            for _ in range(-(-(b - 6) // 6) + pad):
                w(nop)
            w(f"        st   r7, {DMA_ROWS}(r0)\n")
    w(f"        ldi  r1, {s0 + s1}\n")
    w(f"        sub  r4, r1, r4          ; switch X slots\n")
    w(f"        ldi  r5, {MX_ACC}\n")
    w(f"        ldi  r1, 1\n")
    w(f"        sub  r6, r6, r1\n")
    w(f"        bnz  r6, layer1\n")
    # The hidden layer: requantise, ReLU, into A.
    const(1, int(d["scale1"]), 6)
    w(f"        st   r1, {MX_SCALE}(r0)\n")
    w(f"        ldi  r1, {int(d['shift1'])}\n")
    w(f"        st   r1, {MX_SHIFT}(r0)\n")
    w(f"        ldi  r1, {mx.RELU}\n")
    w(f"        st   r1, {MX_ACT}(r0)\n")
    for nb in range(lay.nt1):
        w(f"        ldi  r1, {lay.h_a + nb * b}\n")
        w(f"        st   r1, {MX_DST}(r0)\n")
        w(f"        ldi  r1, {nb * b}\n")
        w(f"        st   r1, {MX_POP}(r0)         ; POP C block {nb}\n")
        if nb < lay.nt1 - 1:
            for _ in range(-(-(b - 24) // 6)):
                w(nop)
    # Layer 2: the hidden layer is already laid out block by block in A.
    w(f"        ldi  r4, {lay.h_a}\n")
    w(f"        ldi  r5, {MX_MATMUL}\n")
    w(f"        ldi  r6, {lay.kt2}\n")
    w("layer2:\n")
    first = lay.kt1 * lay.nt1
    for nb in range(lay.nt2):
        slot = (first + nb) % 2
        tile(nb, slot, 1 - slot, nb * b)
    w(f"        ldi  r1, {b}\n")
    w(f"        add  r4, r4, r1\n")
    w(f"        ldi  r5, {MX_ACC}\n")
    w(f"        ldi  r1, 1\n")
    w(f"        sub  r6, r6, r1\n")
    w(f"        bnz  r6, layer2\n")
    const(1, int(d["scale2"]), 6)
    w(f"        st   r1, {MX_SCALE}(r0)\n")
    w(f"        ldi  r1, {int(d['shift2'])}\n")
    w(f"        st   r1, {MX_SHIFT}(r0)\n")
    w(f"        st   r0, {MX_ACT}(r0)\n")
    for nb in range(lay.nt2):
        w(f"        ldi  r1, {lay.y_a + nb * b}\n")
        w(f"        st   r1, {MX_DST}(r0)\n")
        w(f"        ldi  r1, {nb * b}\n")
        w(f"        st   r1, {MX_POP}(r0)         ; POP C block {nb}\n")
        for _ in range(-(-(b - 18) // 6)):
            w(nop)
    # The logits out to main memory.
    w(f"        ldi  r1, {lay.nt2 * b}\n")
    w(f"        st   r1, {DMA_ROWS}(r0)\n")
    const(2, lay.out_main)
    w(f"        st   r2, {DMA_MAIN}(r0)\n")
    w(f"        ldi  r1, {lay.y_a}\n")
    w(f"        st   r1, {DMA_FROM_A}(r0)         ; the logits out\n")
    w("        halt\n")
    return "".join(out)


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        # python3 golden.py program.s: the cycle count of a program on an
        # empty main memory, and its MXU and DMA instructions.
        r = run(assemble(Path(sys.argv[1]).read_text()))
        for e in r.events:
            print(f"edge {e[0]:6d}  {e[1]:10s} {e[2]}")
        for h in r.hazards:
            print("HAZARD", h)
        print(f"{r.instructions} instructions; halted after edge {r.cycles}")
    else:
        d = load_mlp()
        lay = MlpLayout()
        x = d["x"][:lay.b]
        r = run(assemble(mlp_program(lay, d)), lay.main_image(x, d))
        print(f"{r.instructions} instructions, {len(r.events)} MXU and DMA instructions, "
              f"halted after edge {r.cycles}; hazards: {len(r.hazards)}")
        got = lay.logits(r.main)
        print("logits match NumPy:", (got == mlp_numpy(x, d)).all(),
              f"; {(got.argmax(1) == d['y'][:lay.b]).sum()}/{lay.b} correct")
