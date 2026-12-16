# 07 · From RTL to silicon

Since module 00 you have typed `make harden` and read five numbers at the end. In this chapter I open the box. One command ran about 75 steps and a dozen tools, and every step left a report behind. Learn to read those reports and you can tell why a design is slow, big or hot, and what to change. The project hardens module 06's FIFO, then hardens it again and again with one knob changed each time, until it breaks.

All the numbers below come from one run of mine: the FIFO with 16 words of 16 bits, a 10 ns clock (100 MHz), on sky130. You will reproduce them.

## The flow, step by step

LibreLane numbers its steps and gives each one a folder in `runs/RUN_.../`. The main ones, in order:

| Step | Tool | What it does | What it leaves |
|---|---|---|---|
| Lint | Verilator | Rejects code that is not clean RTL | warnings |
| Synthesis | Yosys | Turns RTL into a netlist of standard cells from the library | 763 cells, 11,525 µm² |
| Floorplan | OpenROAD | Sizes the die, lays out rows for the cells, places the pins | a 181 × 192 µm die |
| Taps and power | OpenROAD | Adds well-tap cells, then the power grid: stripes of VDD and ground in metal | |
| Global placement | OpenROAD | Spreads the cells over the die, keeping connected cells close | rough positions |
| Design repair | OpenROAD | Buffers nets that drive too many pins or switch too slowly | 166 buffers on 41 nets |
| Detailed placement | OpenROAD | Snaps every cell into a legal spot in a row, with no overlaps | |
| Clock tree (CTS) | OpenROAD | Builds a tree of buffers so the clock reaches all 273 flip-flops at nearly the same time | a tree 3 buffers deep, 0.26 ns of skew |
| Timing repair | OpenROAD | Fixes setup and hold violations, now that the clock is real | 521 hold buffers |
| Routing | OpenROAD | Draws the metal wires: first a global plan, then every wire and via | 34 mm of wire, 9,204 vias |
| Fill | OpenROAD | Fills the gaps in the rows with filler and decap cells | |
| Extraction (RCX) | OpenROAD | Computes every wire's resistance and capacitance from its shape | a SPEF file |
| Signoff STA | OpenSTA | Times every path again, with the real wires, at every corner | the timing reports |
| Stream out | Magic, KLayout | Writes the layout as GDS, the file the foundry prints | `final/gds/fifo.gds` |
| DRC | Magic, KLayout | Checks the layout against the foundry's rules: widths, spacings, overlaps | 0 errors |
| LVS | Netgen | Extracts a circuit from the layout and compares it with the netlist | 0 errors |

Two of these numbers deserve a second look. The design grew from 763 cells after synthesis to 1,963 at the end, and from 11,525 µm² to 16,498 µm²: **43% of the area was added after synthesis**, almost all of it buffers. And 521 of those buffers are there to fix **hold** violations, not setup. Both are explained below. If you size a die from the synthesis report alone, you are sizing it for a design much smaller than the one you will route.

## Standard cells and PDKs

Yosys does not make gates out of nothing. It picks them from a **standard-cell library**: a few hundred pre-drawn cells, each a fixed height, so they line up in rows like books on a shelf. The library I use throughout is `sky130_fd_sc_hd`, SkyWater's high-density library, with rows 2.72 µm tall. A cell's name says what it is:

```
sky130_fd_sc_hd__dfxtp_2
                 ││││ └─ 2: drive strength. Bigger drives more load, faster, at more area and power
                 │││└─── p: triggered on the positive (rising) clock edge
                 ││└──── t: only the true output, Q (b: both Q and its inverse)
                 │└───── x: no reset or set pin (r: a reset pin, s: a set pin)
                 └────── df: a D flip-flop
```

`mux2_1` is a 2-input multiplexer at drive 1, `a22o_2` computes (A1·A2)+(B1·B2) at drive 2, and `clkbuf_16` is a clock buffer at drive 16.

The **PDK** (process design kit) is everything a flow needs to know about the process: the cell libraries, each cell's timing and power at each corner (in `.lib` files), each cell's layout (in GDS and LEF), the wire layers and their resistance and capacitance, and the DRC and LVS rules. There are two open PDKs. **sky130** is SkyWater's 130 nm process, and **gf180mcu** is GlobalFoundries' 180 nm process. Both are open because Google funded their release. This course uses sky130 throughout, and Tiny Tapeout builds on it.

