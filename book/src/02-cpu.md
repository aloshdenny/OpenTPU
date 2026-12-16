# 02 · How a CPU works

A CPU is a machine that reads a list of instructions and carries them out, one after another. In this chapter you build one: a small 16-bit CPU with eight instructions, plus the assembler that turns text into its machine code. I kept it deliberately simple. Then I'll take you through everything real CPUs add on top of it, and why nearly all of that extra machinery is guessing.

Your CPU comes back in module 11. There it stops being the whole computer and becomes the control processor that tells the matrix units what to do.

## Instructions are numbers

A program is a list of numbers in memory. Each number is an **instruction**: a few bits say which operation to perform (the **opcode**), and the rest say which registers or constants to use. The list of instructions a CPU understands, and how they are encoded, is its **instruction set architecture** (ISA). The ISA is the contract between the hardware and everyone who writes software for it.

This ISA has eight registers, `r0` to `r7`, each 16 bits wide, and eight instructions. Every instruction is exactly one 16-bit word:

| Op | Instruction | Meaning |
|---|---|---|
| 0 | `add rd, rs, rt` | rd = rs + rt |
| 1 | `sub rd, rs, rt` | rd = rs − rt |
| 2 | `mul rd, rs, rt` | rd = the low 16 bits of rs × rt |
| 3 | `ldi rd, imm` | rd = imm, from −512 to 511 |
| 4 | `ld rd, off(rs)` | rd = memory[rs + off] |
| 5 | `st rt, off(rs)` | memory[rs + off] = rt |
| 6 | `bnz rs, label` | if rs ≠ 0, jump to label |
| 7 | `halt` | stop |

That is enough to compute anything, given enough memory and patience. It has loops (`bnz`), arithmetic, and a way to read and write memory. There is no AND, no shift and no call instruction, and you will feel their absence. Adding them is a stretch task.

Programs and data live in two separate memories: a **program memory** that the CPU only reads, and a **data memory** that it reads and writes. Keeping them apart is called a **Harvard** architecture. Putting both in one memory is called **von Neumann**.

## The assembler

Nobody writes machine code by hand. An **assembler** turns text like `ld r4, 0(r1)` into the word `1001 0000 1000 0000`. It makes two passes over the text: the first notes the address of every label, and the second encodes each instruction, now that it knows where every label points. You write one in Python in this project. It is about 60 lines.

## Datapath and control

Inside, a CPU has two halves.

- The **datapath** is where values flow: the register file, the ALU (arithmetic and logic unit), and the wires and multiplexers between them and the memories.
- The **control** decides, each cycle, which way the multiplexers point and which registers get written.

The **decoder** sits between the two. It reads an instruction word and produces the control signals for it: which registers to read, what the ALU should do, whether to write a register, whether to touch memory, and whether this is a branch.

## Fetch, decode, execute

The CPU runs each instruction through six steps, one state of a state machine per step:

```
FETCH → DECODE → REQUEST → WAIT → EXECUTE → UPDATE → (back to FETCH)
```

| State | What happens |
|---|---|
| FETCH | Ask program memory for the word at `pc`, wait until it arrives, then store it in the instruction register |
| DECODE | The decoder works out what the word means |
| REQUEST | Compute the data address for `ld` and `st` |
| WAIT | `ld` and `st` wait for data memory. Every other instruction waits exactly one cycle |
| EXECUTE | The ALU computes |
| UPDATE | Write the result to a register, then move `pc` on (or branch), or halt |

