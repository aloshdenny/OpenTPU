# 10 · The MXU

Module 09's array multiplies whatever is put on its wires. A matrix unit (MXU) has to do more:
- keep its operands nearby;
- switch to the next weights without stopping;
- turn 32-bit sums back into INT8 for the next layer;
- above all, say exactly when each of these happens, so that software can plan around it.

In this module you wrap the array into such a unit, with four instructions and a table of their timing. That table is the most important thing in the module, and I'd keep it open while you build.

## Double-buffered weights

In module 09, changing weights cost a drain (2N − 1 edges) and a load (N edges) every time. The fix is a second weight register in every PE. The **active** weight multiplies. The **shadow** weight loads, through the same column shift register as before, while the active one is in use. Then, at the right moment, the shadow weight becomes the active one.

The right moment is different for every PE. In a weight-stationary array a vector reaches PE (k, n) k + n edges after it went in. While one matrix's last vectors are still crossing the lower right of the array, the next matrix's first vectors are already in the upper left. So the switch cannot be a global signal. It has to travel *with the data*. The first vector of the new matrix carries a one-bit **switch flag** through the skew and along each row. Each PE switches on exactly the edge the flag reaches it, and uses the new weight for that vector's product. Every vector sees one matrix in every PE, even though the array holds vectors of two matrices at once.

One rule comes with it. The shadow weights must not change until the flag has reached the last PE, (N − 1, N − 1), 2N − 2 edges after it went in. So the next load waits 2N − 2 edges after a switch. With vectors of 2N − 2 rows or more per matrix, that wait is hidden. The next load runs during the stream, and the array never stops.

## Three buffers

An MXU keeps its operands in buffers right beside the array:

| Buffer | Rows | Written by | Read by |
|---|---|---|---|
| W, weights | N × INT8 | the host | LOAD_W |
| A, activations | N × INT8 | the host, POP | MATMUL, ACC |
| C, sums | N × INT32 | MATMUL, ACC | POP, ACC |

Here they are flip-flops, which is fine at 16 or 128 rows, though the results below show what it costs. Real chips use SRAM. Google's first TPU had a 256 × 256 array, 24 MiB of activation buffer and 4 MiB of 32-bit accumulators. A read here takes one edge, from address to data, exactly as an SRAM's does, so an SRAM macro (OpenRAM or DFFRAM, for sky130) can replace a buffer without changing the rest. The project's Going further section starts that swap.

I made two choices to keep programs simple:
- **POP writes its results back into A**, so one layer's outputs are the next layer's inputs without leaving the MXU.
- **C keeps 32-bit sums**, so a matmul with more than N rows of W adds its tiles in place. That is ACC.

## Four instructions

| Instruction | What it does |
|---|---|
| `LOAD_W a1` | W[a1] to W[a1+N−1] into the shadow weights. The MXU sends them last row first, so the program does not have to. |
| `MATMUL a1 a2 m` | C[a2+i] = A[a1+i] × the weights, for m rows. The first row switches to the shadow weights. |
| `ACC a1 a2 m` | The same, but C[a2+i] += instead of =. |
| `POP a1 a2 m` | A[a2+j] = act(requant(C[a1+j])), for m rows. |

There are two issue units:
- LOAD_W uses the **weight unit**;
- the other three use the **stream unit**.

So a LOAD_W can run while a MATMUL streams.

## Back to INT8

A sum of INT8 products is a 32-bit number, but the next layer wants INT8. So POP **requantises**: it multiplies by a scale factor and rounds back into −128 to 127. The scale factor is a real number, set by how the model was quantised. Hardware approximates it as an integer and a shift:

  q = saturate(round(acc × scale / 2^shift))

with a 16-bit `scale` and a `shift` of 0 to 31. For example, 0.0123 is 25,795 / 2²¹, to about one part in a million. Rounding is **half up**: add 2^(shift−1), then shift right arithmetically. So −1.5 rounds to −1, and 1.5 to 2. That is not the same as Python's `round` or NumPy's `rint`, which round half to even. A golden model has to say which rule it uses, and match the hardware exactly.

