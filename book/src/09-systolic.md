# 09 · The PE and the systolic array

In module 08 you built one MAC. A matrix multiply needs a great many of them, and the hard part is not the multipliers. It is feeding them. One MAC needs two operands per cycle. A thousand MACs fed straight from memory need two thousand operands per cycle, which no SRAM provides. A **systolic array** gets around this by passing every operand from one MAC to the next, so that each value read from memory is used many times. In this module you build one, and I have you build a second block with the same job and a different shape, so you can measure what the wavefront buys.

## Reuse is the whole point

Multiply an M × K matrix X by a K × N matrix W. There are M·K·N multiply-accumulates. The inputs are only M·K + K·N numbers, so on average every number is used many times: each x is used N times, each w is used M times. A design that fetches operands from memory for every MAC throws that reuse away. A design that keeps operands close and passes them around exploits it.

An N × N systolic array does N² MACs per cycle and takes in only N new activations per cycle: each activation is used N times on its way across the array. The weights are loaded once and used for every row of X that streams through. The partial sums never leave the array until they are finished. The ratio of arithmetic to data moved grows with N, which is why the TPU's arrays are 128 × 128.

## The PE

A processing element is a MAC whose accumulator has moved out of it:

```
            w_in   (weights, when loading)
             │
         ┌───▼───┐
a_in ───►│ w  ×  │───► a_out      a moves right, one PE per edge
         │    +  │
         └───┬───┘
             ▼
           p_out = p_in + a_in · w   partial sums move down, one PE per edge
```

It holds one INT8 weight. On every edge it passes the activation it was given to its right, and passes down the partial sum from above with one more product added. Three registers (the weight, 8 bits; the activation, 8; the partial sum, 32) and module 08's multiplier and adder. There is no accumulator to clear and no saturation: the partial sum is never fed back, and a 32-bit sum of N INT8 products cannot overflow for any N up to 131,071.

I left the PE without a reset too. Every one of its registers is data that the next valid input overwrites. Only control needs a reset, and the array's valid bits have one. On sky130 a flip-flop without a reset (`dfxtp_1`, 20.0 µm²) is a fifth smaller than one with (`dfrtp_1`, 25.0 µm²), and there are 48 of them in every PE.

## Weight-stationary dataflow

Put N × N PEs in a grid. Load W so that PE (k, n) holds W[k][n]. Feed x[k] into the left of row k. Then x[k] travels along row k, meeting W[k][0], W[k][1], … in turn, and column n's partial sums collect x[0]·W[0][n] + x[1]·W[1][n] + … on their way down. The bottom of column n is y[n] = Σₖ x[k] · W[k][n].

This is **weight-stationary**: the weights stay put, the activations and partial sums move. It is the TPU's choice.

### The skew

There is a catch. The partial sum for column 0 leaves row 0 one edge after x[0] goes in, and arrives at row 1 one edge after that. So x[1] must arrive at row 1 one edge *later* than x[0] arrived at row 0, and x[k] must be k edges late. A row of shift registers of lengths 0, 1, …, N−1 in front of the array does it. That is the **input skew**, and it turns each input vector into a diagonal **wavefront**.

Before you write any RTL, run `python3 projects/09-systolic/tests/golden.py`. It simulates every register of a 3 × 3 array (all weights 1) and prints the activation held by each PE after each edge, for three vectors 1, 2, 3:

```
after edge  1: activations by row [1 . .]  [. . .]  [. . .]
after edge  2: activations by row [2 1 .]  [1 . .]  [. . .]
after edge  3: activations by row [3 2 1]  [2 1 .]  [1 . .]
after edge  4: activations by row [. 3 2]  [3 2 1]  [2 1 .]
after edge  5: activations by row [. . 3]  [. 3 2]  [3 2 1]   y = [3, 3, 3]
after edge  6: activations by row [. . .]  [. . 3]  [. 3 2]   y = [6, 6, 6]
after edge  7: activations by row [. . .]  [. . .]  [. . 3]   y = [9, 9, 9]
```

Each vector crosses the array as a diagonal, and three vectors are in flight at once.

### The deskew

At the bottom, column n's result leaves N + n edges after its vector went in, so the outputs come out skewed too. Delay column n by N − 1 − n more edges, with the mirror-image row of shift registers, and all of y leaves together. That is the **deskew**.

### Latency and throughput

