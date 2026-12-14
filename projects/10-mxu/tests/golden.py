# SPDX-License-Identifier: Apache-2.0
"""Golden models for module 10: the MXU.

  - requant() and act(): what POP does to each 32-bit sum.
  - Isa: encoding the four instructions.
  - Mxu: what a program does to the buffers, one instruction at a time.
  - schedule(): the timing contract. For each instruction it finds the
    earliest edge it may issue on, from the latency table below, and the edge
    on which the whole program is finished. The RTL must match it exactly.

The latency table. An instruction issues on edge p (instr_valid is 1 before
that edge). N is the array's size.

  LOAD_W wa        reads W[wa+N-1] down to W[wa] on edges p+1 .. p+N
                   (the weight unit is busy for N edges)
  MATMUL aa ca m   reads A[aa+i] on edge p+1+i, writes C[ca+i] on edge
                   p+2N+1+i (the stream unit is busy for m edges)
  ACC    aa ca m   the same, and also reads C[ca+i] on edge p+2N+i
  POP    ca aa m   reads C[ca+j] on edge p+1+j, writes A[aa+j] on edge p+4+j
                   (the stream unit is busy for m edges)

and the rules a program must keep:
  1. at most one instruction per edge, in program order;
  2. an instruction waits for its unit (LOAD_W: weight unit; others: stream);
  3. MATMUL/ACC waits N edges after the last LOAD_W (the shadow weights are
     complete);
  4. LOAD_W waits 2N-2 edges after the last MATMUL/ACC (that one's swap has
     reached every PE before the shadow weights start to change);
  5. a read of a row comes at least one edge after the last write to it, and
     a write comes no earlier than the last read of it and after the last
     write to it.
"""
import math

import numpy as np

# --- arithmetic ----------------------------------------------------------------


def wrap(value: int, bits: int) -> int:
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


def sat8(value: int) -> int:
    return max(-128, min(127, value))


def requant(acc: int, scale: int, shift: int) -> int:
    """acc * scale, shifted right by `shift` rounding half up, saturated to INT8."""
    t = acc * scale
    if shift:
        t = (t + (1 << (shift - 1))) >> shift  # Python's >> is arithmetic
    return sat8(t)


# The activations work on INT8 values with 4 fraction bits: q stands for q/16.
FRAC = 4
NONE, RELU, GELU, SILU = 0, 1, 2, 3


def _gelu(x):
    return 0.5 * x * (1 + math.erf(x / math.sqrt(2)))


def _silu(x):
    return x / (1 + math.exp(-x))


def act_table(kind: int):
    """The 256 outputs of activation `kind`, for q = -128 .. 127."""
    out = []
    for q in range(-128, 128):
        if kind == NONE:
            y = q
        elif kind == RELU:
            y = max(q, 0)
        else:
            f = _gelu if kind == GELU else _silu
            y = sat8(math.floor(f(q / 2**FRAC) * 2**FRAC + 0.5))
        out.append(y)
    return out


TABLES = [act_table(k) for k in range(4)]


def act(kind: int, q: int) -> int:
    return TABLES[kind][q + 128]


# --- the double-buffered PE and array --------------------------------------------

class PeDb:
    """pe_db, one rising edge at a time (registers start at 0 here)."""

    def __init__(self):
        self.shadow = self.active = self.a = self.f = self.p = 0

    def step(self, w_load, w_in, a_in, f_in, p_in):
        w = self.shadow if f_in else self.active
        self.p = wrap(p_in + a_in * w, 32)
        self.a, self.f = a_in, f_in
        if f_in:
            self.active = self.shadow
        if w_load:
            self.shadow = w_in


class DbStream:
    """array_db from its ports. Assumes the rule: no w_load until 2N-2 edges
    after an x_swap."""

    def __init__(self, n):
        self.n, self.lat = n, 2 * n - 1
        self.shadow = [[0] * n for _ in range(n)]
        self.active = None
        self.pending, self.edge = {}, 0

    def step(self, w_load, w_row, x_valid, x_swap, x):
        if x_valid:
            if x_swap:
                self.active = np.array(self.shadow, dtype=np.int64)
            y = np.asarray([x], dtype=np.int64) @ self.active
            self.pending[self.edge + self.lat] = [wrap(int(v), 32) for v in y[0]]
        if w_load:
            self.shadow = [list(w_row)] + self.shadow[:-1]
        self.edge += 1
        y = self.pending.pop(self.edge, None)
        return y is not None, y


# --- the instruction set -------------------------------------------------------

OP_NOP, OP_LOAD_W, OP_MATMUL, OP_ACC, OP_POP = 0, 1, 2, 3, 4
NAMES = {OP_LOAD_W: "LOAD_W", OP_MATMUL: "MATMUL", OP_ACC: "ACC", OP_POP: "POP"}


def encode(op, a1=0, a2=0, m=0, shift=0, kind=0, scale=0):
    """A 64-bit instruction:
         [3:0] op   [15:8] a1   [23:16] a2   [31:24] m (rows, 1..255)
         POP only: [36:32] shift   [39:38] activation   [55:40] scale
    """
    assert 0 <= a1 < 256 and 0 <= a2 < 256 and 0 <= m < 256
    assert 0 <= shift < 32 and 0 <= kind < 4 and 0 <= scale < 65536
    return op | a1 << 8 | a2 << 16 | m << 24 | shift << 32 | kind << 38 | scale << 40


def load_w(wa):
    return (OP_LOAD_W, wa, 0, 0, 0, 0, 0)


def matmul(aa, ca, m, accumulate=False):
    return (OP_ACC if accumulate else OP_MATMUL, aa, ca, m, 0, 0, 0)


