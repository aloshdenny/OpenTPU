# 12 · The TPU core

I ended module 11 with a number: the MXU sat idle 62% of the time it ran the MNIST MLP. The array was not the problem, and neither was memory. The CPU was. Building one MXU instruction took nine CPU instructions, 54 cycles, and running it took 32.

So in this module I removed the CPU. In its place I put a **sequencer**: a counter that reads a list of instructions and issues each on the edge the program names. With one instruction per edge, it can feed several MXUs and everything around them. The core in this module has:
- **M MXUs**, module 10's, unchanged;
- a **DMA channel** between main memory and the chip;
- a **mover**, which copies rows inside the chip and can transpose them on the way;
- a **vector unit** for the work that is not a matmul: residual adds, LayerNorm, softmax and GELU;
- **VMEM**, a shared on-chip memory the vector unit works in.

In the project you run the first block of GPT-2 small on it: attention and the MLP, over 32 tokens, in INT8. The output matches a NumPy model bit for bit. The run takes 990,400 cycles, known before it starts, with the four MXUs busy 92% of the time.

## A list of timed instructions

An instruction is 128 bits. The low 20 bits are the same for every unit:

| Bits | Field | Meaning |
|---|---|---|
| 15:0 | `wait` | issue this many edges after the instruction before (0 counts as 1) |
| 19:16 | `unit` | 0 `END`, 1 MXU, 2 DMA, 3 MOVE, 4 VPU, 5 `NOP` |

The rest belongs to the unit. An MXU instruction carries the MXU's number and module 10's 64-bit instruction, unchanged. A DMA carries a main-memory row, a chip row, a count and where on the chip the rows go. The full layout is at the top of `tests/golden.py`.

So instruction i issues on edge

```
E(i) = E(i-1) + max(wait_i, 1)
```

and nothing else decides when. The sequencer is a program counter and one 16-bit counter. When the counter reaches `wait`, the instruction goes to its unit, the program counter moves on and the counter starts again. `END` stops it. The core reports `halted` once the sequencer has stopped and every unit has finished.

Compare this with module 11, where the CPU's issue rate was what held me back. Here the sequencer can issue on every edge, so the program's own timing is what limits it. A unit that is given an instruction while busy drops it and sets `err`. That is the only thing the hardware checks.

This is the shape of most deterministic accelerators. TPU v1 took long CISC instructions from its host through a queue. Groq's chips go further: every functional unit gets its instruction from a compiler-written stream, on a known cycle, and there is no hardware scheduler at all. What I built here is a small version of that.

## Memory

Three kinds of on-chip memory, every row N lanes of INT8:

| Memory | Rows | Who reads it | Who writes it |
|---|---|---|---|
| VMEM | VD, shared | DMA, mover, vector unit (two ports) | DMA, mover, vector unit |
| W[k] | WD, in MXU k | MXU k's `LOAD_W` | DMA, mover, through MXU k's host port |
| A[k] | AD, in MXU k | `MATMUL`; DMA, mover | DMA, mover, `POP` |

Each MXU keeps module 10's host port: one row in and one row out per edge. The DMA and the mover share it, so a program must never send both to the same MXU on the same edge. Both can also write a row to every MXU at once (k = 15). That broadcast is how one input block reaches all four MXUs for the cost of one.

Main memory is outside the chip and keeps module 11's promise: a read asked for on edge e is answered on edge e + LAT, every time.

I store a tensor of T tokens by C columns in **tiles** of N columns: token i of column tile t is at row `base + t·T + i`. Then one tile is a block of T rows that a `MATMUL` can stream, and a `NORM` that wants one token's whole row reads row i of every tile.

## The units

**The DMA channel** is module 11's engine, grown. It moves R rows between main memory and VMEM, or W or A of one MXU, or of all of them. A load asks for a row on each edge and writes it LAT edges later; a store reads a chip row on each edge and writes main memory on the next.