So every vector comes back **2N − 1 edges** after it went in: 7 for a 4 × 4 array, 15 for 8 × 8, 255 for 128 × 128. A new vector can go in on every edge, so in steady state the array finishes one vector, N² MACs, per edge. Latency is long and fixed; throughput is high and fixed. Both are exactly known before the hardware runs, which is what a compiler-scheduled machine needs (module 05).

### Loading the weights, and the bubble it costs

Your array loads W the simple way: with `w_load` held, each column of weight registers is a shift register, and N edges move N rows in from the top. The row sent first ends at the bottom, so the rows go in last first.

The weights must not change while activations are in flight. So between two weight matrices the array has to drain (2N − 1 edges) and load (N edges). For M rows of X on one N × N tile of W, the array is busy M edges out of M + 3N − 1. I had the tests run a tiled 24 × 12 by 12 × 8 matmul on a 4 × 4 array. It does 2,304 MACs in 210 edges: 11.0 per edge against a peak of 16, or 69%. The same test on the 8 × 8 array, with tiles twice as big but the same 24 rows, reaches 32.7 of 64, or 51%: the bigger the array, the longer the drain and the load, and the more rows it takes to hide them. Module 10 fixes this with **double-buffered weights**: each PE gets a second weight register, the next W loads while the current one is in use, and a switch signal travels down the array with the data, so there is no gap at all.

## Other dataflows

What stays put inside the PE gives the dataflow its name:

| Dataflow | Stays in the PE | Moves | Good for | Example |
|---|---|---|---|---|
| Weight-stationary | a weight | activations right, partial sums down | many rows through one weight matrix (large batch, or long sequences) | Google TPU |
| Output-stationary | a partial sum | activations right, weights down | long dot products (large K): each sum stays in its PE until it is finished | ShiDianNao |
| Row-stationary | a row of a filter, in a small local buffer | inputs diagonally, partial sums vertically | convolutions: maximises reuse of all three at once | MIT Eyeriss |

Output-stationary has a nice property: there is no partial sum to pass down, so the PE's adder adds to its own register, exactly module 08's MAC. The cost is that finished results must be shifted out of every PE, and both inputs need a skew. Row-stationary needs a register file per PE and a more complex schedule, and pays it back on convolution, where the same input pixel is used by many filter positions.

## The alternative: a dot-product array

Why the wavefront at all? You could instead build N dot-product units side by side. Unit n multiplies all of x by column n of W at once and adds the N products in an adder tree. That is the `dot_array` of your project: the same ports, the same weight loading, a latency of 1 edge instead of 2N − 1, and no skew or deskew registers.

The cost is wires and depth. Each x[k] drives N multipliers at once, a **broadcast** that grows with N. Each unit's adder tree is log₂ N levels deep, so the clock slows as N grows. And every partial sum lives in the tree only as combinational logic, so all N² products must settle in one clock period. A systolic array's PEs only ever talk to their neighbours, and its clock does not depend on N at all: the critical path is one multiplier and one adder, whatever the array's size. At 4 × 4 the difference is small. At 128 × 128 a broadcast would cross the whole array, millimetres of wire. I built both so you can measure that trade at small N, in the results below.

## Reading a systolic array in GTKWave

`make waves P=09 BENCH=array4` runs the tests and opens the waveform. In the hierarchy, the PEs are `systolic_array.g_row[k].g_col[n].u_pe`. Add `a_out` and `p_out` of PEs (0, 0), (1, 1), (2, 2) and (3, 3), in that order. A burst of vectors shows as a band of activity that steps one edge later in each PE down the diagonal. Add `x_valid` and `y_valid` at the top, and count the edges between them: 7.

## Results

I hardened each 4 × 4 array between rows of flip-flops (`array_bench`), and module 07's `find_edge` bisected for its shortest clean period, to within 0.5 ns (sky130, slow corner). Per-MAC figures divide by the array's 16 multiply-accumulates:

| Block | Clean period | Fmax | Cells | Flip-flops | Cell area | Area per MAC | GMAC/s | GMAC/s per mm² | Energy per MAC |
|---|---|---|---|---|---|---|---|---|---|
| Systolic, Yosys `*` | 14 ns | 71.4 MHz | 15,801 | 905 | 125,861 µm² | 7,866 µm² | 1.14 | 9.1 | 65 pJ |
| Systolic, Booth | 19.5 ns | 51.3 MHz | 12,150 | 893 | 94,765 µm² | 5,923 µm² | 0.82 | 8.7 | 35 pJ |
| Dot-product, Yosys `*` | 19.875 ns | 50.3 MHz | 12,001 | 303 | 91,040 µm² | 5,690 µm² | 0.80 | 8.8 | 97 pJ |
| *Module 08 MAC, Yosys `*`* | *15.125 ns* | *66.1 MHz* | *1,553* | | *11,965 µm²* | *11,965 µm²* | *0.066* | *5.5* | *53 pJ* |

