# 03 · The accelerator zoo

There are dozens of AI chips: GPUs, TPUs, LPUs, wafer-scale engines, IPUs, NPUs. They all do the same arithmetic, which is matrix multiplication. They differ in two decisions: **where the data lives**, and **who decides what happens on each cycle**. This chapter gives you one tool for comparing them, the roofline model, and then tours the zoo with those two questions in hand. In the project you put one layer of GPT-2 on the roofline of three real chips and see which one should run which half of inference.

## Two numbers per chip

Any chip can be described, to a first approximation, by two numbers:

- **Peak compute**, in operations per second. Chip makers count one multiply-accumulate as **two** operations, and so does this course.
- **Memory bandwidth**, in bytes per second from off-chip memory (DRAM).

And any piece of work by two more:

- the **operations** it needs, and
- the **bytes** it must move to and from memory.

Divide one by the other and you get the work's **arithmetic intensity**:

```
intensity = operations / bytes        (op/B)
```

## The roofline

A program runs no faster than the chip can compute, and no faster than memory can feed it:

```
attainable = min(peak, bandwidth × intensity)
```

Plot attainable performance against intensity, on log scales, and you get a roof. It rises along a slope (memory-bound: the arithmetic units sit waiting for data) and then flattens (compute-bound: memory keeps up and the arithmetic units are the limit). The corner is the **ridge point**:

```
ridge = peak / bandwidth
```

Work to the left of the ridge is **memory-bound**, and work to the right is **compute-bound**. A faster multiplier does nothing for memory-bound work. Neither does more bandwidth for compute-bound work.

**TPU v1** shows how far apart the two can be. It does 92 × 10¹² operations a second with 34 × 10⁹ bytes a second of DRAM bandwidth, so its ridge is at 92e12 / 34e9 ≈ 2,700 op/B. Each byte that comes in must be used in 2,700 operations, or the matrix unit idles. (The TPU paper counts a MAC as one operation, so it quotes the ridge as 1,350. Same chip, different convention.)

## A matrix multiply on the roofline

Multiply an m × k matrix of activations by a k × n weight matrix:

- operations: 2 × m × k × n
- weight bytes: k × n × s, where s is the bytes per number (1 for INT8, 2 for BF16)

If the activations stay on chip and only weights come from memory, the intensity is

```
2mkn / (kns) = 2m / s
```

**The intensity is set by m, the number of rows that share each weight.** In a transformer, m is the number of tokens processed together. Every weight that is fetched is used once per token in the batch, and nothing else changes it: not the size of the model, not the size of the layer.

## Prefill and decode

A language model answers a prompt in two phases.

- **Prefill** reads the whole prompt at once. With a 1,024-token prompt, m = 1,024, and in INT8 the intensity is about 2,048 op/B.
- **Decode** generates the answer one token at a time. Each step has m = 1 per sequence, so the intensity is about 2 op/B in INT8 and 1 in BF16.

Decode sits far to the left of every chip's ridge point. On every chip ever built, generating one token for one user is memory-bound: the time per token is the time to read the weights. That single fact shapes the whole industry. Batching many users' decode steps together raises m and helps, up to a point. Attention reads each user's own **KV cache** (the keys and values of the tokens already seen), and no amount of batching shares that.

## GPT-2 on three chips

The project builds this table. It is GPT-2 small (124 M parameters, 12 layers) in INT8, with a 1,024-token prompt and every tensor moved exactly once: the best case.

| | Haswell CPU | TPU v1 | H100 SXM |
|---|---|---|---|
| Year | 2014 | 2015 | 2022 |
| Peak INT8 (dense) | 2.6 T op/s | 92 T op/s | 1,979 T op/s |
| DRAM bandwidth | 51 GB/s | 34 GB/s | 3,350 GB/s |
| Ridge point | 51 op/B | 2,706 op/B | 591 op/B |
| Prefill, 1,024 tokens | 81.8 ms | 2.92 ms | 0.107 ms |
| Decode, 1 user | 489 tokens/s | 326 tokens/s | 32,128 tokens/s |
| Decode, 256 users | 2,265 tokens/s | 1,729 tokens/s | 170,337 tokens/s |