def pop(ca, aa, m, scale=1, shift=0, kind=NONE):
    return (OP_POP, ca, aa, m, shift, kind, scale)


# --- what a program does -------------------------------------------------------

class Mxu:
    def __init__(self, n, wd, ad, cd):
        self.n = n
        self.W = np.zeros((wd, n), dtype=np.int64)
        self.A = np.zeros((ad, n), dtype=np.int64)
        self.C = np.zeros((cd, n), dtype=np.int64)
        self.weights = None

    def run(self, program):
        for ins in program:
            self.step(ins)

    def step(self, ins):
        op, a1, a2, m, shift, kind, scale = ins
        n = self.n
        if op == OP_LOAD_W:
            self.shadow = self.W[a1:a1 + n].copy()
        elif op in (OP_MATMUL, OP_ACC):
            self.weights = self.shadow
            y = self.A[a1:a1 + m] @ self.weights
            if op == OP_ACC:
                y = y + self.C[a2:a2 + m]
            self.C[a2:a2 + m] = np.vectorize(lambda v: wrap(int(v), 32))(y)
        elif op == OP_POP:
            for j in range(m):
                self.A[a2 + j] = [act(kind, requant(int(v), scale, shift))
                                  for v in self.C[a1 + j]]


# --- when it happens -----------------------------------------------------------

def accesses(ins, p, n):
    """(reads, writes): lists of (memory, row, edge) for an instruction
    issued on edge p."""
    op, a1, a2, m = ins[:4]
    reads, writes = [], []
    if op == OP_LOAD_W:
        reads = [("W", a1 + n - 1 - j, p + 1 + j) for j in range(n)]
    elif op in (OP_MATMUL, OP_ACC):
        reads = [("A", a1 + i, p + 1 + i) for i in range(m)]
        if op == OP_ACC:
            reads += [("C", a2 + i, p + 2 * n + i) for i in range(m)]
        writes = [("C", a2 + i, p + 2 * n + 1 + i) for i in range(m)]
    elif op == OP_POP:
        reads = [("C", a1 + j, p + 1 + j) for j in range(m)]
        writes = [("A", a2 + j, p + 4 + j) for j in range(m)]
    return reads, writes


def busy_edges(ins, n):
    """How many edges the instruction keeps its unit busy."""
    return n if ins[0] == OP_LOAD_W else ins[3]


def schedule(program, n):
    """The earliest legal issue edge of every instruction, counting the first
    one's as edge 0, and the last edge on which anything is written (or a
    weight shifted): the program is finished after it."""
    edges = []
    last_write, last_read = {}, {}
    unit_free = {"w": 0, "s": 0}
    last_issue = -1
    last_load = last_mm = None
    end = 0
    for ins in program:
        op = ins[0]
        unit = "w" if op == OP_LOAD_W else "s"
        p = max(last_issue + 1, unit_free[unit])
        if op in (OP_MATMUL, OP_ACC) and last_load is not None:
            p = max(p, last_load + n)
        if op == OP_LOAD_W and last_mm is not None:
            p = max(p, last_mm + 2 * n - 2)
        reads, writes = accesses(ins, 0, n)
        for mem, row, off in reads:
            if (mem, row) in last_write:
                p = max(p, last_write[mem, row] + 1 - off)
        for mem, row, off in writes:
            if (mem, row) in last_read:
                p = max(p, last_read[mem, row] - off)
            if (mem, row) in last_write:
                p = max(p, last_write[mem, row] + 1 - off)
        reads, writes = accesses(ins, p, n)
        for mem, row, e in reads:
            last_read[mem, row] = max(last_read.get((mem, row), -1), e)
        for mem, row, e in writes:
            last_write[mem, row] = e
            end = max(end, e)
        if op == OP_LOAD_W:
            last_load = p
            end = max(end, p + n + 1)  # the last weight shift
        if op in (OP_MATMUL, OP_ACC):
            last_mm = p
        unit_free[unit] = p + busy_edges(ins, n)
        last_issue = p
        edges.append(p)
    return edges, end


def tiled_program(n, m, k, cols):
    """Y = X W for X (m x k) and W (k x cols), both multiples of n, with
    X stored block-column by block-column in A (block kb at rows kb*m),
    W tile (kb, nb) at W rows (kb*(cols/n) + nb)*n, and Y block nb summed in
    C rows nb*m. Returns the instructions without any POP."""
    kt, nt = k // n, cols // n
    prog = []
    for nb in range(nt):
        for kb in range(kt):
            prog.append(load_w((kb * nt + nb) * n))
            prog.append(matmul(kb * m, nb * m, m, accumulate=kb > 0))
    return prog


def layout(X, W, n):
    """X and W laid out in A and W as tiled_program expects."""
    m, k = X.shape
    cols = W.shape[1]
    kt, nt = k // n, cols // n
    A = np.concatenate([X[:, kb * n:(kb + 1) * n] for kb in range(kt)])
    Wb = np.concatenate([W[kb * n:(kb + 1) * n, nb * n:(nb + 1) * n]
                         for kb in range(kt) for nb in range(nt)])
    return A, Wb


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    n = 8
    X = rng.integers(-128, 128, (32, 32))
    W = rng.integers(-128, 128, (32, 32))
    prog = tiled_program(n, 32, 32, 32) + [pop(nb * 32, nb * 32, 32, 1, 12, RELU) for nb in range(4)]
    edges, end = schedule(prog, n)
    for p, ins in zip(edges, prog):
        print(f"edge {p:4d}  {NAMES[ins[0]]:7s} {ins[1:4]}")
    print(f"finished after edge {end}")
