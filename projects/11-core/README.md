# 11 · A deterministic core

Read [the chapter](../../book/src/11-core.md) and [the slides](../../slides/11-core.md) first.

You build a core around module 10's MXU. The control processor is the module 02 CPU, unchanged. On its data bus sit a scratchpad, the MXU's issue port and a DMA engine that moves rows between main memory and the MXU's buffers. There is no cache, no interrupt and no status register to poll. Every instruction takes a fixed time, so a program's cycle count is known before it runs. The tests run a two-layer MLP over 32 MNIST digits and check the scores against NumPy, bit for bit. The run must take exactly 33,525 cycles.

`make check P=11` runs 25 tests:

- **11 simulation tests** across 5 benches:
  - the DMA engine on its own: 40 random transfers, every access checked to the edge;
  - the core at N = 4 and N = 8: the scratchpad and settings, every MXU instruction, `err` when a unit is busy, and a tiled matmul;
  - the MNIST MLP;
  - your own program, `matmul.s`.
- **4 style tests**: module 06's Verilator lint and Yosys synthesis checks, on `dma` and `core`.
- **10 model tests**, which check `tests/golden.py` itself.

The 10 model tests pass before you write anything; the other 15 fail until your parts are written. The CPU, the MXU and everything under them come from the reference solutions in `hw/02-cpu`, `hw/09-systolic` and `hw/10-mxu`.

## The files

| File | What it is |
|---|---|
| `src/dma.sv` | Yours. The ports and the timing are given. |
| `src/core.sv` | Yours. The CPU, the DMA and the MXU are wired; the memory map and the issue logic are yours. |
| `src/matmul.s` | Yours. A program, and a prediction of how long it takes. |
| `tests/golden.py` | Given. `run()`, the cycle-accurate model of the core; `pad_until_legal()`, a tiny scheduler; and `mlp_program()`, the compiler for the MLP. |
| `data/mnist_mlp.npz` | Given. The trained INT8 MLP and the first 64 test digits. `data/train.py` made it. |

## The contract

The memory map, the timing of every instruction and the rules a program must keep are at the top of `tests/golden.py`. In short:

- Every CPU instruction takes Li + 5 cycles: the data bus never makes it wait.
- A store to a control register at `0xFFC0` .. `0xFFFF` (offsets −1 to −14 from `r0`) either issues an instruction on its edge, or sets one of the operands the next instructions use.
- Main memory answers a read exactly LAT edges after it is asked. The DMA streams one row per edge and never waits.
- The MXU keeps module 10's latency table.
- Only a busy unit is caught by the hardware (`err`). Any other broken rule makes a wrong answer, with no warning. `golden.run()` reports every broken rule as a hazard.
- `halted` goes to 1 once the CPU has halted and the MXU and the DMA have nothing left to do.

## Part A · The DMA engine

Fill in `src/dma.sv`. The TODO list in it goes in order: the instruction and its counter, then loads, then stores, then `busy`. The return path for loads is a shift register LAT deep: the engine knows when each row comes back, so it never needs a valid signal from memory.

```bash
make check P=11 BENCH=dma
```

## Part B · The core

Fill in `src/core.sv`: the scratchpad, the settings registers and the issue logic. The MXU's 64-bit instruction is module 10's encoding; `a1` is the stored value. The core benches compare your core with `golden.run()` on every main-memory access, on main memory afterwards, on `err` and on the edge `halted` rises.

```bash
make check P=11 BENCH=core4
make check P=11 BENCH=core8
make check P=11 BENCH=mnist
```

If a core test fails on its timing, `golden.run()` can show you the edge of every MXU and DMA instruction. `python3 tests/golden.py prog.s` prints them for any program.

## Part C · Your program

`src/matmul.s` must compute Y = X W for two 16 × 16 INT8 matrices on the N = 8 core. Its header says where X and W are in main memory and where Y must go. Its first line must say how many cycles the core takes, from reset to `halted`:

```
; cycles: 271
```

Work the count out from the timing before you run anything. Then check it:

```bash
cd projects/11-core/src && python3 ../tests/golden.py matmul.s
make check P=11 BENCH=program
```

The bench checks Y, checks that no rule is broken, and checks that your prediction is exact on both `golden.run()` and your RTL. Every wait the rules need costs at least one `add r0, r0, r0` (6 cycles). The reference takes 271 cycles; see how close you get.

## Part D · Silicon

```bash
make harden P=11 FLOW=core4
```

This flow hardens a small core: N = 4, 16-row buffers, a 16-word scratchpad, at a 30 ns clock. It takes about half an hour on a fast machine. Compare its area with module 10's `mxu4`: how much did the CPU, the scratchpad and the DMA add?

## Questions to answer

1. `golden.run()` computes the result in issue order, one instruction at a time, while the hardware overlaps them. Why is that the same answer whenever no rule is broken? Find a program that breaks rule 3 and gets a different answer on the RTL.
2. The MLP takes 33,525 cycles for any 32 digits. Which parts of the core would have to change for that to stop being true?
3. Each inner tile of the MLP is nine instructions, 54 cycles, for a `MATMUL` of 32 rows. What is the best utilisation the array can reach with this CPU? Why can't B simply go up to 64?
4. The DMA engine trusts main memory to answer in exactly LAT edges. What would you put between the core and real DRAM, whose latency varies, to keep that promise? What would it cost?
5. Main memory with LAT = 60 breaks the MLP's program, but only once, at its very first `LOAD_W`; `mlp_program(pad=2)` fixes it (`test_model.py` shows both). Which rule is broken? Why does the loop itself not break it, and at what LAT would it start to?
6. There is no status register. Write the loop a program would use to wait for the DMA if there were one. Why does the course leave it out?

## Going further

- Move the input-block DMA so it no longer costs 30 cycles of waiting per block. How many cycles does the MLP save? Check that the count you predict is the count you get.
- Add a cycle counter the CPU can read. It changes nothing about determinism. Why not?
- Give the core an instruction queue: the CPU writes whole MXU instructions with their issue edges into a small buffer, and a counter issues each one on its edge. How much of question 3's limit does that remove?
- Clear the 3 slew violations on the clock net. Move `clk` in `flow/core4.pins` so the pin sits closer to the root clock buffer, and harden again.
- Get a real power figure. Dump a VCD of the `core4` bench (its size matches the hardened core), hand it to OpenSTA's `read_vcd` on the hardened `core4` netlist, and compare the result with the flow's vectorless 17 mW. How much does the MXU's idle time save?
- Fold the biases into the MLP: add an input pixel that is always 127 and train its weights as the bias.

Stuck? The reference solution is in [`hw/11-core`](../../hw/11-core).
