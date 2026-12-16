# 11 · A deterministic core

Module 10's MXU does nothing until something hands it instructions, at the right edges, and fetches its operands from memory. On a real chip that something is a small processor next to the array. Here I use the CPU you built in module 02, unchanged.

The core in this module is that CPU with three things on its data bus:
- a **scratchpad**, a small memory for the program's own numbers;
- the **MXU** of module 10;
- a **DMA engine**, which moves rows between main memory and the MXU's buffers.

What I left out matters as much. There is no cache, no interrupt, and no instruction that waits for anything. Every instruction takes the same number of cycles every time, and the MXU and the DMA keep module 10's promise: every instruction has a fixed, documented timing. So the whole core is deterministic. Given a program and its loop counts, you can say on which edge each MXU instruction starts and on which edge the core halts, before it runs.

By the end of the project you will have a two-layer MLP classifying MNIST digits on the core, bit-exact against NumPy, in a number of cycles predicted to the edge.

## The memory map

The module 02 CPU knows two things about the outside world: it fetches instructions, and it loads and stores 16-bit words at 16-bit addresses. Everything else has to be reached through those loads and stores. So I gave some addresses a special meaning:

| Addresses | What is there |
|---|---|
| `0x0000` .. SPAD − 1 | the scratchpad: SPAD words of 16 bits |
| `0xFFC0` .. `0xFFFF` | the control registers |
| anything else | nothing: reads give 0, writes do nothing |

This is **memory-mapped I/O**, and it is how most processors talk to the devices around them. The Nand2Tetris computer reaches its screen and keyboard the same way. The CPU does not change at all: a store to `0xFFFF` is an ordinary store, and the core decides what it means.

I put the control registers at the very top of the address space for a reason. The CPU's `ld` and `st` take an offset from −64 to 63, and a program can keep `r0` at 0. Then `st r1, -1(r0)` writes address `0xFFFF`, and the whole control block is reachable without building a 16-bit address first:

| Offset | Name | A store here |
|---|---|---|
| −1 | `MX_LOAD_W` | issues `LOAD_W`, with the stored value as its W row |
| −2 | `MX_MATMUL` | issues `MATMUL`, with the stored value as its A row |
| −3 | `MX_ACC` | issues `ACC`, the same way |
| −4 | `MX_POP` | issues `POP`, with the stored value as its C row |
| −5 | `DMA_TO_W` | starts the DMA from main memory into W, at the stored W row |
| −6 | `DMA_TO_A` | the same, into A |
| −7 | `DMA_FROM_A` | starts the DMA from A, at the stored A row, out to main memory |
| −8 .. −12 | `MX_DST`, `MX_ROWS`, `MX_SCALE`, `MX_SHIFT`, `MX_ACT` | sets the MXU's other operands |
| −13, −14 | `DMA_MAIN`, `DMA_ROWS` | sets the DMA's main-memory row and its row count |

An MXU instruction has seven fields and the CPU stores one 16-bit word at a time. Instead of storing all seven every time, I keep the ones that rarely change (the destination, the row count, the requantisation) in **settings** registers, and the store that issues an instruction carries only its first operand. In a tiled matmul only the A row and the W row change from one instruction to the next, so a `MATMUL` costs one store.

## A store is an issue

The data bus answers on the cycle it is asked: the scratchpad is read combinationally, and the control registers only take writes. So the CPU's data-memory latency is 1, and by module 02's timing contract every instruction takes the same time:

```
Li + 1 + 1 + 1 + 1 + 1 = Li + 5 cycles
```

where Li is the program memory's latency. A store does its write on the last edge of its WAIT state, Li + 3 edges after the instruction began. If that store is to `MX_MATMUL`, the MXU sees `instr_valid` on that very edge: the `MATMUL` issues on it. So if the instructions before it took S cycles in total, it issues on edge S + Li + 3. Nothing about the data changes that. The CPU has no cache to miss and no branch predictor to be wrong, and the bus never makes it wait.