Three things stand out.

1. **TPU v1 loses to the CPU at decode.** It has 35 times the compute and two-thirds of the bandwidth. Decode cares only about the bandwidth. TPU v1 was designed in 2013 for the models of its day, which ran at large batch sizes and high intensity. Its own paper says that GDDR5 memory would have tripled its speed.
2. **TPU v1 is memory-bound even in prefill.** 2,048 op/B is still below its ridge of 2,706, so it needs batches of at least 1,353 tokens to keep its 65,536 multipliers busy.
3. **The H100's advantage in decode is its memory.** 3.35 TB/s of HBM is 100 times TPU v1's DRAM. That is where much of a modern GPU's cost, and power, goes.

The lesson for a chip designer: **decide which half of inference you are building for.** Prefill wants compute. Decode wants bandwidth, or the weights kept on chip, so that no DRAM is in the way at all.

## The zoo

Now the tour. For each architecture I'll ask the two questions: where does the data live, and who decides what happens on each cycle?

| | Data lives in | Scheduled by |
|---|---|---|
| CPU | DRAM, behind several levels of cache | Hardware, every cycle: prediction, out-of-order, speculation |
| GPU | HBM, behind caches and per-core shared memory | Hardware warp schedulers, plus the programmer's tiling |
| TPU | HBM or DRAM, staged in large software-managed buffers | The compiler, plus a host or core issuing coarse instructions |
| LPU (Groq) | On-chip SRAM only | The compiler, down to the cycle |
| WSE (Cerebras) | SRAM next to every one of ~900,000 cores | Dataflow: cores fire when their data arrives |
| IPU (Graphcore) | SRAM in each tile | Bulk-synchronous phases: compute, sync, exchange |
| NPU | Shared phone or laptop DRAM, plus local SRAM | A driver and firmware compiling for a fixed engine |

### CPU

Module 02 covered it. A CPU is built for **latency on one thread of unpredictable code**. Most of its silicon goes to caches, branch predictors and out-of-order machinery. Its arithmetic, even with wide vector units, is a small part of the die. Its ridge point is low, which means it rarely starves for data, because it has little arithmetic to feed.

### GPU

A GPU is built for **throughput**. Thousands of threads run the same program on different data, grouped into **warps** of 32 that execute in lockstep (SIMT: single instruction, multiple threads). When one warp waits on memory, the scheduler switches to another that is ready, at no cost. A GPU hides latency by having far more work in flight than it can run at once, which is **oversubscription**. **Tensor cores** are small matrix-multiply units inside each core, added in 2017. Today they supply nearly all of a GPU's AI performance. The scheduling is dynamic, and so is the timing: the same kernel can take different times on different runs.

### TPU

Google's TPU is built around a **systolic array**: a grid of multiply-accumulate cells that pass data to their neighbours on every clock. TPU v1 has one 256 × 256 array of INT8 multipliers. Each weight is loaded once and stays in its cell (**weight-stationary**), and activations flow through. A 24 MiB on-chip buffer, managed by software rather than as a cache, holds the activations. The chip has no instruction fetch of its own. A host CPU sends it about a dozen coarse, CISC-style instructions such as "read weights" and "multiply a batch". Later TPUs train as well as infer: they use BF16, HBM, 128 × 128 arrays, and several of them per core. Modules 09 to 12 build this machine.

### LPU (Groq)

Groq's chip takes determinism as far as it goes. It has **no caches, no arbiters and no DRAM**: all 220 MiB of memory is on-chip SRAM. Its functional units are laid out in slices that data streams across, and the compiler schedules every unit, every cycle, so it knows the exact runtime of a program before running it. A model that does not fit in one chip's SRAM is spread across many chips, which are connected by links that are also scheduled by the compiler. The cost is capacity: a large model needs hundreds of chips. The gain is that decode never waits on DRAM, and latency is the same on every run. Modules 04 and 05 are about why that matters, and how.

### WSE (Cerebras)

