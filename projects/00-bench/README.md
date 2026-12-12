# 00 · The bench

Before you build anything you need a bench that works. In this project you will take a tiny design through every step that a real accelerator will go through later:

```
write RTL → simulate → test → look at waveforms → synthesise → place and route → GDS
```

Read [the chapter](../../book/src/00-bench.md) and [the slides](../../slides/00-bench.md) first.

## What you build

An 8-bit counter, `tt_um_opentpu_bench`, wired to the [Tiny Tapeout](https://tinytapeout.com) pins. Every OpenTPU project uses this same top-level interface, so anything you build can go on a shuttle.

| Pin | Direction | Meaning |
|---|---|---|
| `clk` | in | Clock. The tests run it at 50 MHz (20 ns) |
| `rst_n` | in | Reset, active low. While it is 0 the count goes to 0 |
| `ui_in[0]` | in | Count enable. When it is 1 the counter changes on every rising clock edge |
| `ui_in[1]` | in | Direction. 0 counts up, 1 counts down |
| `uo_out[7:0]` | out | The count |
| `uio_*`, `ena`, `ui_in[7:2]` | | Unused. `uio_oe` and `uio_out` must be 0 |

The count wraps: 255 + 1 = 0, and 0 − 1 = 255.

## Steps

1. **Get the tools.** Run `nix develop` at the root of the repository. The first run takes a while.
2. **Run the tests before you write anything.** Run `make check P=00`. They fail, because the `always_ff` block in `src/tt_um_opentpu_bench.sv` is empty. Read the failures: each one tells you what the counter should have done.
3. **Fill in the TODO.** It needs about four lines. Run `make check P=00` until you see `6/6 tests pass`.
4. **Look at it.** Run `make waves P=00`. In GTKWave, add `clk`, `rst_n`, `ui_in` and `uo_out` from the top module and watch the count move. Find the cycle where it wraps from 255 to 0.
5. **Make it real.** Run `make harden P=00`. LibreLane synthesises your counter into sky130 standard cells, places and routes them, checks the result, and writes a GDS. At the end it prints the cell count, area, timing slack and power.
6. **See it.** Run `make view P=00` to open your layout in KLayout. Find the 8 flip-flops (`sky130_fd_sc_hd__dfxtp`) that hold the count.

## Questions to answer

- How many standard cells did your counter need? How many of them are flip-flops?
- The clock period is 20 ns. What is your worst setup slack, and what does it tell you about the fastest clock this counter could run at?
- Change the counter to 16 bits (keep `uo_out` as the low 8 bits) and harden it again. What happened to the cell count and the slack, and why?

## Going further

- Run the tests on Verilator instead of Icarus with `make check P=00 SIM=verilator`. Which one is faster to compile, and which is faster to run?
- In `flow/config.json`, lower `CLOCK_PERIOD` until setup slack goes negative. That is the edge you will fight in every module from 08 onward.

Stuck? The reference solution is in [`hw/00-bench`](../../hw/00-bench).
