# 12 · The TPU core

Read [the chapter](../../book/src/12-tpu.md) and [the slides](../../slides/12-tpu.md) first.

Module 11's CPU kept its MXU busy 38% of the time: building each MXU instruction took longer than running it. This core has no CPU. A **sequencer** reads 128-bit instructions, each carrying the number of edges to wait after the one before, and issues one per edge at most. It feeds four units that all run at once:
- **M MXUs**, module 10's, unchanged;
- a **DMA channel** between main memory and the chip;
- a **mover** that copies rows on chip, broadcasts them to every MXU, and transposes N × N blocks;
- a **vector unit** for what is not a matmul: the residual add, LayerNorm, softmax and a 256-entry table for GELU.

The tests run the first block of GPT-2 small (attention and MLP, 32 tokens) in INT8, with fixed-point LayerNorm and softmax. Its output must match NumPy bit for bit, and the run must take exactly 990,400 cycles, with the four MXUs busy 92% of the time.

`make check P=12` runs 25 tests:

- **7 simulation tests** across 3 benches:
  - `units`: the sequencer and `END`, the DMA channel and the mover (with transposes and broadcasts), every vector-unit operation, `err` when any unit is busy, and random programs that use every unit at once;
  - `mini`: a small random block of GPT-2's shape (d = 32, 2 heads, N = 4), 9,112 cycles;
  - `gpt2`: GPT-2 small's block 0, about a million edges. It runs on Verilator; on Icarus it skips unless `OPENTPU_SLOW=1` is set (it then takes about half an hour).
- **8 style tests**: module 06's Verilator lint and Yosys synthesis checks, on `dma`, `mover`, `vpu` and `tpu`.
- **10 model tests**, which check `tests/golden.py`, `tests/gpt2.py` and the data.

Every simulation test runs its program on your RTL and on `golden.run()` and checks that they agree on every main-memory access and its edge, on main memory afterwards, on `err`, and on the edge `halted` rises.

## The files

| File | What it is |
|---|---|
| `src/tpu.sv` | Yours. The units are wired; the sequencer, VMEM, the MXUs' host ports and `halted` are yours. |
| `src/mover.sv` | Yours. The ports and the timing are given. |
| `src/vpu.sv` | Yours. The instruction is latched for you; the operations are yours. |
| `src/dma.sv` | Given. Module 11's DMA engine, grown to reach VMEM and any MXU. |
| `src/vpu_seq.sv` | Given. `isqrt40` and `div31`, the vector unit's square root and divider, one bit an edge. |
| `src/exp_lut.sv` | Given. The softmax's exponential table, made by `tests/gen_exp_lut.py`. |
| `tests/golden.py` | Given. The instruction word, the timing of every unit, the rules, `run()` (the cycle-accurate model) and `Scheduler`, which places each instruction on the earliest edge that breaks no rule. |
| `tests/gpt2.py` | Given. The INT8 block in NumPy (`reference()`), the memory layout, and the hand-written schedule (`program()`). |
| `data/gpt2_block0.npz` | Given. GPT-2 small's first block in INT8, and 32 tokens of input. `data/make_data.py` made it. |
| `data/mini_block.npz` | Given. A small random block of the same shape. |

## The contract

The instruction word, the timing and the rules are at the top of `tests/golden.py`. In short:

- Instruction i issues on edge E(i) = E(i − 1) + max(wait, 1). `END` stops the sequencer; `halted` goes to 1 once it has stopped and every unit is idle.
- Each unit takes one instruction at a time. An instruction for a busy unit is dropped and sets `err`, which stays set. That is the only rule the hardware checks.
- Main memory answers a read exactly LAT edges after it is asked. The DMA channel streams one row per edge and never waits.
- Every memory row is read and written on fixed edges. A program must never read a row before it is written, overwrite it before it is read, or use an MXU's host port twice on one edge. `golden.run()` reports every broken rule as a hazard.
- The MXUs keep module 10's latency table.

## Part A · The mover

Fill in `src/mover.sv`. A plain move reads a row on each edge and writes it on the next. A transpose reads N rows into an N × N buffer, then writes its columns as rows. This is how K becomes the weights of Q Kᵀ.

```bash
make check P=12 BENCH=units
```

The `dma_and_mover` test is the one to watch. The others need Parts B and C.

## Part B · The vector unit

Fill in `src/vpu.sv`. `ADD`, `LUT` and `LOADT` stream a row an edge. `NORM` and `SOFTMAX` work on groups: the rows of one token, spread across tiles. Each group goes through two or three passes, waits for a square root or a division, and writes its rows back. Every read and write edge is fixed, and `golden.py` lists them. Get the counters right first, then the arithmetic.

## Part C · The core

Fill in `src/tpu.sv`: the sequencer, VMEM's four read ports and three write ports, the routing of DMA and mover traffic to each MXU's host port, and `halted`. Then the whole block:

```bash
make check P=12 BENCH=mini
make check P=12 BENCH=gpt2 SIM=verilator
```

## Part D · Silicon

```bash
make harden P=12 FLOW=tpu2
```

This hardens a small core: two MXUs at N = 4, 8 rows of W, 16 of A and C, 32 rows of VMEM, at a 30 ns clock. It takes about three and a half hours. It meets setup, hold and capacitance at all nine corners, with DRC, LVS and antenna clean, and misses the slew limit on three nets at the slow corner, by up to 0.08 ns. The chapter tells what it took to get there. Compare it with module 11's `core4`: what did the second MXU cost, and what did the vector unit cost?

## Questions to answer

1. The DMA channel and the MXUs are both about 90% busy. Work out why: how many weight rows does the block need, how many multiply-adds, and what does that give at one row per edge and 4 × 64 MACs per edge? What happens to each with 64 tokens instead of 32?
2. The constant tile turns a bias into an extra row of the weight matrix: `bias = 127 · Σ w + w_last`. Why is that exact, and why does it need two weights rather than one?
3. `NORM` takes 2nt + 59 edges per group, and most of that is waiting for the square root and the division. How would you keep the vector unit busy during those edges without changing their timing?
4. Softmax masks key j for query q when j > q. Where in `vpu.sv` is that done, and what would change for a block that sees all 32 tokens at once (an encoder)?
5. `golden.run()` checks every rule, but the hardware only checks one. Write a program that breaks a different rule and gets a wrong answer with `err` still 0. Why is that the right trade for a chip with a compiler?
6. Attention takes about 35,000 cycles and leaves the MXUs mostly idle (the plot in the chapter shows it). Where do those cycles go, and what schedule would hide them under the MLP of another block?

## Going further

- Beat 990,400 cycles. `gpt2.program()` is a hand-written schedule. Module 13 builds a compiler for this, but the obvious wins are reachable now: overlap attention with the projection, or start LayerNorm 2 while the projection's last groups finish.
- Run the whole of GPT-2 small: 12 blocks, the embedding and the final LayerNorm. The weights do not fit on chip: that is the DMA's job.
- Put two cores side by side, each with its own schedule, and split the heads between them. What do they share?
- Fix the last three slew violations. They are on nets that routing makes about 2.5 times longer than the estimate before it. Find out why, and fix them in the floorplan, the placement or the RTL, not with a bigger margin.
- Make the vector unit's `NORM` pipelined, so a new group starts every nt edges. How much smaller is `LN`'s gap in the plot?

Stuck? The reference solution is in [`hw/12-tpu`](../../hw/12-tpu).