## The DMA engine

Main memory is outside the core: it is too big to be anything but DRAM. It holds rows of N bytes, the width of one MXU buffer row, and it has one property that real DRAM does not: **a read asked for on edge e is answered on edge e + LAT, every time**. LAT is a parameter of the core, like N.

With that promise, the DMA engine needs no handshake. It asks for a row on each edge and knows which edge each answer arrives on. For an instruction issued on edge g with R rows:

| Instruction | What happens | Free again on |
|---|---|---|
| `DMA_TO_W`, `DMA_TO_A` | asks for main row `DMA_MAIN` + j on edge g + 1 + j, and writes buffer row b + j on edge g + 1 + j + LAT | edge g + R |
| `DMA_FROM_A` | reads A row b + j on edge g + 1 + j, writes main row `DMA_MAIN` + j on edge g + 2 + j | edge g + R + 1 |

The engine streams: it asks for one row per edge without waiting for the first answer, so R rows take R + LAT edges, not R × LAT.

Real DRAM refreshes itself, and it is quicker when consecutive reads fall in the same row of its cells. Its latency varies. A deterministic chip has two answers. It can keep everything it needs in on-chip SRAM, as Groq's chips do, or it can add a buffer on the way in that hides the variation behind a fixed, worst-case latency. Either way, what the compiler sees is a fixed number.

The DMA writes into the MXU's buffers through the host ports of module 10. In module 10 I told you the host may use those ports only while the MXU is idle. That was a rule for a host that knows nothing of the MXU's timing. The DMA here runs *while* the MXU computes, on other rows, which is the whole point of it. Flip-flop buffers have as many ports as you write, so two writes to different rows of A on the same edge are fine. Keeping them on different rows is the program's job.

## No status register

The MXU knows when it is busy, and so does the DMA. The CPU cannot ask either of them: there is no status register to read, and I left it out on purpose. A loop that reads "busy?" until the answer is no would make the program's timing depend on the hardware's state, and that is exactly the uncertainty this design removes. Instead, the program has to know. These are the rules it must keep:

1. An instruction may issue only when its unit is free: the MXU's weight unit, its stream unit, or the DMA.
2. A read of a buffer row or a main-memory row comes after the write it needs.
3. A write comes no earlier than the last read of the old value, and after the last write.
4. A buffer row is written before anything reads it.
5. Module 10's two rules: a `MATMUL` waits N edges after a `LOAD_W`, and a `LOAD_W` waits 2N − 2 edges after a `MATMUL`.

The hardware checks only the first. An instruction that arrives while its unit is busy is dropped and sets `err`. Breaking any other rule gives a wrong answer and no warning.

That sounds harsh, but every rule is about edges, and every edge is known before the program runs. So they can all be checked in advance by a model.

## The simulator is the contract

`tests/golden.py` holds `run()`, a cycle-accurate model of the core. It runs the program with module 02's ISA and counts Li + 5 cycles per instruction. It notes the edge of every store to an issue register, which gives the edge each MXU and DMA instruction issues on. From module 10's latency table and the DMA's timing above, it lists every row each instruction reads and writes, and on which edge. It checks all five rules on those lists. Then it computes the result, one instruction at a time in issue order. When no rule is broken, issue order gives the same answer as the real, overlapping timing.

It returns the edge on which the core reports `halted`: once the CPU has halted *and* the MXU and the DMA have nothing left to do. The RTL must match `run()` on every main-memory access, on the edge of each one, and on that final edge.

A model that checks the rules can also schedule. `golden.pad_until_legal()` takes a straight-line program and, before any store that would break a rule, inserts `add r0, r0, r0` instructions (6 cycles of nothing) until the model is happy. Each store waits only as long as it must. That is a compiler in a dozen lines, with the simulator as its oracle. It is not a clever compiler: I wrote it to never reorder anything, and module 13 does better.

## The MLP

