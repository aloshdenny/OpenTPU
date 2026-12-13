# 07 · From RTL to silicon

Read [the chapter](../../book/src/07-flow.md) and [the slides](../../slides/07-flow.md) first.

This project has no new RTL. You take module 06's FIFO, made bigger (16 words of 16 bits), through the whole flow, and learn to read what comes out. Then you write the code that reads it for you, and run the flow again and again until the design breaks.

`make check P=07` runs 33 tests on `src/ppa.py`. They use a metrics file saved from a real run and small netlists, so they need no flow run and take under a second.

## The files

| File | What it is |
|---|---|
| `flow/fifo.json` | The flow config. It pulls in `hw/06-sv/fifo.sv` through `"uses"` and sets `WIDTH=16`, `DEPTH=16`. |
| `src/ppa.py` | Yours: read a run's metrics, compute fmax, bisect for the fastest clock, count cells in a netlist. |
| `src/sweep.py` | Given. Runs the flow many times through your `ppa.py`. |

## Part A · One run, read slowly

```bash
make harden P=07
```

About a minute later the flow prints its PPA. Now open `build/07-flow/src/flow-fifo/runs/RUN_*/` and find, in the step folders:

1. The area after synthesis (`06-yosys-synthesis/reports/stat.rpt`) and the final cell area. How much did the flow add, and what was it? (`final/metrics.json`: look for `class:timing_repair_buffer` and `hold_buffer`.)
2. The worst setup path at the slow corner (`55-openroad-stapostpnr/max_ss_100C_1v60/max.rpt`). Mark each line as clock tree, flip-flop, buffer, logic or output. Which share of the delay is actual logic?
3. The clock tree's depth and skew (`35-openroad-cts/`, and `clock__skew__worst_setup` in the metrics).
4. The power split (`55-openroad-stapostpnr/nom_tt_025C_1v80/power.rpt`). Which group uses the most, and why?
5. The constraints the flow invented for you (`final/sdc/fifo.sdc`): the input and output delays, the load on each output, the clock uncertainty.

## Part B · ppa.py

Fill in `src/ppa.py`. Each function's docstring is its specification.

```bash
make check P=07
```

- `summary` picks the numbers a designer looks at out of the ~400 in `metrics.json`, and decides whether the run is clean. Be strict: a run with negative slack at *any* corner is not clean, even though LibreLane only stops on the typical corner.
- `fmax_mhz` turns a period and its slack into the fastest clock the design could run at.
- `find_edge` bisects for the shortest clock period that still signs off. Every call to `passes` is a full flow run, about a minute, so it must halve the gap each time.
- `cell_histogram`, `is_flop` and `flops` count what is in a netlist. Run them on `final/nl/fifo.nl.v`: why does your histogram hold about 5,500 cells when the metrics say 1,963?

## Part C · Find the edge

```bash
make sweep KIND=period                    # bisects between 3 and 10 ns, to 0.25 ns
make sweep KIND=util ARGS="25 45 60 65"   # core utilisation, four runs in parallel
```

The period sweep takes about ten minutes (seven runs), the utilisation sweep about two. Each prints a table and saves it to `build/07-flow/src/sweep-*.csv`. Then answer:

1. What is the shortest clean period, and what limits it? Open that run's `max.rpt` at the slow corner. Is it the same path as at 10 ns?
2. At the first failing period, the timing-repair step reports its own worst slack (`37-openroad-resizertimingpostcts/*.log`, the `final` line). Compare it with the signoff slack. Why do they differ?
3. How do area and power change as the period shrinks? Over which range does the netlist not change at all, and how does power scale there? What changes at the shortest periods?
4. At what utilisation does the flow fail, and at which step? Why is the final utilisation higher than `FP_CORE_UTIL`?
5. Is the sparsest die the fastest? Why not?

## Part D · Look at it

```bash
make view P=07
```

KLayout opens the GDS. Then:

1. Find a flip-flop. In the cell list on the left, find `sky130_fd_sc_hd__dfxtp_2`, right-click it and choose "Show As New Top". How tall is it, in µm? How wide, compared with a `mux2_1`?
2. Find the clock tree's root buffer, `clkbuf_0_clk`. Where did placement put it, and why there?
3. Turn layers on one at a time (`met1` to `met5`). Which layers carry the power grid? Which carry most of the signal wiring?

If KLayout will not open, `final/render/fifo.png` is a picture of the same layout.

## Questions to answer

1. The output delay is 20% of the period by default. If the logic after this FIFO needs only 10%, how much faster can the FIFO run? Try it with `--set IO_DELAY_CONSTRAINT=10`.
2. Hold buffers fix paths that are too fast. Why can't the flow fix them by speeding up the clock tree instead?
3. Register `rdata` (add a flip-flop between the multiplexer and the output) in a copy of the FIFO. What does that do to the critical path, the latency and the fmax?
4. Synthesise with `DEPTH=64`. How do the cell area and the critical path grow? Where would an SRAM macro start to win?

## Going further

- **Per-step timing.** LibreLane runs STA at several points (`stamidpnr`, `stamidpnr-1`, ...). Plot the worst slack after each step for one run and see where the timing is won and lost.
- **gf180mcu.** Try the same FIFO on GlobalFoundries' 180 nm PDK, if your LibreLane install has it, and compare area and fmax.
