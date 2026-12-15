# SPDX-License-Identifier: Apache-2.0
"""Module 11 RTL tests: the DMA engine on its own, then the core, each
against golden.py. A core test runs a program on the RTL and on golden.run,
and then checks that the two agree: on every main-memory access and the
edge it happened on, on main memory afterwards, on err, and on the edge the
core reports halted.

check.py names the bench in OPENTPU_BENCH: dma, core<N>, mnist or program.
"""
import os
import random
import re
from pathlib import Path

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

import golden as g

BENCH = os.environ.get("OPENTPU_BENCH", "")
IMPL = Path(os.environ.get("OPENTPU_IMPL_DIR", "."))
DMA = BENCH == "dma"
CORE = re.fullmatch(r"core(\d+)", BENCH)
MNIST = BENCH == "mnist"
PROGRAM = BENCH == "program"


def read(signal, name):
    value = signal.value
    assert value.is_resolvable, (
        f"{name} is {value}: some bits are X or Z, so something is not driven "
        "or not written. Is there still a TODO in this module?"
    )
    return int(value)


def signed(value, bits):
    return value - (1 << bits) if value >> (bits - 1) else value


def pack(values, bits):
    return sum((v & ((1 << bits) - 1)) << (bits * i) for i, v in enumerate(values))


def unpack(value, n, bits):
    return [signed((value >> (bits * i)) & ((1 << bits) - 1), bits) for i in range(n)]


def rand8(rnd, n):
    return [rnd.randint(-128, 127) for _ in range(n)]


def param(dut, name):
    return int(getattr(dut, name).value)


# --- the DMA engine -------------------------------------------------------------

@cocotb.test(skip=not DMA)
async def dma_timing_and_data(dut):
    """Random DMA instructions at random legal edges; every main-memory and
    buffer access must happen on the edge the timing gives, with the right row."""
    n, lat = param(dut, "N"), param(dut, "LAT")
    rnd = random.Random(11)
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    main = {r: rand8(rnd, n) for r in range(1024)}
    abuf = {r: rand8(rnd, n) for r in range(256)}
    # The instructions: (edge, kind, buffer row, main row, rows).
    prog, e = [], 3
    for _ in range(40):
        kind = rnd.choice([g.TO_W, g.TO_A, g.FROM_A])
        rows = rnd.choice([0, 1, 2, 5, 8, 16])
        prog.append((e, kind, rnd.randrange(200), rnd.randrange(900), rows))
        busy = rows + (1 if kind == g.FROM_A and rows else 0)
        e += busy + rnd.choice([0, 0, 1, 3])
    want = {"req": set(), "bread": set(), "mwrite": set(), "bwrite": set()}
    for p, kind, b, m, rows in prog:
        reads, writes = g.dma_accesses(kind, b, m, rows, p, lat)
        for mem, row, edge in reads:
            want["req" if mem == "M" else "bread"].add((edge, row))
        for mem, row, edge in writes:
            if mem == "M":
                want["mwrite"].add((edge, row, tuple(abuf[b + row - m])))
            else:
                src = m + row - b
                want["bwrite"].add((edge, mem, row, tuple(main[src])))
    got = {k: set() for k in want}
    starts = {p: (k, b, m, r) for p, k, b, m, r in prog}
    dut.rst.value, dut.start.value = 1, 0
    dut.kind.value = dut.buf_row.value = dut.main_row.value = dut.rows.value = 0
    dut.mem_rdata.value, dut.buf_rd_data.value = 0, 0
    await ClockCycles(dut.clk, 3)
    await RisingEdge(dut.clk)
    dut.rst.value = 0
    pending, last_bread = {}, None
    for edge in range(1, e + lat + 4):
        await FallingEdge(dut.clk)   # set the inputs for this edge, then read the outputs
        if edge in starts:
            k, b, m, r = starts[edge]
            dut.start.value, dut.kind.value, dut.buf_row.value = 1, k, b
            dut.main_row.value, dut.rows.value = m, r
        else:
            dut.start.value = 0
        dut.mem_rdata.value = pack(pending.pop(edge, [0] * n), 8)
        dut.buf_rd_data.value = pack(abuf[last_bread] if last_bread is not None else [0] * n, 32)
        await Timer(1, unit="ns")
        if read(dut.mem_rd, "mem_rd"):
            addr = read(dut.mem_addr, "mem_addr")
            got["req"].add((edge, addr))
            pending[edge + lat] = main.get(addr, [0] * n)
        if read(dut.mem_wr, "mem_wr"):
            got["mwrite"].add((edge, read(dut.mem_addr, "mem_addr"),
                               tuple(unpack(read(dut.mem_wdata, "mem_wdata"), n, 8))))
        if read(dut.buf_wr, "buf_wr"):
            got["bwrite"].add((edge, "A" if read(dut.buf_wr_sel, "buf_wr_sel") else "W",
                               read(dut.buf_wr_addr, "buf_wr_addr"),
                               tuple(unpack(read(dut.buf_wr_data, "buf_wr_data"), n, 8))))
        last_bread = None
        if read(dut.buf_rd, "buf_rd"):
            last_bread = read(dut.buf_rd_addr, "buf_rd_addr")
            got["bread"].add((edge, last_bread))
        assert read(dut.err, "err") == 0, f"err went to 1 by edge {edge}, but every start was legal"
    what = {"req": "main-memory reads (edge, row)", "bread": "A reads (edge, row)",
            "mwrite": "main-memory writes (edge, row, data)",
            "bwrite": "buffer writes (edge, buffer, row, data)"}
    for k in want:
        missing, extra = sorted(want[k] - got[k])[:3], sorted(got[k] - want[k])[:3]
        assert not missing and not extra, (
            f"{what[k]}: expected but not seen {missing}; seen but not expected {extra}")
    # A store keeps the engine one edge longer than a load: a start R edges
    # after a store of R rows is one edge too early, and must set err.
    await FallingEdge(dut.clk)
    dut.start.value, dut.kind.value, dut.rows.value = 1, g.FROM_A, 4
    for _ in range(4):
        await FallingEdge(dut.clk)
        dut.start.value = 0
    dut.start.value, dut.kind.value, dut.rows.value = 1, g.TO_A, 1
    await FallingEdge(dut.clk)
    dut.start.value = 0
    assert read(dut.err, "err") == 1, (
        "a start 4 edges after a 4-row DMA_FROM_A must set err: a store is free again "
        "only on edge g + R + 1")


