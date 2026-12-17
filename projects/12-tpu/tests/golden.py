# SPDX-License-Identifier: Apache-2.0
"""Golden model for module 12: the TPU core.

The core has no CPU. A sequencer reads a list of timed instructions and
issues each one on the edge its `wait` field names. The instructions go to
these units, which all run at once:

  MXU 0 .. M-1   module 10's MXU, unchanged: LOAD_W, MATMUL, ACC, POP
  DMA            moves rows between main memory and the chip
  MOVE           moves rows inside the chip, optionally transposing N rows
  VPU            the vector unit: ADD, LUT, LOADT, NORM, SOFTMAX

and three kinds of on-chip memory, every row N lanes of INT8:

  VMEM            VD rows, shared: the vector unit works here
  W[k], A[k]      MXU k's weight and activation buffers (C[k] holds INT32)

Everything below is cycle-accurate. Machine holds the timing rules; run()
executes a program and reports what it did, on which edges, and any rule a
program broke. Machine.earliest() is what a scheduler uses to place an
instruction on the first edge the rules allow.

An instruction word is 128 bits:

  [15:0]   wait   issue this many edges after the instruction before
                  (the first one: after reset). 0 counts as 1.
  [19:16]  unit   0 END, 1 MXU, 2 DMA, 3 MOVE, 4 VPU, 5 NOP (does nothing)

  MXU    [23:20] k            [127:64] module 10's 64-bit instruction
  DMA    [23:20] k (15: every MXU)  [27:24] space (0 VMEM, 1 W, 2 A)
         [28] 0 load (main -> chip), 1 store (chip -> main)
         [63:32] main row   [79:64] chip row   [95:80] rows
  MOVE   [23:20] source k   [27:24] source space (0 VMEM, 2 A)
         [31:28] dest space (0 VMEM, 1 W, 2 A)   [35:32] dest k (15: every MXU)
         [36] transpose: move exactly N rows, row k of the result is lane k
              of each source row
         [63:48] source row   [79:64] dest row   [95:80] rows
  VPU    [23:20] op   [39:24] dst   [55:40] a   [71:56] b   [87:72] count
         NORM, SOFTMAX: [95:88] nt   [111:96] stride   [116:112] k (NORM)
         ADD: [103:88] alpha   [119:104] beta   [124:120] shift

Timing, for an instruction issued on edge g (R = rows or count):

  MXU      module 10's table
  DMA      load: main row + j is asked for on g+1+j, written on g+1+j+LAT;
           free on g+R. store: chip row read on g+1+j, main written on
           g+2+j; free on g+R+1
  MOVE     row j read on g+1+j, written on g+2+j; free on g+R.
           transpose: rows read on g+1+j, written on g+N+3+j; free on g+2N+1
  VPU      ADD, LUT: row r read on g+1+r, written on g+5+r; free on g+R+4.
           LOADT: row r read on g+1+r; free on g+256/N+1.
           NORM, SOFTMAX: group q starts on S = g + q*L and its row t is
             NORM     read on S+1+t and S+nt+56+t, written on S+nt+60+t;
                      L = 2nt+59
             SOFTMAX  read on S+1+t, S+nt+2+t and S+2nt+35+t, written on
                      S+2nt+39+t; L = 3nt+38
           free on g + count*L

A unit that gets an instruction before it is free drops it and sets err.
Nothing else is checked by the hardware. The rules a program must keep
(Machine.problems): a row is read only after something wrote it, never on
or before the edge of a write that comes earlier in the program; it is
written only after the reads and writes before it in the program; each
MXU's host write port and host read port take one row an edge; and module
10's two rules on LOAD_W and MATMUL.

The vector unit's operations (rows of VMEM; r < count):

  ADD      dst[r] = sat8((a[r]*alpha + b[r]*beta + 2^(shift-1)) >> shift)
  LUT      dst[r] = table[a[r] & 0xFF], lane by lane
  LOADT    table[r*N + i] = a[r][i], for the 256/N rows from a
  NORM     LayerNorm without its weights, for count groups. Group q is the
           nt rows a + t*stride + q. With d = nt*N values x in it:
             s1 = sum x, s2 = sum x^2, r = isqrt(d*s2 - s1^2)
             inv = 2^30 // r (0 if r is 0)
             y = sat8((2^k * (d*x - s1) * inv + 2^29) >> 30)
           which is round(2^k * (x - mean) / std).
  SOFTMAX  for count groups, the same rows. Lane i of row t is key t*N + i,
           and is masked if that is more than q + b (causal attention).
           With l the INT8 logits (1/16 units) of the unmasked keys:
             m = max l, e = EXP[m - l], s = sum e, inv = (127 << 24) // s
             p = (e*inv + 2^23) >> 24        0 .. 127, masked keys 0
           EXP[j] = round(2^15 * exp(-j/16)).
"""
import importlib.util
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def _load(name, path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


mx = _load("mxu_golden", ROOT / "projects/10-mxu/tests/golden.py")

END, MXU, DMA, MOVE, VPU, NOP = range(6)
UNIT_NAMES = ["END", "MXU", "DMA", "MOVE", "VPU", "NOP"]
VMEM, W, A = 0, 1, 2
SPACE_NAMES = {VMEM: "VMEM", W: "W", A: "A"}
ALL = 15
ADD, LUT, LOADT, NORM, SOFTMAX = 1, 2, 3, 4, 5
VPU_NAMES = {ADD: "ADD", LUT: "LUT", LOADT: "LOADT", NORM: "NORM", SOFTMAX: "SOFTMAX"}

# The vector unit's two sequential helpers, one result bit per edge.
ISQRT_STEPS = 20   # isqrt of a value below 2^40
DIV_STEPS = 31     # a dividend below 2^31
# A row is written VPU_PIPE edges after its data is here, the edge after it
# is read: one edge in the register at the unit's input, two in the write
# pipeline.
VPU_PIPE = 3
# Where a group's later passes start, counted from S + nt (NORM's second
# pass, SOFTMAX's second) or S + 2nt (SOFTMAX's third), S being the edge
# the group starts on. Each waits for what the pass before it works out.
# The register at the unit's input delays a pass's sums and the next pass's
# data alike, so it moves none of these.
SOFT_P2 = 2              # the last row's max: registered, then added in
NORM_GAP = (2            # the last row's sums: registered, then added in
            + 1          # d*s2 - s1^2 registered
            + 1 + ISQRT_STEPS
            + 1 + DIV_STEPS
            + 1          # inv registered in each lane
            - 1)         # inv is needed an edge after the row's data   # 56
SOFT_GAP = (SOFT_P2 - 1 + 2   # the sum of the second pass
            + 1 + DIV_STEPS
            + 1                # inv registered in each lane
            - 1)                                                        # 35

EXP = [round(2 ** 15 * math.exp(-j / 16)) for j in range(256)]


# --- the instruction word -----------------------------------------------------

FIELDS = {
    "wait": (0, 16), "unit": (16, 4),
    MXU: {"k": (20, 4), "mx": (64, 64)},
    DMA: {"k": (20, 4), "space": (24, 4), "store": (28, 1), "main": (32, 32),
          "row": (64, 16), "rows": (80, 16)},
    MOVE: {"sk": (20, 4), "src": (24, 4), "dst": (28, 4), "dk": (32, 4), "tr": (36, 1),
           "srow": (48, 16), "drow": (64, 16), "rows": (80, 16)},
    VPU: {"op": (20, 4), "dst": (24, 16), "a": (40, 16), "b": (56, 16), "count": (72, 16),
          "nt": (88, 8), "stride": (96, 16), "k": (112, 5),
          "alpha": (88, 16), "beta": (104, 16), "shift": (120, 5)},
    END: {},
    NOP: {},
}


def encode(ins: dict) -> int:
    unit = ins["unit"]
    word = 0
    for name, (lo, width) in [("wait", FIELDS["wait"]), ("unit", FIELDS["unit"])] + list(FIELDS[unit].items()):
        v = ins.get(name, 0)
        if name == "wait":
            v = ins.get("wait", 1)
        assert 0 <= v < (1 << width), f"{name} = {v} does not fit in {width} bits"
        word |= v << lo
    return word


def decode(word: int) -> dict:
    unit = (word >> 16) & 0xF
    ins = {"wait": word & 0xFFFF, "unit": unit}
    for name, (lo, width) in FIELDS.get(unit, {}).items():
        ins[name] = (word >> lo) & ((1 << width) - 1)
    if unit == MXU:
        m = ins["mx"]
        ins.update(op=m & 0xF, a1=(m >> 8) & 0xFF, a2=(m >> 16) & 0xFF, m=(m >> 24) & 0xFF,
                   shift=(m >> 32) & 0x1F, kind=(m >> 38) & 3, scale=(m >> 40) & 0xFFFF)
    return ins


# Builders. Every one returns a dict; encode() turns it into a word.
def mxu_ins(k, op, a1=0, a2=0, m=0, shift=0, kind=0, scale=0, wait=1):
    word = mx.encode(op, a1, a2, m, shift, kind, scale)
    return decode(encode({"unit": MXU, "k": k, "mx": word, "wait": wait}))


def load_w(k, row, wait=1):
    return mxu_ins(k, mx.OP_LOAD_W, row, wait=wait)


def matmul(k, arow, crow, rows, acc=False, wait=1):
    return mxu_ins(k, mx.OP_ACC if acc else mx.OP_MATMUL, arow, crow, rows, wait=wait)


def pop(k, crow, arow, rows, scale, shift, kind=0, wait=1):
    return mxu_ins(k, mx.OP_POP, crow, arow, rows, shift, kind, scale, wait=wait)


def dma_load(main, space, row, rows, k=0, wait=1):
    return {"unit": DMA, "k": k, "space": space, "store": 0, "main": main, "row": row,
            "rows": rows, "wait": wait}


def dma_store(space, row, main, rows, k=0, wait=1):
    return {"unit": DMA, "k": k, "space": space, "store": 1, "main": main, "row": row,
            "rows": rows, "wait": wait}


def move(src, srow, dst, drow, rows, sk=0, dk=0, transpose=False, wait=1):
    return {"unit": MOVE, "src": src, "sk": sk, "srow": srow, "dst": dst, "dk": dk,
            "drow": drow, "rows": rows, "tr": int(transpose), "wait": wait}


def vpu(op, dst=0, a=0, b=0, count=0, wait=1, **kw):
    return dict({"unit": VPU, "op": op, "dst": dst, "a": a, "b": b, "count": count,
                 "wait": wait}, **kw)


def end(wait=1):
    return {"unit": END, "wait": wait}


def nop(wait=1):
    return {"unit": NOP, "wait": wait}


def name(ins):
    u = ins["unit"]
    if u == MXU:
        return f"{mx.NAMES.get(ins['op'], '?')}[{ins['k']}]"
    if u == VPU:
        return VPU_NAMES.get(ins["op"], "VPU?")
    if u == DMA:
        return "STORE" if ins["store"] else "LOAD"
    return UNIT_NAMES[u]


# --- integer helpers ----------------------------------------------------------

def sat8(v):
    return np.clip(v, -128, 127)


def requant(acc, scale, shift):
    t = np.asarray(acc, dtype=np.int64) * scale
    if shift:
        t = (t + (1 << (shift - 1))) >> shift
    return sat8(t)


def wrap32(v):
    v = np.asarray(v, dtype=np.int64) & 0xFFFFFFFF
    return np.where(v >= 1 << 31, v - (1 << 32), v)


def isqrt(v):
    return np.array([math.isqrt(int(a)) for a in np.ravel(v)], dtype=np.int64).reshape(np.shape(v))


def vpu_add(a, b, alpha, beta, shift):
    t = np.asarray(a, np.int64) * alpha + np.asarray(b, np.int64) * beta
    if shift:
        t = (t + (1 << (shift - 1))) >> shift
    return sat8(t)


def vpu_norm(x, k):
    """x: groups x d INT8. NORM's arithmetic, group by group."""
    x = np.asarray(x, np.int64)
    d = x.shape[1]
    s1 = x.sum(1, keepdims=True)
    s2 = (x * x).sum(1, keepdims=True)
    r = isqrt(d * s2 - s1 * s1)
    inv = np.where(r > 0, (1 << 30) // np.maximum(r, 1), 0)
    return sat8((((d * x - s1) << k) * inv + (1 << 29)) >> 30)


def vpu_softmax(l, first_q):
    """l: groups x keys INT8 logits. Group q may see keys <= first_q + q."""
    l = np.asarray(l, np.int64)
    g, n = l.shape
    mask = np.arange(n)[None, :] > (first_q + np.arange(g))[:, None]
    m = np.where(mask, -1000, l).max(1, keepdims=True)
    e = np.where(mask, 0, np.asarray(EXP, np.int64)[np.clip(m - l, 0, 255)])
    s = e.sum(1, keepdims=True)
    inv = np.where(s > 0, (127 << 24) // np.maximum(s, 1), 0)
    return (e * inv + (1 << 23)) >> 24


# --- the machine --------------------------------------------------------------

@dataclass
class Config:
    n: int = 8        # lanes per row, and the MXUs' array size
    m: int = 4        # MXUs
    wd: int = 32      # rows of each MXU's W, A and C
    ad: int = 256
    cd: int = 256
    vd: int = 65536   # rows of VMEM
    lat: int = 1      # main memory: a read asked for on edge e arrives on edge e + lat
    main_rows: int = 1 << 20


NEVER = -(1 << 62)


class Machine:
    """The timing state: which edge each unit is free from, and, for every
    row of every memory, the last edge it was written and read."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        c = cfg
        self.depth = {"V": c.vd, "T": 256 // c.n, "M": c.main_rows}
        for k in range(c.m):
            self.depth.update({f"W{k}": c.wd, f"A{k}": c.ad, f"C{k}": c.cd})
        self.lw = {k: np.full(d, NEVER, np.int64) for k, d in self.depth.items()}
        self.lr = {k: np.full(d, -1, np.int64) for k, d in self.depth.items()}
        self.free = {}
        self.last_load = {}
        self.last_mm = {}
        self.ports = {}  # ("wr"|"rd", k) -> np.bool_ array over edges
        self.end = 0

    # -- what an instruction touches, relative to its issue edge --------------
    def unit_of(self, ins):
        u = ins["unit"]
        if u == MXU:
            return f"{'w' if ins['op'] == mx.OP_LOAD_W else 's'}{ins['k']}"
        return UNIT_NAMES[u]

    def busy(self, ins):
        c, u = self.cfg, ins["unit"]
        if u == MXU:
            return c.n if ins["op"] == mx.OP_LOAD_W else ins["m"]
        if u == DMA:
            return ins["rows"] + (1 if ins["store"] and ins["rows"] else 0)
        if u == MOVE:
            return 2 * c.n + 1 if ins["tr"] else ins["rows"]
        if u == VPU:
            op, cnt = ins["op"], ins["count"]
            if op in (ADD, LUT):
                return cnt + 1 + VPU_PIPE if cnt else 0
            if op == LOADT:
                return 256 // c.n + 1
            if op == NORM:
                return cnt * (2 * ins["nt"] + NORM_GAP + VPU_PIPE)
            if op == SOFTMAX:
                return cnt * (3 * ins["nt"] + SOFT_GAP + VPU_PIPE)
        return 0

    def _ks(self, k):
        return range(self.cfg.m) if k == ALL else [k]

    def accesses(self, ins):
        """[(memory, rows, offsets, is_write, port)]: rows are touched on edges
        issue + offsets. port is ("wr", k) or ("rd", k) for an MXU's host port."""
        c, u = self.cfg, ins["unit"]
        n = c.n
        out = []
        if u == MXU:
            k, op, a1, a2, m = ins["k"], ins["op"], ins["a1"], ins["a2"], ins["m"]
            j = np.arange(m)
            if op == mx.OP_LOAD_W:
                jj = np.arange(n)
                out.append((f"W{k}", a1 + n - 1 - jj, 1 + jj, False, None))
            elif op in (mx.OP_MATMUL, mx.OP_ACC):
                out.append((f"A{k}", a1 + j, 1 + j, False, None))
                if op == mx.OP_ACC:
                    out.append((f"C{k}", a2 + j, 2 * n + j, False, None))
                out.append((f"C{k}", a2 + j, 2 * n + 1 + j, True, None))
            elif op == mx.OP_POP:
                out.append((f"C{k}", a1 + j, 1 + j, False, None))
                out.append((f"A{k}", a2 + j, 4 + j, True, None))
        elif u == DMA:
            j = np.arange(ins["rows"])
            if ins["store"]:
                out += self._chip(ins["space"], ins["k"], ins["row"] + j, 1 + j, False)
                out.append(("M", ins["main"] + j, 2 + j, True, None))
            else:
                out.append(("M", ins["main"] + j, 1 + j, False, None))
                out += self._chip(ins["space"], ins["k"], ins["row"] + j, 1 + j + c.lat, True)
        elif u == MOVE:
            if ins["tr"]:
                j = np.arange(n)
                out += self._chip(ins["src"], ins["sk"], ins["srow"] + j, 1 + j, False)
                out += self._chip(ins["dst"], ins["dk"], ins["drow"] + j, n + 3 + j, True)
            else:
                j = np.arange(ins["rows"])
                out += self._chip(ins["src"], ins["sk"], ins["srow"] + j, 1 + j, False)
                out += self._chip(ins["dst"], ins["dk"], ins["drow"] + j, 2 + j, True)
        elif u == VPU:
            op, cnt = ins["op"], ins["count"]
            r = np.arange(cnt)
            if op in (ADD, LUT):
                out.append(("V", ins["a"] + r, 1 + r, False, None))
                if op == ADD:
                    out.append(("V", ins["b"] + r, 1 + r, False, None))
                elif cnt:
                    t = np.arange(256 // n)
                    out.append(("T", t, np.full(len(t), 2), False, None))
                    out.append(("T", t, np.full(len(t), cnt + 1), False, None))
                out.append(("V", ins["dst"] + r, 2 + VPU_PIPE + r, True, None))
            elif op == LOADT:
                t = np.arange(256 // n)
                out.append(("V", ins["a"] + t, 1 + t, False, None))
                out.append(("T", t, 2 + t, True, None))
            elif op in (NORM, SOFTMAX):
                nt, st = ins["nt"], ins["stride"]
                q, t = np.meshgrid(np.arange(cnt), np.arange(nt), indexing="ij")
                q, t = q.ravel(), t.ravel()
                rows_a = ins["a"] + t * st + q
                rows_d = ins["dst"] + t * st + q
                if op == NORM:
                    s = q * (2 * nt + NORM_GAP + VPU_PIPE)
                    passes = [1, nt + NORM_GAP]
                    wr = nt + NORM_GAP + 1 + VPU_PIPE
                else:
                    s = q * (3 * nt + SOFT_GAP + VPU_PIPE)
                    passes = [1, nt + SOFT_P2, 2 * nt + SOFT_GAP]
                    wr = 2 * nt + SOFT_GAP + 1 + VPU_PIPE
                for p in passes:
                    out.append(("V", rows_a, s + p + t, False, None))
                out.append(("V", rows_d, s + wr + t, True, None))
        # Every buffer's addresses wrap at its depth, as in the RTL.
        return [(mem, np.asarray(rows, np.int64) % self.depth[mem], np.asarray(offs, np.int64),
                 wr, port) for mem, rows, offs, wr, port in out]

    def _chip(self, space, k, rows, offs, write):
        if space == VMEM:
            return [("V", rows, offs, write, None)]
        name = {W: "W", A: "A"}[space]
        assert not (space == W and not write), "nothing reads W through the host port"
        return [(f"{name}{kk}", rows, offs, write, ("wr" if write else "rd", kk))
                for kk in self._ks(k)]

    # -- the rules ---------------------------------------------------------------
    def problems(self, ins, g):
        """What is wrong with issuing ins on edge g, as messages. A message
        starting with "busy" means the hardware drops the instruction."""
        nm = f"{name(ins)} on edge {g}"
        unit = self.unit_of(ins)
        if g < self.free.get(unit, 0):
            return [f"busy: {nm}: its unit is busy until edge {self.free[unit]}"]
        msgs = []
        n = self.cfg.n
        if ins["unit"] == MXU:
            k = ins["k"]
            if ins["op"] in (mx.OP_MATMUL, mx.OP_ACC) and k in self.last_load \
                    and g < self.last_load[k] + n:
                msgs.append(f"{nm}: the LOAD_W on edge {self.last_load[k]} is not complete "
                            f"until edge {self.last_load[k] + n}")
            if ins["op"] == mx.OP_LOAD_W and k in self.last_mm and g < self.last_mm[k] + 2 * n - 2:
                msgs.append(f"{nm}: the switch of the MATMUL on edge {self.last_mm[k]} has not "
                            f"reached every PE until edge {self.last_mm[k] + 2 * n - 2}")
        for mem, rows, offs, wr, port in self.accesses(ins):
            e = g + offs
            lw = self.lw[mem][rows]
            if not wr:
                bad = lw == NEVER
                if bad.any():
                    i = int(np.argmax(bad))
                    msgs.append(f"{nm} reads {mem}[{rows[i]}] on edge {e[i]}, which nothing has written")
                bad = (lw != NEVER) & (e <= lw)
                if bad.any():
                    i = int(np.argmax(bad))
                    msgs.append(f"{nm} reads {mem}[{rows[i]}] on edge {e[i]}, "
                                f"before it is written on edge {lw[i]}")
            else:
                lr = self.lr[mem][rows]
                bad = e < lr
                if bad.any():
                    i = int(np.argmax(bad))
                    msgs.append(f"{nm} writes {mem}[{rows[i]}] on edge {e[i]}, before it is read on edge {lr[i]}")
                bad = e <= lw
                if bad.any():
                    i = int(np.argmax(bad))
                    msgs.append(f"{nm} writes {mem}[{rows[i]}] on edge {e[i]}, not after its write on edge {lw[i]}")
            if port is not None:
                occ = self._port(port, int(e.max()) + 1)
                if occ[e].any():
                    i = int(np.argmax(occ[e]))
                    msgs.append(f"{nm} uses MXU {port[1]}'s host {'write' if port[0] == 'wr' else 'read'} "
                                f"port on edge {e[i]}, which something else uses then")
        return msgs

    def _port(self, port, size):
        occ = self.ports.get(port)
        if occ is None or len(occ) < size:
            new = np.zeros(max(size * 2, 1 << 16), np.bool_)
            if occ is not None:
                new[:len(occ)] = occ
            self.ports[port] = occ = new
        return occ

    def commit(self, ins, g):
        """Record that ins issued on edge g (and was accepted)."""
        n = self.cfg.n
        self.free[self.unit_of(ins)] = g + self.busy(ins)
        if ins["unit"] == MXU:
            if ins["op"] == mx.OP_LOAD_W:
                self.last_load[ins["k"]] = g
                self.end = max(self.end, g + n + 1)
            elif ins["op"] in (mx.OP_MATMUL, mx.OP_ACC):
                self.last_mm[ins["k"]] = g
        for mem, rows, offs, wr, port in self.accesses(ins):
            e = g + offs
            if wr:
                np.maximum.at(self.lw[mem], rows, e)
                if len(e):
                    self.end = max(self.end, int(e.max()))
            else:
                np.maximum.at(self.lr[mem], rows, e)
            if port is not None:
                self._port(port, int(e.max()) + 1)[e] = True

    def earliest(self, ins, lo):
        """The first edge >= lo on which ins breaks no rule."""
        n = self.cfg.n
        g = max(lo, self.free.get(self.unit_of(ins), 0))
        if ins["unit"] == MXU:
            k = ins["k"]
            if ins["op"] in (mx.OP_MATMUL, mx.OP_ACC) and k in self.last_load:
                g = max(g, self.last_load[k] + n)
            if ins["op"] == mx.OP_LOAD_W and k in self.last_mm:
                g = max(g, self.last_mm[k] + 2 * n - 2)
        acc = self.accesses(ins)
        for mem, rows, offs, wr, port in acc:
            if not len(rows):
                continue
            lw = self.lw[mem][rows]
            if not wr:
                if (lw == NEVER).any():
                    i = int(np.argmax(lw == NEVER))
                    raise ValueError(f"{name(ins)} reads {mem}[{rows[i]}], which nothing has written")
                g = max(g, int((lw - offs).max()) + 1)
            else:
                g = max(g, int((self.lr[mem][rows] - offs).max()))
                ok = lw != NEVER
                if ok.any():
                    g = max(g, int((lw[ok] - offs[ok]).max()) + 1)
        ported = [(port, offs) for _, _, offs, _, port in acc if port is not None]
        while ported:
            if not any(self._port(p, g + int(o.max()) + 1)[g + o].any() for p, o in ported):
                break
            g += 1
        return g


# --- running a program --------------------------------------------------------

class Result:
    """What run() found. events: (edge, name) of every accepted instruction;
    dropped: the instructions a busy unit dropped (they set err); hazards:
    every rule the program broke.
    main_log: (edge, row, 'r' or 'w') of every main-memory access, in order."""

    def __init__(self):
        self.events, self.hazards, self.dropped = [], [], []
        self.err = False
        self.cycles = self.halt_edge = 0
        self.main = self.vmem = None
        self.mxus = []
        self.main_log = None
        self.busy = {}


class State:
    """What the memories hold."""

    def __init__(self, cfg: Config, main=None):
        c = cfg
        self.cfg = c
        self.V = np.zeros((c.vd, c.n), np.int64)
        self.W = [np.zeros((c.wd, c.n), np.int64) for _ in range(c.m)]
        self.A = [np.zeros((c.ad, c.n), np.int64) for _ in range(c.m)]
        self.C = [np.zeros((c.cd, c.n), np.int64) for _ in range(c.m)]
        self.shadow = [np.zeros((c.n, c.n), np.int64) for _ in range(c.m)]
        self.weights = [np.zeros((c.n, c.n), np.int64) for _ in range(c.m)]
        self.table = np.zeros(256, np.int64)
        self.M = np.zeros((c.main_rows, c.n), np.int64)
        if main is not None:
            for row, vals in main:
                self.M[row:row + len(vals)] = vals

    def _get(self, space, k, rows):
        c = self.cfg
        if space == VMEM:
            return self.V[rows % c.vd]
        return self.A[k][rows % c.ad]

    def _put(self, space, k, rows, vals):
        c = self.cfg
        if space == VMEM:
            self.V[rows % c.vd] = vals
            return
        ks = range(c.m) if k == ALL else [k]
        for kk in ks:
            if space == W:
                self.W[kk][rows % c.wd] = vals
            else:
                self.A[kk][rows % c.ad] = vals

    def execute(self, ins):
        """What ins does, all at once. Right in issue order whenever a program
        breaks no rule."""
        c = self.cfg
        n = c.n
        u = ins["unit"]
        if u == MXU:
            k, op, a1, a2, m = ins["k"], ins["op"], ins["a1"], ins["a2"], ins["m"]
            j = np.arange(m)
            if op == mx.OP_LOAD_W:
                self.shadow[k] = self.W[k][(a1 + np.arange(n)) % c.wd].copy()
            elif op in (mx.OP_MATMUL, mx.OP_ACC):
                if m:
                    self.weights[k] = self.shadow[k]
                y = self.A[k][(a1 + j) % c.ad] @ self.weights[k]
                if op == mx.OP_ACC:
                    y = y + self.C[k][(a2 + j) % c.cd]
                self.C[k][(a2 + j) % c.cd] = wrap32(y)
            elif op == mx.OP_POP:
                q = requant(self.C[k][(a1 + j) % c.cd], ins["scale"], ins["shift"])
                tab = np.asarray(mx.TABLES[ins["kind"]], np.int64)
                self.A[k][(a2 + j) % c.ad] = tab[q + 128]
        elif u == DMA:
            j = np.arange(ins["rows"])
            if ins["store"]:
                self.M[ins["main"] + j] = self._get(ins["space"], ins["k"], ins["row"] + j)
            else:
                self._put(ins["space"], ins["k"], ins["row"] + j, self.M[ins["main"] + j])
        elif u == MOVE:
            if ins["tr"]:
                j = np.arange(n)
                blk = self._get(ins["src"], ins["sk"], ins["srow"] + j)
                self._put(ins["dst"], ins["dk"], ins["drow"] + j, blk.T.copy())
            else:
                j = np.arange(ins["rows"])
                self._put(ins["dst"], ins["dk"], ins["drow"] + j,
                          self._get(ins["src"], ins["sk"], ins["srow"] + j).copy())
        elif u == VPU:
            op, cnt, vd = ins["op"], ins["count"], c.vd
            r = np.arange(cnt)
            if op == ADD:
                self.V[(ins["dst"] + r) % vd] = vpu_add(self.V[(ins["a"] + r) % vd], self.V[(ins["b"] + r) % vd],
                                                        ins["alpha"], ins["beta"], ins["shift"])
            elif op == LUT:
                self.V[(ins["dst"] + r) % vd] = self.table[self.V[(ins["a"] + r) % vd] & 0xFF]
            elif op == LOADT:
                t = np.arange(256 // n)
                self.table = self.V[(ins["a"] + t) % vd].reshape(-1).copy()
            elif op in (NORM, SOFTMAX):
                nt, st = ins["nt"], ins["stride"]
                rows = (np.arange(cnt)[:, None] + np.arange(nt)[None, :] * st)   # group x tile
                x = self.V[(ins["a"] + rows) % vd].reshape(cnt, nt * n)
                y = vpu_norm(x, ins["k"]) if op == NORM else vpu_softmax(x, ins["b"])
                self.V[(ins["dst"] + rows) % vd] = y.reshape(cnt, nt, n)


def issue_edges(words):
    """The edge each instruction issues on, up to and including END."""
    edges, e = [], 0
    for w in words:
        e += max(w & 0xFFFF, 1)
        edges.append(e)
        if (w >> 16) & 0xF == END:
            return edges
    raise ValueError("the program has no END")


def run(words, main=None, cfg=None, busy_trace=False):
    """Run a program (a list of 128-bit words). main: [(row, rows x N array)].
    Returns a Result."""
    cfg = cfg or Config()
    res = Result()
    mach = Machine(cfg)
    st = State(cfg, main)
    for row, vals in main or []:
        mach.lw["M"][row:row + len(vals)] = -1
    edges = issue_edges(words)
    log_e, log_r, log_w = [], [], []
    if busy_trace:
        res.busy = {u: [] for u in ["MXU", "DMA", "MOVE", "VPU"]}
    for word, g in zip(words, edges):
        ins = decode(word)
        if ins["unit"] == END:
            res.halt_edge = g
            break
        if ins["unit"] == NOP:
            continue
        msgs = mach.problems(ins, g)
        if msgs and msgs[0].startswith("busy"):
            res.err = True
            res.dropped.append(msgs[0][6:])
            continue
        res.hazards += msgs
        res.events.append((g, name(ins)))
        if ins["unit"] == DMA:
            j = np.arange(ins["rows"])
            if ins["store"]:
                log_e.append(g + 2 + j); log_r.append(ins["main"] + j); log_w.append(np.ones(len(j), bool))
            else:
                log_e.append(g + 1 + j); log_r.append(ins["main"] + j); log_w.append(np.zeros(len(j), bool))
        if busy_trace and ins["unit"] != END:
            unit = {MXU: "MXU", DMA: "DMA", MOVE: "MOVE", VPU: "VPU"}[ins["unit"]]
            if ins["unit"] != MXU or ins["op"] != mx.OP_LOAD_W:
                res.busy[unit].append((g, mach.busy(ins)))
        mach.commit(ins, g)
        st.execute(ins)
    else:
        raise ValueError("the program has no END")
    res.cycles = max(res.halt_edge, mach.end)
    res.main, res.vmem = st.M, st.V
    res.state = st
    if log_e:
        e, r, w = np.concatenate(log_e), np.concatenate(log_r), np.concatenate(log_w)
        o = np.argsort(e, kind="stable")
        res.main_log = (e[o], r[o], w[o])
    else:
        res.main_log = (np.zeros(0, np.int64),) * 2 + (np.zeros(0, bool),)
    return res


# --- placing instructions -----------------------------------------------------

class Scheduler:
    """Issues instructions in the order given, each on the first edge the
    rules allow: what a simple compiler does. words() is the program."""

    def __init__(self, cfg: Config, main=None):
        self.cfg = cfg
        self.mach = Machine(cfg)
        for row, vals in main or []:
            self.mach.lw["M"][row:row + len(vals)] = -1
        self.prog = []   # (edge, ins)
        self.last = 0

    def add(self, ins, at_least=0):
        g = self.mach.earliest(ins, max(self.last + 1, at_least))
        self.mach.commit(ins, g)
        self.prog.append((g, ins))
        self.last = g
        return g

    def words(self):
        out, prev = [], 0
        for g, ins in self.prog:
            gap = g - prev
            while gap > 0xFFFF:   # a long wait: an instruction that does nothing
                out.append(encode(nop(wait=0xFFFF)))
                gap -= 0xFFFF
            out.append(encode(dict(ins, wait=gap)))
            prev = g
        out.append(encode(end()))
        return out