This is a **multi-cycle** CPU: one instruction takes several clock cycles, and only one instruction is in flight at a time. I modelled the state machine on [tiny-gpu](https://github.com/adam-maj/tiny-gpu) by Adam Majmudar, which uses the same six steps for every thread of a small GPU. You will meet that idea again in module 05.

### Memories with a handshake

Memories are not instant, and their speed varies. So the CPU talks to them with a **valid/ready handshake**: it raises `valid` with an address and holds it, and the memory raises `ready` for one cycle when the word is there. The CPU does not need to know in advance how long a memory takes. It waits.

### The timing contract

Because nothing in this CPU guesses, you can predict exactly how long a program takes:

```
cycles per instruction = Li + 1 + 1 + W + 1 + 1
W = Ld for ld and st, 1 for everything else
```

Here `Li` and `Ld` are the program and data memory latencies. With 1-cycle memories, every instruction takes exactly 6 cycles, and the 8-element dot product takes exactly 378. The tests check your CPU against this formula, to the cycle, with several memory latencies. Hold on to this idea: **a machine whose timing can be predicted exactly is a machine that software can schedule.** That is the subject of Part II.

## What real CPUs add

Six cycles per instruction is slow. A modern CPU core averages several instructions per cycle. It gets there by adding machinery, and almost all of that machinery is about predicting the future.

### Pipelining

Your CPU leaves most of its hardware idle: while it fetches, the ALU does nothing. A **pipeline** overlaps instructions, like an assembly line. Instruction 1 executes while instruction 2 decodes and instruction 3 is fetched. A classic 5-stage pipeline (fetch, decode, execute, memory, write-back) can finish one instruction per cycle.

But instructions depend on each other, and overlapping them causes **hazards**:

- **Data hazards.** `add r1, r2, r3` followed by `sub r4, r1, r5` needs r1 before it has been written. The hardware either **stalls** (waits) or **forwards** the result straight from the ALU output to the next instruction.
- **Control hazards.** After a branch, which instruction should be fetched next? The pipeline does not know until the branch executes, a few stages later.

### Branch prediction

Rather than wait, the CPU **guesses** which way a branch will go and fetches from there. If the guess was wrong, it throws away the work and starts again. Modern predictors are right well over 90% of the time on typical code. They are large, clever tables that learn each branch's history. When they are wrong, the CPU loses many cycles.

### Caches

Main memory (DRAM) takes on the order of a hundred nanoseconds to answer, which is hundreds of cycles. So CPUs keep recently used data in small, fast on-chip **caches**, betting that you will use it again soon (temporal locality) or use its neighbours (spatial locality). A hit takes a few cycles and a miss takes hundreds. **The same load can take 4 cycles or 400, depending on what ran before it.**

### Out-of-order execution

When one instruction waits for a cache miss, the instructions after it that do not depend on it could run. An **out-of-order** core keeps a window of hundreds of instructions and runs each one as soon as its inputs are ready. Register renaming removes false dependencies between them, and a reorder buffer puts the results back in program order. Combine that with branch prediction and you get **speculation**: the CPU executes instructions it is not even sure it should run.

## The point

Look at a die photo of a modern CPU core and most of the area is caches, predictors and out-of-order bookkeeping. The adders and multipliers that do the actual arithmetic are a small fraction. **A CPU spends most of its silicon guessing**, so that one thread of unpredictable code runs fast.

That is the right trade for a web browser. It is the wrong trade for a neural network, whose next billion operations are known before it starts. The rest of the course builds the opposite machine: one that guesses nothing, spends its silicon on arithmetic, and lets software decide everything in advance. Your six-state CPU, with its exact timing contract, is the first step in that direction.

## Rules of thumb

The first three come from taking this CPU to silicon (Part D of the project README).

- **Before you pick a footprint, count the flip-flops.** The Tiny Tapeout top keeps its 16 words of program and 8 of data in 384 flip-flops, and they take most of the area. When I squeezed it into 2×2 tiles, the long wires broke the slew and timing limits. It now uses 3×2 tiles (508 × 225 µm) and a 25 ns clock.
- **Before you let the resizer choose buffers, take sky130's delay cells off its list.** Left alone, it used the delay cells (`clkdlybuf4s*`, `dlymetal6s*`) as fanout buffers and the delay gates (`dlygate*`) for hold fixing. They are deliberately slow: when I hardened this CPU, chains of them added several ns to its critical path and broke the slew limit. Every flow now excludes them in `tools/harden.py`.
- **Keep fanout low and give the slew repair a margin.** The resizer also leaned on the weakest buffers (`buf_1`, `clkbuf_1`), whose output slew breaks the limit at the slow corner once a net is long. A fanout limit of 6 (default 10) and a 30% slew margin (default 20%) kept slew and timing clean at the slow corner, and are the course-wide defaults from here on.
- **Write the timing contract before the state machine.** With a formula like the one above, a test can hold the hardware to it, cycle for cycle. Modules 10 to 12 check their RTL edge for edge against a Python model in the same way.

## Now build it

Go to [projects/02-cpu](../../projects/02-cpu).
