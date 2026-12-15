# SPDX-License-Identifier: Apache-2.0
"""Module 12's workload: one GPT-2 block in INT8, and the program that runs it.

  load()        a quantised block from data/: GPT-2 small's block 0, or a
                small random block of the same shape for quick tests
  reference()   the block in NumPy, integer by integer: what the core must
                produce, bit for bit
  program()     the hand-written schedule: every instruction of the block,
                placed on the first edge the rules allow (golden.Scheduler)

Every tensor is T rows (tokens) by some multiple of N columns, and lives in
VMEM tile by tile: column tile t, token i is row base + t*T + i. A matmul's
input has one more tile, the constant tile, whose rows are 127 in every lane
but the last, which is 1. Its weights hold the bias, exactly: bias =
127 * (w_0 + ... + w_{N-2}) + w_{N-1}.
"""
from pathlib import Path

import numpy as np

import golden as g

DATA = Path(__file__).resolve().parent.parent / "data"


def load(name="gpt2_block0"):
    """A quantised block: see data/README.md for every array."""
    with np.load(DATA / f"{name}.npz") as f:
        d = {k: f[k] for k in f.files}
    for k in ("T", "d", "H", "F", "N", "ln_k"):
        d[k] = int(d[k])
    return d


def const_tile(rows, n):
    c = np.full((rows, n), 127, np.int64)
    c[:, n - 1] = 1
    return c