# --- the core -------------------------------------------------------------------

async def run_core(dut, words, main, limit=200_000):
    """Run a program on the core RTL. Returns (cycles, main memory, the
    main-memory accesses, err)."""
    n, lat = param(dut, "N"), param(dut, "LAT")
    mem = {r: list(v) for r, v in main.items()}
    acc = {"req": [], "write": []}
    clk = cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst.value, dut.imem_ready.value, dut.imem_data.value, dut.mem_rdata.value = 1, 0, 0, 0
    await ClockCycles(dut.clk, 3)
    # Release reset just after a rising edge: cycles count from there.
    await RisingEdge(dut.clk)
    dut.rst.value = 0
    pending, ready, edge = {}, 0, 0
    try:
        while True:
            await FallingEdge(dut.clk)
            edge += 1
            # Program memory: Li = 1.
            if ready:
                dut.imem_ready.value, ready = 0, 0
            elif read(dut.imem_valid, "imem_valid"):
                pc = read(dut.imem_addr, "imem_addr")
                dut.imem_data.value = words[pc] if pc < len(words) else 0xE000
                dut.imem_ready.value, ready = 1, 1
            # Main memory: a read asked for on this edge comes back on edge + LAT.
            dut.mem_rdata.value = pack(pending.pop(edge, [0] * n), 8)
            await Timer(1, unit="ns")
            if read(dut.mem_rd, "mem_rd"):
                addr = read(dut.mem_addr, "mem_addr")
                acc["req"].append((edge, addr))
                pending[edge + lat] = mem.get(addr, [0] * n)
            if read(dut.mem_wr, "mem_wr"):
                addr = read(dut.mem_addr, "mem_addr")
                acc["write"].append((edge, addr))
                mem[addr] = unpack(read(dut.mem_wdata, f"mem_wdata (main row {addr}, edge {edge})"), n, 8)
            await RisingEdge(dut.clk)
            await ReadOnly()
            if dut.halted.value.is_resolvable and int(dut.halted.value):
                return edge, mem, acc, read(dut.err, "err")
            assert edge < limit, f"no halted after {limit} cycles"
    finally:
        await Timer(1, unit="ns")
        clk.cancel()