## Reading a timing path

`runs/.../55-openroad-stapostpnr/max_ss_100C_1v60/max.rpt` holds the slowest paths at the slow corner. Here is the worst one from my run, shortened:

```
Startpoint: _1222_ (rising edge-triggered flip-flop clocked by clk)
Endpoint: rdata[3] (output port clocked by clk)

   Delay    Time   Description
   0.168   0.168 ^ clk (in)
   0.386   0.554 ^ clkbuf_0_clk/X (clkbuf_16)       the clock tree:
   0.282   0.843 ^ clkbuf_3_3__f_clk/X (clkbuf_16)   three levels of buffers
   0.271   1.115 ^ clkbuf_leaf_7_clk/X (clkbuf_8)
   0.677   1.794 ^ _1222_/Q (dfxtp_2)               clock to Q: the read pointer
   0.323   2.118 ^ fanout154/X (buf_2)              one pointer bit drives 64 mux inputs,
   0.516   2.637 ^ fanout153/X (buf_2)              so the repair split it
   0.566   3.206 ^ fanout151/X (buf_2)              into a tree of buffers
   1.228   4.440 v _0511_/X (mux4_2)                pick 1 of 16 words:
   0.716   5.157 v _0512_/X (mux2_1)                a 4-input mux, a 2-input mux
   0.518   5.675 v _0518_/X (a22o_2)                and an and-or
   0.354   6.030 v output36/X (buf_2)               the output buffer
           6.032   data arrival time

  10.000  10.000   clock clk (rise edge)
  -0.250   9.750   clock uncertainty
  -2.000   7.750   output external delay
           7.750   data required time
           1.718   slack (MET)
```

Read it from the bottom. The data must arrive by 7.75 ns: the 10 ns period, minus 0.25 ns of **clock uncertainty** (a margin for jitter), minus 2 ns of **output delay**. The output delay is the flow's guess at how long the logic *outside* this block needs. By default it is 20% of the period at every input and output. The data arrives at 6.03 ns, so the slack is 1.72 ns.

Then read the arrival from the top. The path is the FIFO's read multiplexer: the read pointer selects 1 of 16 words. Look at where the time goes: 1.1 ns to get the clock to the flip-flop, 1.4 ns in a chain of buffers because one pointer bit drives 64 multiplexer inputs, and only 2.5 ns in the multiplexer itself. **Wires and fanout cost as much as logic.** You will meet this again in every module that follows.

## Corners

A chip must work whether it is made a little fast or a little slow, at −40 °C or at 100 °C, and at a supply that sags. The PDK characterises every cell at several **corners**, and signoff checks each one:

| Corner | Process | Temperature | Supply | Setup slack at 10 ns |
|---|---|---|---|---|
| `ss_100C_1v60` | slow transistors | 100 °C | 1.60 V | +1.82 ns |
| `tt_025C_1v80` | typical | 25 °C | 1.80 V | +4.70 ns |
| `ff_n40C_1v95` | fast | −40 °C | 1.95 V | +5.84 ns |

Each corner is also timed with the wires at their minimum, nominal and maximum resistance and capacitance, which makes nine combinations in all. **Setup** (is the data there before the next edge?) is hardest at the slow corner. **Hold** (does the data stay put just after the edge?) is hardest at the fast corner, where the logic between two flip-flops can be too quick.

One trap: on sky130, LibreLane turns setup violations into errors only at the **typical** corner (hold violations count at every corner). A run that fails setup at the slow corner still finishes, prints its numbers and exits with success. My own clock sweep below shows it: the runs at 7.81, 7.38 and 6.5 ns all fail setup at the slow corner, and only the 3 ns run, which fails at the typical corner too, made the flow exit with an error. Read the slack yourself. This project's `ppa.summary` counts a run as clean only when the worst slack over all corners is non-negative.

## Hold, and the 521 buffers