The workload is a small network that reads handwritten digits from MNIST: 784 pixels in, 32 hidden units with ReLU, 10 scores out. `data/train.py` trains it in NumPy and quantises it:
- each pixel becomes an INT8 from 0 to 127 (the pixel divided by 2);
- each layer's weights are scaled so the largest is 127;
- each layer's `POP` gets a scale and a shift that map the largest hidden value seen in training to 127.

It has no biases, which keeps the mapping to the MXU direct. In INT8 it gets 96.4% of the 10,000 test digits right, against 96.5% in floating point.

The core runs B = 32 digits at a time. The first layer is a 32 × 784 by 784 × 32 matmul: 98 × 4 tiles of 8 × 8 weights. The second is 32 × 32 by 32 × 10, with the 10 columns padded to 16.

Nothing fits in the buffers at once. All of the first layer's weights would be 3,136 W rows, and all of the input 3,136 A rows, where a buffer has at most 256. So both stream in through the DMA:
- **The weights** come in one 8-row tile at a time, into one of two W slots. While the MXU uses the tile in one slot, the DMA fills the other with the next tile. This is **double buffering**, the same idea as module 10's shadow weights, one level up.
- **The input** comes in one block of 8 pixel columns at a time, 32 rows, into one of two A slots, the same way.
- **The sums** stay in C. The loop runs over the input blocks on the outside and the four column tiles on the inside. Each block's products are added into the four C blocks, so the 32 × 32 hidden layer builds up in 128 C rows.

Then four `POP`s requantise the hidden layer, apply ReLU and write it into A. That is already the layout the second layer needs, one block of 8 columns per 32 rows. The second layer runs the same way. Two more `POP`s produce the scores, and one DMA sends them to main memory.

`golden.mlp_program()` writes the assembly: 171 instructions, with the first layer's inner loop unrolled four times. Running it is 5,578 instructions:

```
32 digits: 33,525 cycles, bit-exact against NumPy, 31 of 32 right
```

The count is 5,578 × 6 = 33,468 edges for the CPU, plus 57 more for the last DMA to finish. Any 32 digits take exactly as long, because nothing in the core looks at the data to decide what to do next. `test_model.py` checks two batches and gets 33,525 both times.

That claim is only as good as the model behind it, and my model once got it wrong. The first version of my compiler built the address 4096 in the register that held the row count for the first input block, so that block was copied with 0 rows. I had the model start its buffers at 0, and that first block is the top-left corner of every image, which is always blank. So the model computed the right answer from a buffer that the real hardware had never written. The RTL read X, and the test said so. Since then the model also checks rule 4: a read of a buffer row nothing has written is reported. What I took from it: an exact model is a good oracle only if it also checks every assumption it makes.

## Where the cycles go

| | Edges busy | Share of 33,525 |
|---|---|---|
| The MXU's stream unit (`MATMUL`, `ACC`, `POP`) | 12,992 | 39% |
| The DMA | 6,441 | 19% |
| The CPU | 33,468 | 100% |

The array does 813,056 useful multiply-adds in 33,525 edges, 38% of its peak of 64 per edge. Adding it up, the answer was plain: **the CPU is the bottleneck.** Each inner tile is nine instructions: four for the DMA prefetch, two for the `LOAD_W`, three for the `MATMUL`. Nine instructions take 54 cycles, but a `MATMUL` of 32 rows keeps the array busy for only 32. Every fourth tile also issues the next input block, and its loop ends there, so a tile averages about 84 cycles.

I see three things that would help:
- **More rows per `MATMUL`.** With B = 64 a tile's 54 cycles would be fully used. But the A buffer holds 256 rows, and this layout needs 8B of them: two input slots, four hidden blocks and two score blocks.
- **A cheaper issue.** Most of those nine instructions only build operands. A processor that issues a whole MXU instruction in one cycle, or a queue of instructions the MXU works through on its own, would leave the array busy. This is why TPU v1 took large CISC instructions from its host, and why Groq's chips issue wide VLIW words.
- **A better schedule.** The program waits 30 cycles after each input-block DMA, because the next weight DMA cannot start until it finishes. Moving the input DMA to where the DMA engine is idle anyway would remove the wait. I left that one for you in the project's Going further list.