Cerebras builds one chip from a whole silicon wafer: about 900,000 small cores, each with its own SRAM right beside it, 44 GB in total on the third generation. Cores send data to their neighbours over an on-wafer mesh, and a core computes when its inputs arrive (**dataflow**). Because memory sits next to every core, on-chip bandwidth is enormous. Making a wafer-sized chip work means routing around the defects that every wafer has, and cooling and powering it as one part.

### IPU (Graphcore)

Graphcore's IPU splits the chip into over a thousand **tiles**, each a small processor with its own SRAM, and runs in **bulk-synchronous parallel** (BSP) steps. First every tile computes on its own memory. Then all tiles synchronise. Then they exchange data over a fabric whose traffic the compiler planned in advance. The phases repeat. Like Groq, the IPU keeps models in on-chip SRAM, and the compiler plans communication ahead of time.

### NPU

An NPU is the AI block inside a phone or laptop chip: Apple's Neural Engine, Qualcomm's Hexagon, the NPUs in recent PC processors. It has a power budget of a few watts. It shares DRAM with the CPU and GPU, so decode on it is bandwidth-bound exactly as in the table above. NPUs favour INT8 and INT4, a fixed set of supported operations, and a vendor compiler that maps a network onto them.

### DPU

The name means two different things. In data centres, a **DPU** (data processing unit) is a network card with its own processors, such as NVIDIA's BlueField. It offloads networking, storage and security from the server's CPU and does no AI. In FPGA tools, the **DPU** in AMD's Vitis AI is a configurable neural-network engine placed on an FPGA, driven by instructions that a compiler generates. If someone says "DPU", ask which one they mean.

### Neuromorphic and in-memory compute

Two further branches, briefly. **Neuromorphic** chips such as Intel's Loihi and IBM's TrueNorth compute with spikes: events that travel only when something changes, which saves power on sparse, time-varying signals. **In-memory compute** does the multiply inside the memory array itself, for example by summing currents along an analog crossbar, so that weights never move at all. Both remove the memory wall at its source. Both trade away precision or programmability, and neither runs mainstream transformers today.

## Where OpenTPU sits

In the rest of the course you'll build a TPU-style machine: systolic arrays fed from software-managed SRAM, INT8 first and then BF16. Like Groq's chip, it is scheduled entirely by its compiler. Nothing in it guesses, and every program's cycle count is known before it runs. Module 02's CPU, with its exact timing contract, already works this way. Part II explains why I wanted determinism and what it costs. Part IV builds the hardware.

## Rules of thumb

- **Before you compare two chips, check how each one counts operations.** This course counts a MAC as two, the TPU paper counts it as one, and that alone moves TPU v1's ridge from about 2,700 op/B to 1,350.
- **Before you add compute, decide which half of inference you are building for.** Decode sits at about 2 op/B in INT8, far left of every ridge. TPU v1 has 35 times the Haswell's compute and still loses to it at decode.
- **Before you trust a peak figure, find the batch and the sparsity behind it.** TPU v1 needs prefill batches of at least 1,353 tokens to keep its 65,536 multipliers busy, and NVIDIA's listed INT8 and BF16 rates assume 2:4 sparsity, so the dense rates are half.

## Sources

- Jouppi et al., *In-Datacenter Performance Analysis of a Tensor Processing Unit*, ISCA 2017. [arXiv:1704.04760](https://arxiv.org/abs/1704.04760). Haswell and TPU v1 figures from its Table 2.
- NVIDIA, *H100 Tensor Core GPU datasheet*. Dense INT8 and BF16 rates are half the listed figures, which assume 2:4 sparsity.
- Abts et al., *Think Fast: A Tensor Streaming Processor (TSP) for Accelerating Deep Learning Workloads*, ISCA 2020, and Groq's ISC 2020 workshop slides: 220 MiB of on-chip SRAM, about 750 INT8 TOPS.
- Cerebras, *WSE-3 announcement*, March 2024: 900,000 cores, 44 GB of on-chip SRAM.
- Williams, Waterman and Patterson, *Roofline: An Insightful Visual Performance Model for Multicore Architectures*, CACM 2009.

## Now build it

Go to [projects/03-zoo](../../projects/03-zoo).
