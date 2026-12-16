# 04 · Where non-determinism comes from

Run the same program on the same input twice. On most computers you get the same answer, but not always in the same time. On a GPU, you sometimes do not even get the same answer. In this chapter I trace both kinds of non-determinism to their sources: **timing** (how long the work takes) and **numerical** (what the work produces). In the project you add a cache to module 02's CPU and watch one program's cycle count scatter, then sum one list of numbers a thousand ways and get 125 different results.

## Timing: when the same work takes different times

Module 02's CPU has a timing contract. Every instruction takes `Li + 4 + W` cycles, and with fixed memory latencies you can predict the cycle count of any program exactly. Real processors break that contract in many ways. Every one of them is a mechanism that makes the **average** case faster by reacting to what is happening at run time.

**Caches.** A load that hits takes a few cycles, and a load that misses takes hundreds. Whether it hits depends on everything that ran before: this program, the last one, the operating system, the other process on the same core. I built the project to measure exactly this.

**DRAM refresh.** DRAM stores bits as charge in tiny capacitors that leak, so every row must be rewritten periodically. A DDR4 chip refreshes every 7.8 µs on average and is busy for a few hundred nanoseconds each time. A load that arrives then waits.

**Arbitration and contention.** When two cores, or a core and a DMA engine, want the same memory, bus or cache at once, an **arbiter** picks one and the other waits. How long it waits depends on what the other requester is doing, which the waiting program cannot see.

**Branch prediction and out-of-order execution.** Module 02 described both. A correctly predicted branch costs nothing, and a mispredicted one costs a pipeline flush. The predictor's tables are shaped by history, so the same branch costs different amounts on different runs.

**Interrupts and the operating system.** A timer interrupt, a page fault or a context switch can stop a program at any instruction for microseconds or milliseconds.

**Dynamic frequency.** Modern chips raise and lower their clock with temperature and power. The same cycle count can take different times in seconds.

None of these is a bug. Each buys average speed and pays in **variance**. On a GPU they stack up: thousands of warps contend for caches and memory, and the warp scheduler picks a different order every time.

## Numerical: when the same work gives different answers

Floating-point addition is **not associative**. Near 10⁸, FP32 numbers are 8 apart, so `1e8 + 1` rounds back to `1e8`. Now add the four numbers `1e8, 1, -1e8, 1`:

```
left to right:   ((1e8 + 1) - 1e8) + 1  =  (1e8 - 1e8) + 1         = 1
as a tree:       (1e8 + 1) + (-1e8 + 1) =  1e8 + (-1e8)             = 0
exactly:                                                               2
```

Three orders, three answers. Change the order of a sum and you change which roundings happen, and so the result.

A single thread adding left to right always gets the same answer. Parallel hardware does not add left to right:

- **Reductions.** A sum spread over many threads is added as a tree. Change the number of threads and you change the tree.
- **Split-K.** A long matrix multiply can be cut along its inner dimension, with each core summing one part and the parts added at the end. The library picks how many parts based on the matrix shape and the GPU, so the order changes with both.
- **Atomics.** When thousands of threads each add into one memory location with an atomic add, the additions happen in whatever order the threads arrive. That order changes from run to run.
- **Batch shape.** An inference server batches requests from different users together. A kernel may choose a different reduction strategy for a batch of 3 than for a batch of 64, so your request's result can depend on who else was using the server. Researchers at Thinking Machines showed in 2025 that this lack of **batch invariance** is the main reason large-model inference gives different outputs for the same prompt.

**Integers do not have this problem.** Integer addition is associative, even when it overflows: two's-complement wrap-around gives the same bits in any order. INT8 products summed into a 32-bit integer are exact in any order. That is one reason I build INT8 hardware first in this course.

## Why it matters

For a chatbot, a slightly different answer, or one that arrives 5% later, is harmless. For many other uses it is not.

- **Latency guarantees.** A service promises that 99.9% of requests finish within some time. Variance, not the average, decides whether it keeps that promise. The **tail** latency is set by the unlucky requests: the cache misses, the contention, the refresh.
- **Real-time systems.** A trading engine, a car's perception stack or a robot's control loop has a deadline every cycle. A result that arrives late is a wrong result. Such systems are designed around the **worst-case execution time**, and every cache and arbiter makes the worst case harder to bound and further from the average.
- **Certification.** Standards for safety-critical software, such as DO-178C in avionics and ISO 26262 in cars, require the worst-case timing to be shown, not just measured on a good day. Hardware whose timing depends on history makes that hard to argue.
- **Reproducibility.** Debugging, testing, auditing and comparing models all need the same input to give the same output, bit for bit. A test that passes 99 times out of 100 is not a test.

## What it costs to remove

Each source can be removed, at a price:

| Source | Deterministic replacement | Who pays |
|---|---|---|
| Caches | Scratchpads: memory the program manages explicitly | The compiler, which must place every byte |
| Arbitration | A fixed schedule for every shared resource | The compiler, which must plan every transfer |
| Branch prediction, out-of-order | Static schedules with no data-dependent timing | The compiler, which must find the parallelism |
| DRAM refresh | Refresh at scheduled times, or no DRAM at all (all SRAM) | The memory system, or chip capacity |
| Float reduction order | A fixed order, built into the hardware | Some flexibility in how work is split |

Every row moves a decision from the hardware, at run time, to software, before the program runs. That is the subject of the next module.

## What the project shows

The project measures both kinds of non-determinism on hardware you can see all of. Here is what I got when I ran it.

- Module 02's CPU with no cache runs the dot product in **429 cycles** every time, whatever ran before.
- When I added an 8-line cache, the dot product got slower. `a[i]` and `b[i]` map to the same line and evict each other on every iteration: **463 cycles**, slower than no cache at all. If other programs ran first, the count lands anywhere from 438 to 463.
- With a 16-line cache, a warm run takes **383 cycles** and a cold one 463. After 1,000 different programs, the dot product took 10 different cycle counts.
- 4,096 FP32 numbers summed in 1,000 random orders, as atomics would, give **125 different results**, up to 123 ulps apart. Summed as INT8 products into an integer, every order gives the same answer.

## Rules of thumb

- **Before you add a cache to make something faster, work out which addresses share a line.** When I put an 8-line direct-mapped cache on module 02's CPU, `a[i]` and `b[i]` threw each other out on every iteration, and the dot product took 463 cycles against 429 with no cache.
- **Before you quote one cycle count for code behind a cache, run it after other programs.** My 16-line cache gave 383 cycles warm, 463 cold and 10 different counts after 1,000 programs. A warm run beat no cache, but a cold one was 34 cycles slower. If you need a bound, the bound is the bad case.
- **Before you compare two float results bit for bit, fix the order of the sum, or use integers.** When I summed the same 4,096 FP32 numbers in 1,000 orders I got 125 answers, up to 123 ulps apart. INT8 products into an integer gave one.

## Now build it

Go to [projects/04-nondeterminism](../../projects/04-nondeterminism).

## Sources

- Horace He and Thinking Machines Lab, [*Defeating Nondeterminism in LLM Inference*](https://thinkingmachines.ai/blog/defeating-nondeterminism-in-llm-inference/), September 2025.
- JEDEC, *DDR4 SDRAM standard* (JESD79-4): the average refresh interval, tREFI, is 7.8 µs.
- Goldberg, *What Every Computer Scientist Should Know About Floating-Point Arithmetic*, ACM Computing Surveys, 1991.