Every array does 16 MACs per cycle in steady state, so GMAC/s is 16 × Fmax. Counted per mm² of standard cells, that is 127 MACs/mm² for the first array, 169 for the Booth array and 176 for the dot-product array. The dies are bigger, because the flows place cells at about 45% density: 56.8, 77.9 and 76.0 MACs per mm² of die. Energy per MAC is power × period ÷ 16, the flow's estimate from assumed switching activity, as in module 08.

What the table says:

- **A PE is cheaper than a MAC.** The systolic array spends 7,866 µm² per MAC, a third less than module 08's MAC with the same multiplier, and clocks 8% faster. The PE has no clear, no saturation and no feedback, and Yosys trims the partial sums of the top rows (16 and 17 bits instead of 32 in rows 0 and 1).
- **The critical path is one PE.** In the systolic array it runs from a weight register through the multiplier and the 32-bit adder into the top bit of a partial sum, inside one PE. It would be the same path at 128 × 128. In the dot-product array it runs from an input register through a multiplier and the adder tree to the top bit of y, and that tree gets one level deeper every time N doubles.
- **At 4 × 4 the dot-product array is smaller.** It has a third of the flip-flops (303 against 905: no skew, no deskew, no activation or partial-sum registers) and 28% less cell area, with a latency of 1 edge instead of 7. Its clock is 30% slower, so per mm² all three arrays deliver nearly the same throughput, 8.7 to 9.1 GMAC/s. At this size the wavefront does not pay for itself in area. What it buys is a clock that does not depend on N, and wires that never leave a PE's neighbourhood. That is what lets an array grow to 128 × 128.
- **Booth nearly halves the energy.** The Booth array's estimate is 35 pJ per MAC, against 65 with Yosys's multiplier, at 28% less clock speed. This is module 08's result again, multiplied by 16.
- **The dot-product array's energy estimate is the highest.** It is 97 pJ per MAC, though it has the fewest flip-flops. Its 16 multipliers feed straight into adder trees with no registers in between, and the flow's estimate of how often each net switches grows as it is propagated through deep combinational logic. I treat this one with particular care: as module 07 said, the flow guesses how often signals toggle unless it is given a simulation trace, and this is the kind of number that needs one before I'd believe it.

### Hardening something bigger

These blocks are four times the size of module 08's, and when I hardened them, the default flow settings were not enough. My first runs failed sign-off on each block, with every path meeting timing:

- **Slew.** About a dozen datapath nets inside the multipliers rose too slowly at the slow corner: 0.87 ns against a 0.75 ns limit. The repair steps add buffers wherever a net's slew comes within a margin of its limit, and on these longer wires the course's 30% margin was not enough. I raised it to 50% in these flows, and the cap margin with it.
- **The clock root.** The buffer at the root of the clock tree drove too much wire: 0.2003 to 0.213 pF against a 0.2 pF limit. I added `CTS_DISTANCE_BETWEEN_BUFFERS: 100`, which tells the clock-tree builder to put a buffer at least every 100 µm.

Neither changes the logic, and neither showed up in module 08. The lesson I took from it: bigger designs have longer wires, and longer wires are where the slow corner bites. Expect to meet more of this as the blocks grow. I met it again, harder, in module 10.

## Rules of thumb

- **Before you harden a block several times bigger than the last, set a 50% slew margin and a clock buffer every 100 µm.** When I took the 4 × 4 arrays through the course's default settings, every path met timing and sign-off still failed, on slow nets and on the clock root. Positive slack is not a clean run until slew and cap are clean too.
- **Before you floorplan, budget 8,000 µm² of cells per MAC, and more than twice that in die.** My 4 × 4 arrays took 5,690 to 7,866 µm² of cells per MAC, and at the flows' 45% density 127 MACs per mm² of cells became 56.8 per mm² of die.
- **Before you promise peak throughput, count the drain and the load.** My tiled matmul reached 69% of peak on the 4 × 4 array and 51% on the 8 × 8, until module 10 double-buffered the weights.
- **Before you believe an energy estimate for deep combinational logic, get a simulation trace.** My dot-product array, with the fewest flip-flops, came out highest at 97 pJ per MAC.

## Now build it

Go to [projects/09-systolic](../../projects/09-systolic).