**The mover** copies rows on chip: from VMEM or an MXU's A buffer, to VMEM, or to an MXU's W or A buffer. It reads a row on each edge and writes it on the next. It can also **transpose**: it reads N rows into an N × N buffer, then writes them back as columns. Attention needs this. The scores are S = Q Kᵀ, and the MXU wants the second operand as weights. A transposed block of K is exactly that.

**The vector unit** reads VMEM through two ports and writes through one:

| Op | What it does | Edges |
|---|---|---|
| `ADD` | `sat8((a·α + b·β + round) >> shift)`, lane by lane: the residual add, with each input's own scale | count + 4 |
| `LUT` | `table[x & 0xFF]`: any function of one INT8, here GELU | count + 4 |
| `LOADT` | fills the 256-entry table from VMEM | 256/N + 1 |
| `NORM` | LayerNorm without its weights, one token per group | count · (2nt + 59) |
| `SOFTMAX` | causal softmax, one query per group | count · (3nt + 38) |

Every row is registered as it arrives from VMEM, then goes through two pipeline registers, so it is written four edges after it is read. The first register gives the wire across the die an edge of its own, and the other two keep each path from a read to a write down to one multiplier. The slow corner needs both (see Results).

`NORM` and `SOFTMAX` work on **groups**: the nt rows that hold one token, one per tile. `NORM` reads them once to sum x and x², then computes the standard deviation. It uses an integer square root (`isqrt40`, 20 edges) and a division (`div31`, 31 edges), each one bit per edge. Then it reads the rows again and writes

```
y = round(2^k · (x − mean) / std)
```

with k = 4, so one unit is 16 steps. `SOFTMAX` reads its rows three times: once for the largest unmasked logit, once to add up the exponentials, once to write the probabilities. In between it divides once:

```
e   = EXP[max − l]          EXP[j] = round(2^15 · exp(−j/16))
inv = (127 << 24) // Σe
p   = (e · inv + 2^23) >> 24
```

The logits arrive in 1/16 units, so the exponential is a 256-entry table in hardware. Key j is masked for query q when j > q: a token sees only itself and the tokens before it. Each row of p sums to about 127.

I kept both slow and simple. One group takes 56 edges of waiting for two one-bit-an-edge units, and that is fine: the vector unit does 5% of the block's work. The cost shows in the plot below as two short gaps.

## The rules

Every unit reads and writes its rows on fixed edges, listed in `golden.py`. So whether a program is correct is a question about edges, and `golden.run()` answers it. It checks, for every row of every memory:
- a row is read only after the write that comes before it in the program, and never before anything has written it;
- a row is written only after the reads and writes before it in the program;
- each MXU's host ports take one row per edge;
- module 10's two rules: a `MATMUL` at least N edges after its `LOAD_W`, and the next `LOAD_W` far enough after it.

I built none of these checks into the hardware. A program that breaks one gets a wrong answer and no warning, exactly as in module 11. The model is the contract, and the program is correct when `golden.run()` reports no hazards.

That makes scheduling a search. `golden.Scheduler` takes the instructions in order and puts each one on the earliest edge at which it breaks no rule, given everything placed before it. I kept it a greedy list scheduler, in order, with no lookahead, and it is all this module needs: the order in which you write the instructions does the rest.

## GPT-2 in INT8

GPT-2 small has 12 blocks; the project runs the first. One block is:

```
h  = LayerNorm(x)
q, k, v = h Wqkv + b                12 heads of 64
o  = softmax(q kᵀ / 8, causal) v    for each head
x2 = x + (o Wproj + b)
h2 = LayerNorm(x2)
y  = x2 + (GELU(h2 Wfc + b) Wfc2 + b)
```