async def check_core(dut, src, main, what):
    """Run src on golden.run and on the RTL; they must agree to the edge."""
    n, lat = param(dut, "N"), param(dut, "LAT")
    dims = dict(n=n, wd=param(dut, "WD"), ad=param(dut, "AD"), cd=param(dut, "CD"),
                spad=param(dut, "SPAD"), lat=lat)
    words = g.assemble(src)
    want = g.run(words, main, **dims)
    cycles, mem, acc, err = await run_core(dut, words, main, limit=want.cycles + 1000)
    want_req, want_write = [], []
    for edge, name, ops in want.events:
        if name.startswith("DMA"):
            kind = {"DMA_TO_W": g.TO_W, "DMA_TO_A": g.TO_A, "DMA_FROM_A": g.FROM_A}[name]
            reads, writes = g.dma_accesses(kind, ops[0], ops[1], ops[2], edge, lat)
            want_req += [(e, r & 0xFFFF) for m, r, e in reads if m == "M"]
            want_write += [(e, r & 0xFFFF) for m, r, e in writes if m == "M"]
    for k, w in (("req", want_req), ("write", want_write)):
        got = sorted(acc[k])
        w = sorted(w)
        if got != w:
            diff = next((i for i in range(min(len(got), len(w))) if got[i] != w[i]), min(len(got), len(w)))
            raise AssertionError(
                f"{what}: main-memory {'reads' if k == 'req' else 'writes'} differ from "
                f"golden.run. First difference: expected {w[diff:diff + 2]}, got {got[diff:diff + 2]} "
                "(edge, row). The MXU and DMA instructions golden.run issued:\n"
                + "\n".join(f"  edge {e}: {nm} {o}" for e, nm, o in want.events[:12]))
    for r in sorted(set(want.main) | set(mem)):
        assert mem.get(r, [0] * n) == list(want.main.get(r, [0] * n)), (
            f"{what}: main row {r} is {mem.get(r)}, expected {want.main.get(r)}")
    assert err == int(want.err), f"{what}: err is {err}, golden.run says {int(want.err)}"
    assert cycles == want.cycles, (
        f"{what}: the core reported halted after edge {cycles}; golden.run says {want.cycles}. "
        "halted is 1 once the CPU has halted and the MXU and the DMA have nothing left to do.")
    return want


def lines(*xs):
    return "\n".join(xs) + "\nhalt\n"


@cocotb.test(skip=not CORE)
async def core_scratchpad_and_settings(dut):
    """Stores and loads through the scratchpad, and a DMA whose addresses
    come from it: A row 5 goes out to the main row the scratchpad holds."""
    n = param(dut, "N")
    rnd = random.Random(1)
    main = {40: rand8(rnd, n)}
    src = lines(
        "ldi r1, 40", "st r1, 7(r0)", "ldi r1, 300", "st r1, 8(r0)",   # 40 and 300 in the scratchpad
        "ld r2, 7(r0)", "ld r3, 8(r0)", "ld r4, -1(r0)",                # r4 = 0: the registers read 0
        "add r2, r2, r4",
        "ldi r1, 1", "st r1, -14(r0)", "st r2, -13(r0)",                # DMA_ROWS = 1, DMA_MAIN = 40
        "ldi r1, 5", "st r1, -6(r0)",                                   # main 40 -> A 5
        "st r3, -13(r0)", "st r1, -7(r0)",                              # A 5 -> main 300
        "ldi r1, 99", "st r1, 63(r0)",
        "ld r5, 63(r0)", "st r5, -13(r0)", "ldi r1, 5", "st r1, -7(r0)",  # A 5 -> main 99
        # Address SPAD is past the scratchpad: the store does nothing, the load reads 0.
        "ldi r1, 120", "st r1, 0(r0)", f"ldi r2, {param(dut, 'SPAD')}", "ldi r1, 77",
        "st r1, 0(r2)", "ld r3, 0(r0)", "ld r4, 0(r2)", "add r3, r3, r4",
        "st r3, -13(r0)", "ldi r1, 5", "st r1, -7(r0)",                  # A 5 -> main 120
    )
    await check_core(dut, src, main, "scratchpad")