Every word of the FIFO's memory keeps its value until it is written. In hardware that is a multiplexer in front of each flip-flop, feeding the flip-flop's own output back to its input. From one clock edge to the next, that loop is a flip-flop, a multiplexer and a wire: about 0.4 ns at the typical corner, and less at the fast one. The hold check asks that the new value not arrive before the flip-flop's hold time *plus* the 0.25 ns clock uncertainty *plus* a 0.1 ns repair margin, at every corner, with clock skew working against it. In my run, at 269 endpoints it arrived too soon, so the repair step put 521 small buffers (`clkbuf_2`, named `hold1` to `hold521` in the netlist) in those paths just to slow them down. That is about 2,000 µm², 12% of the block. Hold fixing is a large part of the area in any design with many short flip-flop-to-flip-flop paths, and a systolic array (module 09) has thousands of them.

## Area

The final 16,498 µm² of cells break down like this (from `final/metrics.json`):

| Class | Cells | µm² |
|---|---|---|
| Flip-flops | 273 | 5,807 |
| Logic | 469 | 5,639 |
| Timing-repair buffers (fanout, slew and hold) | 729 | 3,649 |
| Clock tree | 55 | 805 |
| Taps | 416 | 520 |
| Inverters | 21 | 79 |

Filler and decap cells (3,575 of them) fill the gaps and are not counted. The die is 34,619 µm², so the cells use 48% of it. The rest is routing space.

## Power

`power.rpt` splits the power three ways, here at the typical corner (3.6 mW at 100 MHz):

| Group | Share |
|---|---|
| Flip-flops | 39% |
| Logic | 36% |
| Clock tree | 26% |

and also by kind: 70% **internal** (inside cells, as they switch), 30% **switching** (charging the wires and inputs they drive), and almost no **leakage**, because 130 nm transistors leak very little. Power depends on how often signals toggle, and the flow has to guess that unless you give it a simulation trace. Treat flow power numbers as estimates.

## The knobs

A LibreLane config is a JSON file of variables. The ones you will turn most often:

| Variable | What it sets |
|---|---|
| `CLOCK_PERIOD` | the target clock, in ns. Everything in timing is measured against it |
| `FP_SIZING` | `relative` sizes the die from the cells' area, `absolute` takes `DIE_AREA` |
| `FP_CORE_UTIL` | with `relative`: the share of the core that synthesis's cells should fill |
| `DIE_AREA` | with `absolute`: the die's corners, in µm |
| `PL_TARGET_DENSITY_PCT` | how tightly global placement packs the cells |
| `MAX_FANOUT_CONSTRAINT` | the most pins one net may drive before the repair buffers it |
| `IO_DELAY_CONSTRAINT` | the input and output delay, as a percentage of the period |
| `SYNTH_PARAMETERS` | Verilog parameters for the top module, such as `DEPTH=16` |

`tools/harden.py` adds a few course-wide settings (see the comment at its top), and `--set KEY=VALUE` overrides any variable for one run.

## Utilisation: how full can the die be?

`FP_CORE_UTIL` sizes the die from the area **after synthesis**. But the flow adds 43% more area after that, so the die fills up more than the number says. When I swept the core utilisation on the FIFO at 10 ns, this is what came back:

| `FP_CORE_UTIL` | Final cells / die | Setup slack | Result |
|---|---|---|---|
| 25% | 32% | +1.27 ns | clean |
| 45% | 53% | +1.70 ns | clean |
| 55% | 63% | +1.79 ns | clean |
| 60% | 68% | +1.67 ns | clean |
| 65% | | | detailed placement fails: the cells no longer fit in the rows |
| 85% | | | global placement fails: 102% utilisation |

A sparse die is not faster: at 25% the cells sit further apart, the wires are longer, and the slack is worse than at 45–60%. A die too full cannot be placed at all, and before that point routing gets congested and slow. Most designs aim for 40–60%. Notice too that every clean run ended 7 or 8 points above the number I asked for. That gap is the area the flow adds after synthesis. At 85%, global placement found the cells needed 102% of the core.

## The edge: how fast can it go?

Shorten the clock period, and at some point the slow corner fails. The project bisects for that point, and you write the bisection. Each run takes about a minute, so halving the interval each time matters.

When I was designing my first chips, I kept a scratch pad of the best local maximum of slack and slew I had found so far, and pushed from there towards the 99th, then the 99.99th percentile. Every mistake went into that pad too. After a while I could look at a design, at how much wiring or how many LUTs it would need, and tell which settings were close enough without overshooting. The sweep in this project is that scratch pad, automated: keep its table, and you will start to see the edge before you run into it.