`data/make_data.py` turns that into integers. Every choice I made there is one the hardware can follow exactly:
- **Every tensor is INT8 with one scale**, chosen from the largest value it takes on three calibration texts. The test text, 32 tokens of a children's story, is not one of them.
- **LayerNorm's weight and bias fold into the matmul after it.** `NORM` then only has to compute (x − mean) / std.
- **Weights get one scale per tile of N output columns**, so every `POP` has its own requantisation. That is module 10's POP, unchanged.
- **Biases ride in the weights.** Every matmul's input gets one more tile, the constant tile, whose lanes are all 127 but the last, which is 1. Its weights hold the bias: `bias = 127 · (w_0 + … + w_{N−2}) + w_{N−1}`. With N − 1 weights of 127 and one of 1, any INT32 bias the matmul can hold is exact.
- **Softmax logits are requantised to 1/16 units**, the exponential table's step, with the 1/8 of attention folded into the scale.
- **GELU is a table.** The fc output is INT8, so GELU has only 256 inputs. The table is computed in float and stored as INT8.
- **The residual adds rescale both inputs.** `ADD` takes each input's own scale as a 16-bit multiplier and a shared shift.

The result, times its scale, has a cosine similarity of 0.979 with GPT-2's own float output for the same block. `gpt2.reference()` is the INT8 block in NumPy, integer by integer. The core's output must equal it exactly.

## The schedule

`gpt2.program()` writes the block's 395,029 instructions. Almost all of them are the four matmuls, which share one pattern.

A matmul of T × K by K × C is (K/N + 1) × (C/N) weight tiles, each N × N. Each tile is one job for one MXU:
1. **DMA** its N rows from main memory into a free W slot of MXU m;
2. **`LOAD_W`** them into the array's shadow weights;
3. **`MATMUL`** (or `ACC`) the T rows of the input's tile into C;
4. after the last input tile, **`POP`** the T rows out, requantised, and **move** them to VMEM.

The input tile has to be in A[m] before the `MATMUL`. The mover brings it in N rows at a time, between the weight rows the DMA is writing into the same port. Jobs go round the M MXUs in turn. Three things I do in the schedule keep the MXUs busy:
- **Prefetch.** I write the DMA for a job 2M jobs ahead, so its weights are in W long before they are needed. The W buffer holds four tiles, so this is double buffering twice over.
- **`LOAD_W` one job ahead.** Module 10's `LOAD_W` takes N edges, and the `MATMUL` must wait for it. Issued in order, that wait would hold up every instruction behind it. So I issue it one job early, and it is over before the `MATMUL` arrives.
- **No port collisions.** I send the input chunks for MXU m while the DMA is writing to MXU m + M/2. The scheduler would push a collision a few edges later, but a few edges on every chunk add up.

Attention is different: the weights come from the block itself. Heads go in waves of four, one per MXU. For S = Q Kᵀ, each transposed block of K goes to W by the mover. The scores are requantised to logits, `SOFTMAX` turns each head's 32 × 32 logits into probabilities, and O = P V uses V's blocks as weights, unchanged.

## Bandwidth against compute