def linear(x, w, scale, shift):
    """x (T, K) INT8, w ((K/N + 1) * N, C) with the bias tile last."""
    n = w.shape[0] - x.shape[1]
    acc = np.concatenate([x, const_tile(len(x), n)], 1).astype(np.int64) @ w.astype(np.int64)
    out = np.empty_like(acc)
    for c in range(acc.shape[1] // n):
        out[:, c * n:(c + 1) * n] = g.requant(acc[:, c * n:(c + 1) * n], int(scale[c]), int(shift[c]))
    return out


def reference(d):
    """The block, integer by integer. Returns every intermediate; ["y"] is
    the output."""
    x = d["x"].astype(np.int64)
    dm, H = d["d"], d["H"]
    dh = dm // H
    r = {"x": x}
    r["h"] = g.vpu_norm(x, d["ln_k"])
    r["qkv"] = qkv = linear(r["h"], d["wqkv"], d["qkv_scale"], d["qkv_shift"])
    q, k, v = qkv[:, :dm], qkv[:, dm:2 * dm], qkv[:, 2 * dm:]
    o = np.zeros_like(q)
    r["logits"], r["p"] = [], []
    for h in range(H):
        s = slice(h * dh, (h + 1) * dh)
        lg = g.requant(q[:, s] @ k[:, s].T, int(d["logit_scale"][h]), int(d["logit_shift"][h]))
        p = g.vpu_softmax(lg, 0)
        o[:, s] = g.requant(p @ v[:, s], int(d["o_scale"][h]), int(d["o_shift"][h]))
        r["logits"].append(lg)
        r["p"].append(p)
    r["o"] = o
    r["a"] = linear(o, d["wproj"], d["proj_scale"], d["proj_shift"])
    r["x2"] = g.vpu_add(x, r["a"], *[int(v) for v in d["add1"]])
    r["h2"] = g.vpu_norm(r["x2"], d["ln_k"])
    r["f"] = linear(r["h2"], d["wfc"], d["fc_scale"], d["fc_shift"])
    r["gelu"] = d["table"].astype(np.int64)[r["f"] & 0xFF]
    r["m"] = linear(r["gelu"], d["wfc2"], d["fc2_scale"], d["fc2_shift"])
    r["y"] = g.vpu_add(r["x2"], r["m"], *[int(v) for v in d["add2"]])
    return r


class Layout:
    """Where every tensor lives, in VMEM and in main memory."""

    def __init__(self, d, cfg):
        n = cfg.n
        self.n, self.T = n, d["T"]
        T = self.T
        self.KT, self.FT = d["d"] // n, d["F"] // n          # column tiles
        self.H, self.DHT = d["H"], d["d"] // d["H"] // n     # heads, tiles per head
        self.KTT = T // n                                    # key tiles
        assert T % n == 0 and d["d"] % (d["H"] * n) == 0
        KT, FT = self.KT, self.FT
        v = 0

        def alloc(rows):
            nonlocal v
            v += rows
            return v - rows

        self.x = alloc(KT * T)
        self.h = alloc((KT + 1) * T)
        self.qkv = alloc(3 * KT * T)
        self.lg = alloc(self.H * self.KTT * T)
        self.p = alloc(self.H * self.KTT * T)
        self.o = alloc((KT + 1) * T)
        self.a = alloc(KT * T)
        self.x2 = alloc(KT * T)
        self.h2 = alloc((KT + 1) * T)
        self.f = alloc((FT + 1) * T)     # the GELU is done in place
        self.m = alloc(KT * T)
        self.y = alloc(KT * T)
        self.tab = alloc(256 // n)
        self.vmem_rows = v
        assert v <= cfg.vd, f"the block needs {v} rows of VMEM; VD is {cfg.vd}"
        # main memory
        r = 0
        self.mx = r; r += KT * T
        self.mconst = r; r += T
        self.mtab = r; r += 256 // n
        self.w = {}
        for nm, rows, cols in (("qkv", KT + 1, 3 * KT), ("proj", KT + 1, KT),
                               ("fc", KT + 1, FT), ("fc2", FT + 1, KT)):
            self.w[nm] = (r, rows)
            r += rows * cols * n
        self.my = r; r += KT * T
        self.main_rows = r
        assert r <= cfg.main_rows

    def tiles(self, t):
        """(T, C) -> the rows of its tiles, tile by tile."""
        n, T = self.n, self.T
        return t.reshape(T, -1, n).transpose(1, 0, 2).reshape(-1, n)

    def untiles(self, rows):
        n, T = self.n, self.T
        return rows.reshape(-1, T, n).transpose(1, 0, 2).reshape(T, -1)

    def main_image(self, d):
        """[(row, array)]: main memory before the program runs."""
        n, T = self.n, self.T
        img = [(self.mx, self.tiles(d["x"].astype(np.int64))),
               (self.mconst, const_tile(T, n)),
               (self.mtab, d["table"].astype(np.int64).reshape(-1, n))]
        for nm in ("qkv", "proj", "fc", "fc2"):
            base, ka = self.w[nm]
            w = d["w" + nm].astype(np.int64)
            # tile (c, kk) is the N rows from base + (c * ka + kk) * N
            t = w.reshape(ka, n, -1, n).transpose(2, 0, 1, 3).reshape(-1, n)
            img.append((base, t))
        return img

    def wtile(self, nm, c, kk):
        base, ka = self.w[nm]
        return base + (c * ka + kk) * self.n

    def output(self, main):
        return self.untiles(main[self.my:self.my + self.KT * self.T])


class Emitter:
    """Writes the block's instructions in a good order; the scheduler puts
    each on the first edge the rules allow."""

    def __init__(self, d, cfg, lay, sch, prefetch):
        self.d, self.cfg, self.lay, self.sch = d, cfg, lay, sch
        self.n, self.M, self.T = cfg.n, cfg.m, lay.T
        self.wslots = cfg.wd // cfg.n
        self.in_slots = 4
        self.pop_base = self.in_slots * self.T
        self.pop_slots = (cfg.ad - self.pop_base) // self.T
        assert self.wslots >= 2 and self.pop_slots >= 1, "the MXU buffers are too small"
        self.wnext = [0] * cfg.m
        self.anext = [0] * cfg.m
        self.pnext = [0] * cfg.m
        self.prefetch = prefetch

    def add(self, ins):
        return self.sch.add(ins)

    def wslot(self, m):
        s = self.wnext[m] % self.wslots
        self.wnext[m] += 1
        return s * self.n

    def aslot(self, m):
        s = self.anext[m] % self.in_slots
        self.anext[m] += 1
        return s * self.T

    def pslot(self, m):
        s = self.pnext[m] % self.pop_slots
        self.pnext[m] += 1
        return self.pop_base + s * self.T

    def to_a(self, vrow, m, arow):
        """T rows of VMEM into A[m], N rows at a time, so the moves fit
        between the weights coming in through the same port."""
        return [g.move(g.VMEM, vrow + i, g.A, arow + i, self.n, dk=m)
                for i in range(0, self.T, self.n)]

    def pop_out(self, m, crow, vrow, scale, shift):
        p = self.pslot(m)
        self.add(g.pop(m, crow, p, self.T, scale, shift))
        self.add(g.move(g.A, p, g.VMEM, vrow, self.T, sk=m))

    # -- a matmul with weights from main memory ---------------------------------
    def linear(self, src, ka, dst, ct, wname, scale, shift, after_group=None):
        M, T, n = self.M, self.T, self.n
        CT = self.cfg.cd // T
        steps = []   # (group's first tile, kk, [(j, m, c)])
        for g0 in range(0, ct, M * CT):
            tiles = [(j, m, g0 + j * M + m) for j in range(CT) for m in range(M)
                     if g0 + j * M + m < ct]
            for kk in range(ka):
                steps.append((g0, kk, tiles))
        jobs = [(s, j, m, c) for s, (_, _, tiles) in enumerate(steps) for j, m, c in tiles]
        # every job's W slot, decided in job order
        wrow = {}
        dmas = []
        for i, (s, j, m, c) in enumerate(jobs):
            wrow[i] = self.wslot(m)
            dmas.append(g.dma_load(self.lay.wtile(wname, c, steps[s][1]), g.W, wrow[i], n, k=m))
        aslot = {}

        def a_moves(s):
            """The next step's A block, N rows at a time, one queue per MXU."""
            g0, kk, tiles = steps[s]
            out = {}
            for m in sorted({m for _, m, _ in tiles}):
                aslot[s, m] = self.aslot(m)
                out[m] = self.to_a(src + kk * T, m, aslot[s, m])
            return out

        pf = self.prefetch
        for ins in dmas[:pf]:
            self.add(ins)
        for q in a_moves(0).values():
            for ins in q:
                self.add(ins)
        # Each LOAD_W goes out one job before its MATMUL, which must wait N
        # edges for it: in order, the wait would hold up everything behind.
        loads = [g.load_w(m, wrow[i]) for i, (s, j, m, c) in enumerate(jobs)]
        self.add(loads[0])
        i = 0
        for s, (g0, kk, tiles) in enumerate(steps):
            pending = a_moves(s + 1) if s + 1 < len(steps) else {}
            for j, m, c in tiles:
                if i + pf < len(dmas):
                    self.add(dmas[i + pf])
                # A chunk for the MXU whose weights come furthest from now,
                # so the two never want the same write port.
                other = (m + M // 2) % M
                if pending.get(other):
                    self.add(pending[other].pop(0))
                if i + 1 < len(jobs):
                    self.add(loads[i + 1])
                self.add(g.matmul(m, aslot[s, m], j * T, T, acc=kk > 0))
                i += 1
            for q in pending.values():
                for ins in q:
                    self.add(ins)
            if kk == ka - 1:
                for j, m, c in tiles:
                    self.pop_out(m, j * T, dst + c * T, int(scale[c]), int(shift[c]))
                if after_group:
                    after_group(g0, min(ct, g0 + M * CT))

    # -- attention: heads in waves of M, one head per MXU ------------------------
    def attention(self):
        d, lay, T, n, M = self.d, self.lay, self.T, self.n, self.M
        KT, DHT, KTT, H = lay.KT, lay.DHT, lay.KTT, lay.H
        q0, k0, v0 = lay.qkv, lay.qkv + KT * T, lay.qkv + 2 * KT * T
        for wave in range(0, H, M):
            heads = [(h, h - wave) for h in range(wave, min(H, wave + M))]
            # scores: S = Q K^T. The weights are K's blocks, transposed.
            for f in range(DHT):
                slot = {}
                for h, m in heads:
                    slot[m] = self.aslot(m)
                    for ins in self.to_a(q0 + (h * DHT + f) * T, m, slot[m]):
                        self.add(ins)
                for j in range(KTT):
                    for h, m in heads:
                        w = self.wslot(m)
                        self.add(g.move(g.VMEM, k0 + (h * DHT + f) * T + j * n, g.W, w, n,
                                        dk=m, transpose=True))
                        self.add(g.load_w(m, w))
                        self.add(g.matmul(m, slot[m], j * T, T, acc=f > 0))
            for j in range(KTT):
                for h, m in heads:
                    self.pop_out(m, j * T, lay.lg + (h * KTT + j) * T,
                                 int(d["logit_scale"][h]), int(d["logit_shift"][h]))
            for h, m in heads:
                self.add(g.vpu(g.SOFTMAX, dst=lay.p + h * KTT * T, a=lay.lg + h * KTT * T,
                               b=0, count=T, nt=KTT, stride=T))
            # O = P V. The weights are V's blocks as they are.
            for j in range(KTT):
                slot = {}
                for h, m in heads:
                    slot[m] = self.aslot(m)
                    for ins in self.to_a(lay.p + (h * KTT + j) * T, m, slot[m]):
                        self.add(ins)
                for c in range(DHT):
                    for h, m in heads:
                        w = self.wslot(m)
                        self.add(g.move(g.VMEM, v0 + (h * DHT + c) * T + j * n, g.W, w, n, dk=m))
                        self.add(g.load_w(m, w))
                        self.add(g.matmul(m, slot[m], c * T, T, acc=j > 0))
            for c in range(DHT):
                for h, m in heads:
                    self.pop_out(m, c * T, lay.o + (h * DHT + c) * T,
                                 int(d["o_scale"][h]), int(d["o_shift"][h]))


def program(d, cfg, prefetch=None):
    """The block's program. Returns (words, main image, layout, scheduler)."""
    lay = Layout(d, cfg)
    img = lay.main_image(d)
    sch = g.Scheduler(cfg, img)
    em = Emitter(d, cfg, lay, sch, prefetch if prefetch is not None else 2 * cfg.m)
    T, n, KT, FT = lay.T, cfg.n, lay.KT, lay.FT
    add = sch.add
    add(g.dma_load(lay.mx, g.VMEM, lay.x, KT * T))
    for base, tiles in ((lay.h, KT), (lay.o, KT), (lay.h2, KT), (lay.f, FT)):
        add(g.dma_load(lay.mconst, g.VMEM, base + tiles * T, T))
    add(g.dma_load(lay.mtab, g.VMEM, lay.tab, 256 // n))
    add(g.vpu(g.LOADT, a=lay.tab))
    add(g.vpu(g.NORM, dst=lay.h, a=lay.x, count=T, nt=KT, stride=T, k=d["ln_k"]))
    em.linear(lay.h, KT + 1, lay.qkv, 3 * KT, "qkv", d["qkv_scale"], d["qkv_shift"])
    em.attention()
    em.linear(lay.o, KT + 1, lay.a, KT, "proj", d["proj_scale"], d["proj_shift"])
    al, be, sh = (int(v) for v in d["add1"])
    add(g.vpu(g.ADD, dst=lay.x2, a=lay.x, b=lay.a, count=KT * T, alpha=al, beta=be, shift=sh))
    add(g.vpu(g.NORM, dst=lay.h2, a=lay.x2, count=T, nt=KT, stride=T, k=d["ln_k"]))

    def gelu(c0, c1):
        add(g.vpu(g.LUT, dst=lay.f + c0 * T, a=lay.f + c0 * T, count=(c1 - c0) * T))

    em.linear(lay.h2, KT + 1, lay.f, FT, "fc", d["fc_scale"], d["fc_shift"], after_group=gelu)
    em.linear(lay.f, FT + 1, lay.m, KT, "fc2", d["fc2_scale"], d["fc2_shift"])
    al, be, sh = (int(v) for v in d["add2"])
    add(g.vpu(g.ADD, dst=lay.y, a=lay.x2, b=lay.m, count=KT * T, alpha=al, beta=be, shift=sh))
    add(g.dma_store(g.VMEM, lay.y, lay.my, KT * T))
    return sch.words(), img, lay, sch


def config(d, lat=1):
    """The core a block runs on: the full block on four 8 x 8 MXUs, the small
    one on two 4 x 4."""
    if d["N"] == 8:
        return g.Config(n=8, m=4, wd=32, ad=256, cd=256, vd=65536, lat=lat, main_rows=1 << 20)
    return g.Config(n=d["N"], m=2, wd=16, ad=8 * d["T"], cd=8 * d["T"], vd=4096, lat=lat,
                    main_rows=1 << 16)