@cocotb.test(skip=not CORE)
async def core_every_instruction(dut):
    """DMA in, LOAD_W, MATMUL, ACC, then a POP with each activation and DMA
    out, with random data; the program is padded by golden.pad_until_legal."""
    n = param(dut, "N")
    rnd = random.Random(2)
    rows = 2 * n
    main = {r: rand8(rnd, n) for r in range(4 * rows)}
    body = [f"ldi r1, {rows}", "st r1, -14(r0)", "st r1, -9(r0)",
            "st r0, -13(r0)", "st r0, -6(r0)",                       # main 0.. -> A 0..
            f"ldi r1, {2 * rows}", "st r1, -13(r0)", "ldi r1, 64", "st r1, -6(r0)",  # main 2R.. -> A 64..
            f"ldi r1, {n}", "st r1, -14(r0)", f"ldi r1, {3 * rows}", "st r1, -13(r0)",
            "st r0, -5(r0)",                                         # a W tile
            "st r0, -1(r0)", "ldi r1, 8", "st r1, -8(r0)",
            "st r0, -2(r0)",                                         # C 8.. = A 0.. x W
            f"ldi r1, {3 * rows + n}", "st r1, -13(r0)", f"ldi r1, {n}", "st r1, -5(r0)",
            "st r1, -1(r0)", "ldi r1, 64", "st r1, -3(r0)"]          # C 8.. += A 64.. x W'
    for act in range(4):
        scale, shift = rnd.randrange(1, 65536), rnd.randrange(10, 24)
        body += [f"ldi r1, {act}", "st r1, -12(r0)", f"ldi r1, {shift}", "st r1, -11(r0)"]
        body += [f"ldi r1, {scale >> 8}", "ldi r2, 256", "mul r1, r1, r2", f"ldi r2, {scale & 255}",
                 "add r1, r1, r2", "st r1, -10(r0)"]
        body += [f"ldi r1, {100 + act * rows}", "st r1, -8(r0)", "ldi r1, 8", "st r1, -4(r0)"]
    body += [f"ldi r1, {4 * rows}", "st r1, -14(r0)", "ldi r1, 500", "st r1, -13(r0)",
             "ldi r1, 100", "st r1, -7(r0)"]
    lat = param(dut, "LAT")
    dims = dict(n=n, wd=param(dut, "WD"), ad=param(dut, "AD"), cd=param(dut, "CD"), lat=lat)
    src = "\n".join(g.pad_until_legal(body, dims)) + "\nhalt\n"
    want = await check_core(dut, src, main, "every instruction")
    assert not want.hazards


@cocotb.test(skip=not CORE)
async def core_err_when_a_unit_is_busy(dut):
    """A second MATMUL while the first still streams, and a second DMA while
    the first still runs: the core must raise err, exactly when golden.run does."""
    n = param(dut, "N")
    a = lines("ldi r1, 40", "st r1, -9(r0)", "st r0, -2(r0)", "st r0, -2(r0)")
    want = await check_core(dut, a, {}, "two MATMULs 6 cycles apart")
    assert want.err
    b = lines("ldi r1, 40", "st r1, -14(r0)", "st r0, -6(r0)", "st r0, -6(r0)")
    want = await check_core(dut, b, {}, "two DMAs 6 cycles apart")
    assert want.err


@cocotb.test(skip=not CORE)
async def core_tiled_matmul(dut):
    """A tiled 4N x 4N matmul, scheduled by golden.pad_until_legal."""
    n = param(dut, "N")
    rnd = np.random.default_rng(3)
    s = 4 * n
    X = rnd.integers(-128, 128, (s, s))
    W = rnd.integers(-128, 128, (s, s))
    A, Wb = g.mx.layout(X, W, n)
    main = {r: [int(v) for v in A[r]] for r in range(len(A))}
    wbase = 256
    main.update({wbase + r: [int(v) for v in Wb[r]] for r in range(len(Wb))})
    kt = nt = 4
    body = [f"ldi r1, {s}", "st r1, -9(r0)", "ldi r1, 64", "st r1, -14(r0)",
            "st r0, -13(r0)", "st r0, -6(r0)",            # X: 4 blocks of s rows, 2 DMAs
            "st r1, -13(r0)", "st r1, -6(r0)", f"ldi r1, {n}", "st r1, -14(r0)"]
    t = 0
    for nb in range(nt):
        for kb in range(kt):
            slot = (t % 2) * n
            body += [f"ldi r2, {wbase + (kb * nt + nb) * n}", "st r2, -13(r0)", f"ldi r1, {slot}", "st r1, -5(r0)", "st r1, -1(r0)",
                     f"ldi r1, {nb * s}", "st r1, -8(r0)", f"ldi r1, {kb * s}",
                     f"st r1, {-3 if kb else -2}(r0)"]
            t += 1
    body += ["ldi r1, 1", "st r1, -10(r0)", "ldi r1, 10", "st r1, -11(r0)"]
    for nb in range(nt):
        body += [f"ldi r1, {128 + nb * s}", "st r1, -8(r0)", f"ldi r1, {nb * s}", "st r1, -4(r0)"]
    body += [f"ldi r1, {nt * s}", "st r1, -14(r0)", "ldi r1, 300", "st r1, -13(r0)",
             "ldi r1, 128", "st r1, -7(r0)"]
    dims = dict(n=n, wd=param(dut, "WD"), ad=param(dut, "AD"), cd=param(dut, "CD"), lat=param(dut, "LAT"))
    src = "\n".join(g.pad_until_legal(body, dims)) + "\nhalt\n"
    want = await check_core(dut, src, main, f"{s} x {s} matmul")
    Y = np.concatenate([[want.main[300 + nb * s + i] for i in range(s)] for nb in range(nt)], axis=1)
    rq = np.vectorize(g.mx.requant)
    assert (Y == rq(X @ W, 1, 10)).all(), "golden.run's own answer is wrong"