![How busy each unit is while the core runs GPT-2's block 0](img/12-utilisation.svg)

The plot shows each unit's share of every 4,000 cycles. Two of the four are almost always busy, and that is no accident.

The block's matmuls need 7,133,184 weight bytes: 891,648 rows of 8. The DMA moves one row an edge, so they take at least 891,648 edges. The same matmuls are 226,492,416 multiply-adds, and four 8 × 8 arrays do 256 an edge: at least 884,736 edges, plus a little for attention. The two bounds are almost equal, because each weight row is used for exactly T = 32 tokens. One tile is N = 8 rows of DMA and T = 32 edges of one MXU's time, and with M = 4 MXUs taking turns, the DMA delivers exactly what they consume.

This ratio, operations per byte fetched, is the **arithmetic intensity**, and it decides which resource limits a workload:
- With 64 tokens, each weight row does twice the work. The MXUs become the limit and the DMA idles half the time.
- With 1 token, which is what generating text looks like, the MXUs would wait for the DMA 97% of the time. This is why large-model inference batches its requests, and why chips spend so much on memory bandwidth.

My schedule reaches 90% of the DMA bound. The rest goes in three places, all visible in the plot:
- **Attention**, cycles 249k to 285k. The weights come from the block itself, the matmuls are small (32 × 64 by 64 × 32), and every head waits for its softmax.
- **The two LayerNorms.** Each `NORM` is 32 groups of 246 edges, and nothing can start until it is done.
- **Pipeline fill and drain** at every boundary between matmuls.

In module 13, the compiler goes after them.

## The simulator is the contract, again

The RTL in `hw/12-tpu` matches `golden.run()` exactly. The tests compare the two on every main-memory access and its edge, on main memory afterwards, on `err`, and on the edge `halted` rises. On GPT-2's block that is about a million edges, and Verilator runs it in under a minute. The model checks each unit's arithmetic against NumPy, so agreement on the edges is also agreement on the bits.

The units are small. The mover is a counter, an address adder and an N × N buffer. The vector unit is two counters, a decoder from the group's edge to what happens on it, and the arithmetic. The sequencer is a dozen lines. If there is one thing I want you to take from this module, it is this: what makes the core work is the program, and the program is data that can be checked before it runs.

## Results

`make harden P=12 FLOW=tpu2` hardens a small core: two MXUs at N = 4, 8 rows of W, 16 of A and C, 32 rows of VMEM and the vector unit, at a 30 ns clock. Module 11's `core4` is the same size of MXU, with one of it:

| | `tpu2` | `core4` |
|---|---|---|
| Clock | 30 ns; the worst path needs 18.0 ns at the typical corner, 28.8 ns at the slow one | 30 ns; the worst path needs 25.9 ns |
| Cells | 297,365, of which 92,797 are repair buffers | 78,026, of which 23,155 |
| Cell area after synthesis | 1,488,865 µm² | 444,146 µm² |
| Cell area after repair | 2,158,530 µm² | 604,114 µm² |
| Die | 5.0 mm², at 30% utilisation | 1.15 mm², at 40% |
| Wire | 8.1 m | 1.9 m |
| DRC, LVS, antenna | 0, 0, 0 | 0, 0, 0 |
| Violations | slew only: 3 nets at the slow corner, up to 0.08 ns over | slew only: 1 net at the slow corner, 0.1 ns over |
| Power, vectorless, typical corner | 47 mW | 17 mW |

Where the area goes, after synthesis:

| Part | Area | Share |
|---|---|---|
| The two MXUs | 847,000 µm² | 57% |
| The vector unit, with its square root, divider and exponential tables | 518,000 µm² | 35% |
| VMEM, the sequencer and the routing between units | 109,000 µm² | 7% |
| The mover and the DMA channel | 15,000 µm² | 1% |

**The vector unit is more than half the size of the two MXUs, and it does 5% of the work.** Two things make it big. Its 256-entry table is 2,048 flip-flops, each lane's read of it is a 256-way multiplexer, and in a real chip that table would be a small SRAM. Each lane also has a 26 × 32-bit multiplier for `NORM` and `SOFTMAX`. The first version had 64-bit arithmetic everywhere, as golden.py does. Sizing each product to its operands, and sharing one multiplier between the operations that never run together, kept the arithmetic bit-exact and made the unit a third smaller. The sequencer, which replaced module 11's CPU, is too small to show.

Getting to that table took several runs of about four hours each. The first, at module 11's 40% utilisation, failed in global routing: the vector unit's multipliers packed too many wires into the lowest metal layers. At 30% it routed, and met 30 ns only at the typical corner. At the slow corner (100 °C, 1.60 V) the worst path missed by 19.8 ns. It went from a VMEM read, across the die, through a lane's multiplier, the shift and the saturation, to the write port, all on one edge. That is why each row now gets a register as it arrives and two more on the way to the write, so it is written four edges after it is read, and why golden.py and the cycle count changed with it.

That left two paths at the slow corner, neither of them in the arithmetic itself. The logic that decides an op's last edge waited for the op's flags, and those flags reach every lane, so they arrive late. Now the lengths are worked out once, at issue, into registers of their own. And `LUT` looked up its table on the register that also feeds the multipliers, 32 lookups of load on it. Now it looks up on the way in, into a register of its own.

The rest was the flow, not the design:
- **Hold.** Before routing, the resizer estimates the clock tree's delay, and the routed tree came out about a fifth slower: 1.5 ns at the slow corner. The paths from the input pins came out short of hold. So `flow/tpu2_pnr.sdc`, the constraints that place and route use, lets the inputs change 3 ns earlier than the signoff constraints do, and the hold buffers leave room for it. LibreLane then signed off with those constraints too, and reported a hold failure that was my own allowance. Unless `SIGNOFF_SDC_FILE` is set, it signs off with `PNR_SDC_FILE`. `tools/harden.py` now sets it to LibreLane's base.sdc.
- **Slew.** At first nearly all of the slew violations were on nets driven by the weakest NOR-type cells: `a211oi_1`, `nor4_1`, `o41ai_1` and the like. They stack three or four transistors in series, and at the slow corner they cannot drive 100 µm of wire. The flow excludes 38 of them; the design had used about 250 of them. Three nets are still over, all at the slow corner and all driven by `a21oi_2`s, by up to 0.08 ns: 0.83 ns against the 0.75 ns limit at worst. Two are the same net in two lanes of the exponential table. On the two I checked, the resizer estimates 9 to 11 fF of wire before routing; routed, they have 24 to 28 fF, because the router does not take the path the estimate assumes. So no margin catches them reliably. I tried a second pass of the repair after global routing: it fixed another 1,078 nets that were over its target, but not the worst of these, and a new net went over by 0.01 ns. I have left them as an exercise.
- **Capacitance.** One violation, on the wire from the clock pin to the first clock buffer: the same kind of net as `core4`'s three slew violations. `CTS_CLK_MAX_WIRE_LENGTH` makes clock tree synthesis buffer that wire too.

The flow's power, 47 mW at the typical corner, has the same caveat as module 11's: it is estimated without a simulation trace.

## Rules of thumb

These are the ones this module taught me. Keep them in mind before you start the project.

- **Before you put arithmetic between a read and a write, give the wire its own edge.** When I first hardened `tpu2`, the worst path at the slow corner missed by 19.8 ns: a VMEM read crossed the die, went through a multiplier, a shift and a saturation, and was written on the same edge. A register for the wire and two for the arithmetic fixed it, for three edges on every op.
- **Before you let control wait for a flag, count what else the flag drives.** When I pipelined the vector unit, a path still missed at the slow corner in the logic that decides an op's last edge. It waited for the op's flags, which reach every lane. Working the lengths out once, at issue, took it off the path.
- **Before you trust hold slack from before routing, allow for the clock tree you have not routed yet.** When I routed `tpu2`, the clock reached the first registers about a fifth later than the resizer had estimated, 1.5 ns at the slow corner, and every input path came out short of hold.
- **Before you read a failing signoff, check which constraints it checked.** When LibreLane reported `tpu2` 0.93 ns short of hold at the slow corner, it was checking the extra 3 ns I had asked place and route for, not the real constraints. Against those, the slow corner had 0.74 ns to spare.
- **Before you raise a margin to fix slew, look at the cells that drive the failing nets.** When I had 13 nets over the slew limit, every driver was a NOR-type cell, nearly all of them the weakest size, with up to four transistors in series. Leaving those cells out fixed it at almost no cost. Raising the resizer's margin to 50% after placement only ran the server out of memory, at 49 GB.
- **Before you spend another run on the last few violations, compare each net's estimated wire with its routed wire.** When `tpu2` had three slew violations left, the estimate before routing gave their nets 9 to 11 fF of wire, and routing gave them 24 to 28 fF. A second repair pass fixed another 1,078 nets but not the worst of these. A margin cannot find a detour the estimate does not see.

## Now build it

The project is in [`projects/12-tpu`](https://github.com/aloshdenny/OpenTPU/tree/main/projects/12-tpu). You write the mover, the vector unit and the core around them: the sequencer, VMEM and the routing to each MXU's host port. I give you the DMA, the square root, the divider and the exponential table, and the MXUs are module 10's. The tests check your core against the model to the edge, first one unit at a time, then a small random block, then GPT-2.
