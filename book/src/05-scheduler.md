# 05 · Moving the scheduler into software

Module 04 showed where non-determinism comes from: hardware that decides, at run time, what to do next. In this chapter I take those decisions away from the hardware one at a time and hand them to the compiler. At the end of that ladder is a machine whose program is a timetable: every unit's work on every cycle, fixed before it runs. That is the machine I build with you in the rest of this course, and this chapter is its core idea.

## Scheduling

Every processor has to answer the same question on every cycle: **which instruction runs now, on which unit?** An instruction can run only when its inputs are ready and a unit is free. Something has to work that out. The **scheduler** is whatever does: hardware, the compiler, or the programmer.

Scheduling is hard because the facts it needs, such as when a load will return or which way a branch will go, may not be known until run time. Hardware schedulers see those facts as they happen and react. Software schedulers must know them in advance, so the hardware must make them knowable.

## The ladder

Each rung moves one more decision from the hardware to the compiler.

**1. Out-of-order superscalar.** The hardware fetches several instructions a cycle, looks a few hundred ahead, and runs each one as soon as its inputs are ready, whatever order the program put them in. It renames registers, predicts branches and speculates. It finds parallelism on its own, in any program. This is every modern laptop and phone CPU. It is also the least predictable machine there is.

**2. In-order pipeline.** Instructions issue in program order. The hardware still checks, before each one, that its inputs are ready (an **interlock**) and stalls if they are not. The compiler can help by putting independent work between a load and its use, but the hardware is still the safety net. Module 02's CPU is a simple version of this rung.

**3. VLIW** (very long instruction word). The compiler packs operations that can run together into a **bundle**, one bundle per cycle, with one slot for each unit. The hardware runs each bundle as given and checks nothing. If an operation reads a register too early, it gets the old value. DSPs such as TI's C6000 family work this way. One thing still varies: memory. A cache miss freezes the whole machine, because the compiler's schedule assumed the load would be on time.

**4. SIMT lockstep.** One program counter drives many lanes, as in a GPU warp. If every lane takes the same path, there is one control flow, and the compiler can schedule the lanes' work as one. Branches that differ between lanes are where this breaks down, and where the compiler has to step in.

**5. Systolic and static dataflow.** The data movement itself is fixed in the wiring. In a systolic array each cell passes its data to its neighbour on every clock, so there is nothing to schedule inside the array: the schedule is the circuit. Modules 09 and 10 build one.

**6. Fully compiler-scheduled.** Every unit's work on every cycle is decided before the program starts. There are no caches, only scratchpads whose contents the compiler chooses. Every shared resource has a fixed schedule, so nothing needs arbitration. There are no stalls, because nothing can be late. The program is a **timetable**. Groq's chip, from module 03, is a real example.

## What the hardware must promise

A compiler can write a timetable only if the hardware keeps its side of the deal:

- **Fixed latencies.** Every operation takes the same number of cycles every time. A load is 2 cycles, always. There is no "usually".
- **Explicit memory placement.** The compiler decides what is in on-chip memory and when it arrives. There is no cache guessing on its behalf.
- **No shared resource without a schedule.** If two units share a bus or a memory bank, the timetable says who uses it on which cycle. There are no arbiters.
- **A fixed accumulation order.** Sums are added in an order the compiler knows, so the result is the same on every run (module 04).
- **Rounding in one fixed place.** Where a result is rounded, for example from a wide accumulator down to INT8 or BF16, is part of the design, not a side effect of how the work was split.

In return, the compiler gets something no hardware scheduler can give: **the exact cycle count of the program, before it runs.**

## What it costs

The ladder is not free. Moving down it, you give up:

- **Generality.** An out-of-order CPU runs any program well. A timetable machine runs well only programs whose behaviour is known in advance. Neural networks are such programs: the shapes are fixed, there are no data-dependent branches, and the memory access pattern is known.
- **Tolerance.** Hardware schedulers soak up surprises. A timetable has no room for surprises, so the hardware must not produce any.
- **Compiler effort.** The work does not disappear. It moves to the compiler, which has to find the parallelism, allocate the registers and place every byte. Module 13 builds that compiler.

## The project, in numbers

The project gives you three machines with the same instruction set and the same units: rungs 2, 3 and 6. You write the same 8-element dot product for each, and predict its cycle count by hand before running it. Here is what my reference programs take:

| Machine | Cold cache | Warm cache | What decides the time |
|---|---|---|---|
| Rung 2, in-order loop | 139 cycles | 83 | The hardware's stalls, and the cache |
| Rung 3, VLIW bundles | 150 | 22 | The compiler's packing, and the cache |
| Rung 6, timetable | 22 | 22 | The timetable, and nothing else |

Two things stand out.

**Rung 3 is the fastest machine when nothing misses and the slowest when everything does.** My VLIW program took 22 cycles warm and 150 cold, 11 cycles worse than the plain in-order loop. A miss freezes every unit, and the bundles were packed on the assumption that loads take 2 cycles. A static schedule is only as good as the memory's promise. Rung 6 replaces the cache with a scratchpad, and so keeps the 22 cycles every time.

**Rung 3 trusts the compiler, and rung 6 checks it.** Move one multiply a cycle too early. On rung 3 the program runs and returns a wrong sum: the multiply read a register before its load had arrived. On rung 6 the simulator refuses the timetable and names the line, the register and the cycle on which the value arrives. Because every latency is fixed, a timetable can be **checked completely, before it runs.**

## Where this leads

Once a machine is fully specified, three things become possible.

1. **A schedule can be proved.** The simulator does not sample a few runs and hope. It checks every operation against every rule, and either the timetable is legal or it is not. That is a proof, not a test.
2. **A schedule can be searched for.** Since the cycle count is known exactly, a compiler can try many schedules and keep the fastest. Nothing about the score is noisy.
3. **The programmer can be anyone, or anything.** A human, a compiler, or an AI agent can write the timetable. It does not matter who wrote it, because the simulator checks it. **The AI writes the kernel, and the simulator proves it.** I end the project with an exercise that asks you to try exactly that.

In the rest of the course I build this machine with you: the arithmetic units (module 08), the systolic array (09), the MXU with fixed latencies (10), a core that runs a timetable (11 and 12), and the compiler that writes it (13).

## Rules of thumb

- **Before you pack a static schedule, find out what the memory promises.** My rung 3 bundles assumed every load takes 2 cycles: 22 cycles warm, 150 cold. A static schedule needs a scratchpad under it.
- **Before you run a program, write down how many cycles it will take.** The project makes you do this: within 10% on rungs 2 and 3, and exact on rung 6. On a timetable machine there is nothing else to know, so a wrong prediction means you have misread the machine, not that it was unlucky.
- **Before you debug a wrong answer on a machine that checks nothing, ask whether you could make it check.** A multiply one cycle early gives rung 3 a wrong sum and no error. Rung 6 names the line, the register and the cycle. Fixed latencies are what make that check possible.

## Now build it

Go to [projects/05-scheduler](../../projects/05-scheduler).