In module 12 I put several MXUs behind one controller, so the issue path matters even more there. In module 13 you write the compiler that does the scheduling properly.

## Results

`make harden P=11 FLOW=core4` hardens a small core: the module 02 CPU, a 16-byte scratchpad, the DMA engine and module 10's `mxu4` (N = 4, 16 rows in each buffer), at a 30 ns clock:

| | `core4` | `mxu4` alone |
|---|---|---|
| Clock | 30 ns; the worst path needs 25.9 ns | 30 ns; 26.0 ns |
| Cells | 78,026, of which 23,155 are repair buffers | 74,380, of which 21,572 |
| Cell area after synthesis | 444,146 µm² | 429,637 µm² |
| Cell area after repair | 604,114 µm² | 581,348 µm² |
| Die | 1.15 mm² | 1.11 mm² |
| Wire | 1.9 m | 2.0 m |
| DRC, LVS | 0, 0 | 0, 0 |
| Slew violations | 3, at the slow corner only | 0 |

**The CPU, the scratchpad, the DMA engine and the control registers together add 14,509 µm², 3% of the MXU.** For me this is the lesson of the module in one number: the control that makes the MXU useful is almost free. What costs area is storage and arithmetic. The cost of a weak controller shows up in time instead: the array sat idle for 62% of the MNIST run.

The three slew violations are on one net, the clock from its pin to the root clock buffer. They miss the 0.75 ns limit by 0.1 ns at the slow corner (100 °C, 1.60 V), and pass at the others. Placement made it worse: the die is a little larger than `mxu4`'s, and the root buffer sits farther from the pin. I tried shrinking the die, which usually helps wire length, and it made things worse here, with 26 and 32 violations at 45% and 50% utilisation. So did a smaller root buffer, with 6. Fixing it properly means moving the clock pin to the middle of an edge near the core, which I have left as an exercise.

The power estimate, 17 mW, is not comparable with `mxu4`'s 82 mW. The flow estimates power without a simulation trace, by assuming every input pin toggles at a fixed rate. In `mxu4` the data inputs drive the array directly. In the core they are memory and instruction pins, and the array's inputs come from registers several stages in, where the estimate assumes much less switching. A real figure needs a simulation trace; I left getting one as an exercise in the project.

## Rules of thumb

These are the ones this module taught me. Keep them in mind before you start the project.

- **Before you trust a model's answer, make it check every assumption it makes.** When I wrote the MLP compiler, it built 4096 in the register holding the first block's row count, so the block was copied with 0 rows. My model read the never-written buffer as zeros and still got the right answer, because that block is always blank. Only the RTL, reading X, gave it away.
- **Before you blame the array or the memory for a slow run, count how many edges each unit is busy.** When I ran the MNIST MLP, the MXU was idle 62% of the time. The array was fine: the CPU took nine instructions, 54 cycles, to issue a `MATMUL` that ran for 32.
- **Before you trim the controller to save area, compare it with the array.** When I hardened `core4`, the CPU, the scratchpad, the DMA engine and the control registers together added 3% of the MXU's area. A weak controller saves almost nothing in area and costs you in time.
- **Before you shrink the die to fix a violation, find out which net it is on.** When I had three slew violations in `core4`, all on the clock net from its pin to the root buffer, going to 45% and 50% utilisation gave 26 and 32, and a smaller root buffer gave 6. The proper fix is where the pin sits, not how tight the placement is.

## Now build it

The project is in [`projects/11-core`](https://github.com/aloshdenny/OpenTPU/tree/main/projects/11-core). You write the DMA engine, the core's memory map and issue logic, and a short program of your own, `matmul.s`, whose cycle count you predict before you run it. The CPU and the MXU are the reference solutions of modules 02 and 10.