Adding 2^(shift−1) to a 49-bit product is a 50-bit add, and it was the slowest path in my first hardened MXU. There is a cheaper way to get the same answer. Write x = q·2^s + r, with 0 ≤ r < 2^s. Then (x + 2^(s−1)) >> s is q, plus 1 exactly when r ≥ 2^(s−1), and that is when bit s − 1 of x is set. So: shift first, and then add the last bit shifted out. The add moves after saturation, where it is 8 bits wide. The reference `requant.sv` does it this way, and the tests cannot tell the two apart, because they give the same result.

Then the **activation**. ReLU is a comparison. GELU and SiLU are curves, built from erf and exp, and building them from gates would be absurd at INT8. Every input is one of 256 values, so the whole function is a table of 256 outputs, worked out once in Python and written into `act_lut.sv` as a case statement. The values are read with 4 fraction bits, so q stands for q/16. GELU(−0.75) = −0.17 becomes −3/16, the small negative dip that makes GELU differ from ReLU.

## The timing contract

Every instruction has a fixed timing. An instruction that issues on edge p does this:

| Instruction | Reads | Writes | Unit busy for |
|---|---|---|---|
| `LOAD_W` | W row on p+1+j | shadow weights on p+2+j | N edges |
| `MATMUL` | A[a1+i] on p+1+i | C[a2+i] on p+2N+1+i | m edges |
| `ACC` | also C[a2+i] on p+2N+i | C[a2+i] on p+2N+1+i | m edges |
| `POP` | C[a1+j] on p+1+j | A[a2+j] on p+4+j | m edges |

Where do the numbers come from?
- **MATMUL's 2N + 1:** one edge to read A, the array's 2N − 1, and one to write C.
- **POP's 4:** one edge to read C, two to requantise, and one to write A.

This is the contract between the hardware and the compiler, in the sense of module 05:
- **The hardware checks almost nothing.** It raises `err` if an instruction arrives while its unit is busy, and that is all.
- **Everything else is the program's job.** A POP must not read a C row before the MATMUL that writes it has written it.

`golden.schedule` is a small compiler back end. For each instruction it finds the earliest edge that keeps every rule:
1. one instruction per edge, in order;
2. the unit must be free;
3. a MATMUL waits N edges after a LOAD_W, until the shadow is complete;
4. a LOAD_W waits 2N − 2 edges after a MATMUL, until the switch has crossed;
5. every read comes after the write it needs, row by row.

Rule 5 works per row, not per instruction. A POP can start as soon as the first row it needs is written, and chase the MATMUL down the rows. Two rows of the same instruction become ready one edge apart, so POP never catches up.

The table is exact, not a safe margin. I wrote one test to prove it: it issues a POP one edge earlier than the schedule allows. Every row it reads comes one edge before the MATMUL's write, so the POP gets the old sums. And because nothing in the MXU depends on data, the schedule also gives the edge the program finishes on. The tests check `busy` against it, edge for edge.

## A 32 × 32 matmul

`python3 projects/10-mxu/tests/golden.py` prints the schedule of a 32 × 32 matmul on an 8 × 8 MXU. X sits in A as four 32 × 8 column blocks, and W in the W buffer as sixteen 8 × 8 tiles. The program is 16 pairs of LOAD_W and MATMUL or ACC, then four POPs:

```
edge    0  LOAD_W  (0, 0, 0)
edge    8  MATMUL  (0, 0, 32)
edge   22  LOAD_W  (32, 0, 0)
edge   40  ACC     (32, 0, 32)
edge   54  LOAD_W  (64, 0, 0)
edge   72  ACC     (64, 0, 32)
...
edge  488  ACC     (96, 96, 32)
edge  520  POP     (0, 0, 32)
...
edge  616  POP     (96, 96, 32)
finished after edge 651
```

After the first load, a MATMUL starts every 32 edges, and each LOAD_W hides inside the stream before it. Each LOAD_W starts 14 edges (2N − 2) after its MATMUL, as rule 4 allows. Over the whole program:
- the array streams on 512 of 520 edges, 98%;
- the whole program does 32,768 MACs in 652 edges, 78.5% of the peak of 64 per edge.