When I ran `make sweep KIND=period`, it tried seven periods between 3 and 10 ns:

| Period | Slow-corner slack | Typical slack | Cells | Cell area | Power | Result |
|---|---|---|---|---|---|---|
| 10 ns | +1.72 ns | +4.70 ns | 1,963 | 16,498 µm² | 4.24 mW | clean |
| 8.25 ns | +0.32 ns | +3.30 ns | 1,963 | 16,498 µm² | 5.14 mW | clean |
| **8.03 ns** | **+0.14 ns** | +3.13 ns | 1,963 | 16,498 µm² | 5.28 mW | **clean: the edge** |
| 7.81 ns | −0.03 ns | +2.95 ns | 1,963 | 16,498 µm² | 5.43 mW | fails |
| 7.38 ns | −0.38 ns | +2.60 ns | 1,963 | 16,498 µm² | 5.75 mW | fails |
| 6.5 ns | −0.58 ns | +2.22 ns | 1,962 | 16,570 µm² | 6.57 mW | fails |
| 3 ns | −3.01 ns | −0.53 ns | 1,846 | 18,579 µm² | 16.1 mW | fails, and the flow exits with an error |

The FIFO signs off at 8.03 ns, which is 124.5 MHz. Four things are worth seeing in this table.

**The edge follows from one path.** At 10 ns the worst path arrived at 6.03 ns. It must arrive 0.25 ns (the uncertainty) before the period minus the output delay, which is 20% of the period. So 6.03 + 0.25 ≤ 0.8 × period, or a period of at least 7.85 ns. The bisection found 7.81 ns failing by 0.03 ns, and 8.03 ns passing.

**fmax from slack is only an estimate.** `fmax_mhz(10, 1.72)` says 121 MHz, but the true edge is 124.5 MHz: the output delay shrinks with the period, and the simple formula does not know that. It is exact only when nothing else in the constraints scales with the clock.

**The repair cannot fix what it cannot see.** In my sweep, from 10 ns down to 7.38 ns, the netlist does not change at all. The timing repair runs before routing, with the wires *estimated* from the placement, and at 7.38 ns it reported "No setup violations found". Only signoff, with the routed wires extracted, found −0.38 ns. At 6.5 ns the repair saw the problem and upsized 35 cells, and at 3 ns it resized 901 cells and added 81 buffers, but neither was enough.

**Power follows the clock.** With the netlist unchanged, power grows exactly with frequency: 4.24 mW × 10 / 8.03 = 5.28 mW. At 3 ns it is 16.1 mW, more than the 14.1 mW that scaling alone would give, because the repair made the cells bigger.

## Nix, again

Every number in this chapter depends on the exact versions of Yosys, OpenROAD and the PDK. Another OpenROAD release places cells differently, and the slack moves by tenths of a nanosecond. `flake.lock` pins all of them, so `nix develop` gives you the same tools, and the same numbers, that I used for this chapter. When a result changes, you know it is your design that changed.

## Rules of thumb

- **Before you size a die, add about 43% to the area synthesis reports.** On my FIFO, synthesis said 11,525 µm² and the routed block was 16,498 µm², almost all of the difference buffers. The 521 hold buffers alone were about 12% of the block, and a design with more short flip-flop-to-flip-flop paths will need more.
- **Before you push `FP_CORE_UTIL` up, stop at 60% and expect the final figure about 8 points higher.** My FIFO was clean at 60% (68% final), and detailed placement failed at 65%. Going the other way does not help either: at 25% the slack was worse than at 45–60%.
- **Before you believe a run passed, read the worst slack over every corner yourself.** Three of my period-sweep runs failed setup at the slow corner, and LibreLane finished each one with success.
- **Before you trust the pre-route repair, wait for signoff.** At 7.38 ns the repair reported "No setup violations found", and signoff, with the routed wires, found −0.38 ns.
- **Before you start bisecting the clock, predict the edge from the worst path at a relaxed period.** My worst path at 10 ns predicted a period of at least 7.85 ns. The bisection found 7.81 ns failing by 0.03 ns and 8.03 ns clean. The simple fmax-from-slack formula said 121 MHz; the real edge was 124.5 MHz. Predict first, and the bisection only has to confirm it.

## Now build it

Go to [projects/07-flow](../../projects/07-flow).