# --- the MLP ----------------------------------------------------------------------

@cocotb.test(skip=not MNIST)
async def mnist_mlp(dut):
    """32 MNIST digits through both layers: the logits must equal NumPy's,
    and the core must halt on the edge golden.run predicts."""
    d = g.load_mlp()
    lay = g.MlpLayout()
    x = d["x"][:lay.b]
    src = g.mlp_program(lay, d)
    main = lay.main_image(x, d)
    want = g.run(g.assemble(src), main, lat=param(dut, "LAT"))
    assert not want.hazards, want.hazards[:3]
    words = g.assemble(src)
    cycles, mem, _, err = await run_core(dut, words, main, limit=want.cycles + 1000)
    got = lay.logits(mem)
    ref = g.mlp_numpy(x, d)
    bad = np.argwhere(got != ref)
    assert not len(bad), (f"{len(bad)} logits differ from NumPy; the first: image {bad[0][0]}, "
                          f"class {bad[0][1]}: {got[tuple(bad[0])]} instead of {ref[tuple(bad[0])]}")
    assert err == 0, "err went to 1"
    assert cycles == want.cycles, f"the core took {cycles} cycles; golden.run predicted {want.cycles}"
    right = int((got.argmax(1) == d["y"][:lay.b]).sum())
    dut._log.info(f"{right}/{lay.b} digits right, in {cycles} cycles")


# --- your program -----------------------------------------------------------------

@cocotb.test(skip=not PROGRAM)
async def program_matmul(dut):
    """matmul.s: the right Y, no broken rules, and the cycle count on its
    first line predicted exactly."""
    path = IMPL / "matmul.s"
    src = path.read_text()
    m = re.match(r"\s*;\s*cycles:\s*(\d+)", src)
    assert m, f"{path.name} must start with a line '; cycles: N'"
    predicted = int(m.group(1))
    rnd = np.random.default_rng(4)
    X = rnd.integers(-128, 128, (16, 16))
    W = rnd.integers(-128, 128, (16, 16))
    main = {}
    for kb in range(2):
        for i in range(16):
            main[16 * kb + i] = [int(v) for v in X[i, 8 * kb:8 * kb + 8]]
        for nb in range(2):
            for k in range(8):
                main[32 + 8 * (2 * kb + nb) + k] = [int(v) for v in W[8 * kb + k, 8 * nb:8 * nb + 8]]
    words = g.assemble(src)
    want = g.run(words, main)
    assert not want.hazards, "the program breaks a rule:\n" + "\n".join(want.hazards[:5])
    rq = np.vectorize(g.mx.requant)
    Y = rq(X @ W, 1, 8)
    for nb in range(2):
        for i in range(16):
            got = list(want.main.get(64 + 16 * nb + i, [0] * 8))
            assert got == [int(v) for v in Y[i, 8 * nb:8 * nb + 8]], (
                f"in golden.run, main row {64 + 16 * nb + i} is {got}, "
                f"expected {[int(v) for v in Y[i, 8 * nb:8 * nb + 8]]}")
    assert predicted == want.cycles, (
        f"the first line predicts {predicted} cycles; golden.run takes {want.cycles}")
    await check_core(dut, src, main, "matmul.s")