The rest is the first load (8 edges) and the POPs (128 edges and the pipeline's tail). The same matmul with module 09's array, loading and draining between tiles, would take about 1,012 edges. The RTL runs it in exactly 652 edges, the number the schedule predicts before the hardware runs.

## Results

`make harden P=10 FLOW=mxu4` hardens a small MXU: N = 4, with 16 rows in each buffer. It is signed off clean at a 30 ns clock, on every corner:

| | |
|---|---|
| Clock | 30 ns, 33.3 MHz; the worst path needs 26.0 ns |
| Cells | 74,380, of which 21,572 are buffers the repair added |
| Cell area | 581,348 µm² (429,637 µm² straight after synthesis) |
| Die | 1.11 mm² |
| Power | 82 mW, about 154 pJ per MAC at the peak of 16 MACs per edge |
| Wire | 2.0 m |
| DRC, LVS | 0, 0 |

Where the area goes, from Yosys before placement:

| Block | Area | Share |
|---|---|---|
| Buffers, read muxes and control | 175,259 µm² | 51% |
| Four requantisers | 88,585 µm² | 26% |
| Sixteen PEs | 73,590 µm² | 21% |
| Skews and activation tables | 9,000 µm² | 3% |

The array, the part that does the arithmetic, is a fifth of the MXU. Each requantiser, a 32 × 16 multiplier with a shifter, is the size of nearly five PEs. Half of everything is storage and the multiplexers that read it: 48 rows of buffer in flip-flops, each read through a 16-way mux per bit. That is why real MXUs keep their buffers in SRAM. It is also why the energy per MAC is more than twice module 09's bare array: on every edge the MXU also reads a row of one buffer and writes a row of another, and those rows are hundreds of flip-flops wide.

It took me four lessons to get it clean:

1. **The slowest path was a rounding add.** My first layout missed a 25 ns clock by 3 ns, on the 50-bit add of the requantiser's rounding. Moving the +1 after saturation (above) removed it. The worst path is now the requantiser's multiplier.
2. **Address decoding drives long wires.** A flip-flop buffer decodes its address into one select per row, and each select fans out to every bit of the row: hundreds of gates across a millimetre. At the slow corner (ss, 100 °C, 1.6 V) those edges were too slow, by hundreds of violations. Capping the length of a wire the repair may leave unbuffered, at 100 µm, fixed most of them. I tried 50 µm too, and it added so many buffers that the router ran out of room.
3. **The clock pin landed in a corner.** Pins are spread around the edge by default, and my `clk` landed 950 µm of wire from the root of the clock tree. I taught `harden.py` to take a pin-order file, and `flow/mxu4.pins` puts the clock alone in the middle of the west side.
4. **The repair crashed.** My first run's design repair ran for ten minutes and then died without a message. The same settings with the wire cap did not.

I tried 26.5 ns as well. The timing still closes there, with 0.47 ns to spare, but the layout changes with the clock (placement follows timing), and 15 slew violations come back on the same decode nets. So I ship the flow at 30 ns.

## Rules of thumb

- **Before you harden a rounding step, check how wide its add is.** In my first MXU a 50-bit rounding add missed 25 ns by 3 ns. Shifting first and adding the last bit shifted out made it 8 bits wide, with the same answers.
- **Before you harden buffers made of flip-flops, cap unbuffered wire at 100 µm and pin the clock.** My address-decode nets gave hundreds of slow-corner slew violations, 50 µm left the router without room, and an unpinned `clk` landed 950 µm of wire from the clock root.
- **Before you estimate an MXU from its array, multiply by five.** When I added up the area, the sixteen PEs were 21% of it; buffers and their muxes were 51%, the requantisers 26%. The repair then grew 429,637 µm² after synthesis to 581,348 µm².
- **Before you ship at the edge, leave room for slew.** At 26.5 ns my MXU still met timing, and 15 slew violations came back. I ship at 30 ns, where the worst path needs 26.0 ns: 4 ns of headroom.

## Now build it

Go to [projects/10-mxu](../../projects/10-mxu).
