# OpenTPU roadmap


OpenTPU is an open course in the style of Nand2Tetris, without videos. You read a short chapter, go through a slide deck, and then build the part yourself. Each project gives you stub RTL and a test suite, and your part counts as done when its tests pass. Every project builds on the one before. You start with a gate and finish with a hardened GDS of a small, deterministic tensor accelerator that runs a real model bit-exactly against a NumPy reference.

The goal: **a chip that does tensor math for inference and makes no decisions of its own.** The compiler does all the scheduling.

---

## 1. Who it is for and what they finish with

**Audience.** Software engineers and ML engineers who can write Python and want to get into accelerator design, plus EE and CS students who have seen digital logic once. No prior Verilog is needed.

**At the end, a learner has:**
1. Written a small CPU, an INT8 MAC, a BF16 FMA, a systolic array, an MXU, a deterministic control core and a multi-MXU TPU core, all in SystemVerilog and all tested.
2. Written an assembler and a small compiler that schedules every cycle statically, and used it to run an MLP and one transformer block on their own RTL, bit-exactly.
3. Taken their design through RTL to GDS on sky130 with LibreLane, read the timing, area and power reports, and opened their own layout in KLayout.
4. A mental map of CPU, GPU, TPU, LPU, WSE, NPU, DPU and IPU: what each one optimises for and where it puts the scheduler.

---

## 2. The format of every module

Each module is a folder made of these parts:

| Part | What | Format |
|---|---|---|
| Chapter | 10 to 25 minutes of reading: the concepts, a diagram or two, the "why" | Markdown in `book/`, built with mdBook into a static site |
| Slides | 20 to 40 slides covering the same material, for self-study or for running a workshop | Marp Markdown in `slides/`, rendered to HTML and PDF in CI |
| Project | Stub files with `// TODO`, a spec in its README, cocotb tests and a Python golden model | `projects/NN-name/` |
| Check | `make check P=NN` runs the tests and prints pass or fail per unit. A second command prints PPA once the part is hardened | Makefile + cocotb |
| Going further | Optional stretch tasks, such as pipelining it, adding BF16, or halving the area | In the project README |

One rule from Nand2Tetris: **every project uses only the parts you built earlier.** The MXU uses your PE, and the TPU core uses your MXU and the control core.

---

## 3. Curriculum

Five parts, 16 modules. The sizes are estimates for a motivated learner.

### Part 0: Setup

**00. The bench** (1 evening)
- One command gets the whole toolchain: `nix develop`. A devcontainer is the fallback for Windows and for anyone without Nix.
- Tools: Icarus Verilog, Verilator, sv2v, cocotb, GTKWave or Surfer, Yosys, OpenROAD, OpenSTA, Magic, Netgen, KLayout and LibreLane, with the sky130 PDK fetched by ciel.
- Project: simulate a blinking counter, open its waveform, synthesise it, and harden it to GDS. This proves the whole flow works on the learner's machine on day one.

### Part I: How computers compute

**01. Bits, gates and numbers** (1 to 2 evenings)
- Boolean logic, adders, the carry chain, two's complement, fixed point, IEEE floats, BF16, FP8 (E4M3 and E5M2) and INT8 quantisation, plus rounding modes and why rounding happens only once.
- Project: Python golden models for INT8 and BF16 multiply and add, then an RTL ripple-carry and carry-lookahead adder whose critical paths are compared after synthesis.

**02. How a CPU works** (2 to 3 evenings)
- Datapath and control: register file, ALU, PC, decoder and the fetch, decode, execute loop. Then what real CPUs add on top: pipelining, hazards and forwarding, caches, branch prediction, out-of-order execution and speculation.
- The point of the chapter: **a CPU spends most of its silicon guessing, to make one thread fast.**
- Project: a 16-bit, single-issue, multi-cycle CPU with an 8-instruction ISA of our own design, plus a 50-line Python assembler. It runs a dot product. This core comes back in module 11 as the control processor.

**03. The accelerator zoo** (1 to 2 evenings, mostly reading)
- **The roofline model:** arithmetic intensity, and why inference is matmul-bound in prefill and memory-bound in decode.
- **The architectures**, each covering what it optimises, where the scheduling happens and where the data lives:
  - **CPU:** latency, with the hardware scheduling everything.
  - **GPU:** throughput through SIMT. Warps hide latency through oversubscription. Tensor cores.
  - **TPU:** systolic MXUs, weight-stationary, with large on-chip buffers. TPU v1 is a CISC device driven by the host. Later TPUs use BF16 MXUs, several per TensorCore.
  - **LPU (Groq):** statically scheduled functional slices, no caches, all-SRAM, and a compiler that knows every cycle.
  - **WSE (Cerebras):** wafer scale, dataflow cores, and memory next to every core.
  - **IPU (Graphcore):** BSP compute, exchange and sync phases.
  - **NPU:** mobile and laptop inference blocks such as Apple's ANE and Qualcomm Hexagon.
  - **DPU:** two meanings. One is the network and storage offload part, BlueField-style. The other is the FPGA DL overlay, Vitis AI-style.
  - **Neuromorphic and in-memory compute,** briefly.
- Project: no RTL. A Python roofline model that computes operations, bytes and arithmetic intensity for one GPT-2 layer, places it on the roofline of three real chips (Haswell, TPU v1, H100), and decides which one should run prefill and which one decode.

### Part II: Determinism

**04. Where non-determinism comes from** (1 evening)
- Timing non-determinism comes from caches, DRAM refresh, arbitration, branch predictors, OoO execution, interrupts and contention.
- Numerical non-determinism comes from float reassociation, atomics and split-K reductions run in a different order.
- Why this matters for inference: latency SLAs, real-time systems such as trading, autonomy and robotics, bit-exact reproducibility, and certification.
- Project: write a direct-mapped cache for the module 02 CPU, run the same dot product with and without it after 1,000 different programs, and histogram the spread in cycle counts. Then sum the same FP32 vector sequentially, as a tree, split-K and in atomic orders, and count the different results (INT8 sums are the control: one answer in any order).

**05. Moving the scheduler from hardware into software** (2 evenings). This is the core idea of the course.
- A ladder, each rung taking a decision away from the hardware and handing it to the compiler:
  1. Out-of-order superscalar: the hardware discovers parallelism at run time.
  2. In-order pipeline: the hardware still detects hazards and stalls.
  3. VLIW: the compiler packs the parallel operations, and the hardware trusts it.
  4. SIMT lockstep with no divergence: one PC for many lanes, and the compiler handles control flow.
  5. Systolic or static dataflow: data movement becomes part of the wiring.
  6. Fully compiler-scheduled: every unit's every cycle is known before launch, with no stalls, no arbitration and no caches. The program is effectively a timetable.
- What the compiler must now know, and the hardware must now promise: fixed latencies, fixed accumulation order, explicit memory placement, and rounding done once in a fixed place.
- Where this leads: once the machine is fully specified, the programmer can be a compiler or an AI agent. A schedule can be checked exactly and optimised by search. The chapter is closed by an "AI writes the kernel, the simulator proves it" exercise.
- Project: write the same 8-element dot product for rungs 2, 3 and 6 (simulators supplied), predict the cycle count by hand, then check the prediction. In rung 6 the prediction must be exact.

### Part III: The tools

**06. SystemVerilog you can synthesise** (2 evenings)
- The synthesisable subset: modules, `always_ff` and `always_comb`, blocking vs non-blocking, FSMs, parameters and generate. The traps: latches, multi-driven nets and X propagation.
- Simulators: Icarus vs Verilator (event-driven vs compiled), cocotb for Python testbenches, and waveforms in GTKWave and Surfer.
- Project: a parameterised FIFO and a UART TX with cocotb tests, plus style checks (Verilator lint and Yosys synthesis) that fail on latches, multiple drivers and width bugs. Then a bug hunt: five copies of the design, each with one classic bug (blocking assignments, a latch, a counter one bit short, a missing reset, an off-by-one), found in the waveforms on both simulators.

**07. From RTL to silicon** (2 evenings)
- The flow, step by step: Yosys synthesis, then the floorplan, placement, CTS and routing in OpenROAD, then STA in OpenSTA, then DRC and LVS in Magic, KLayout and Netgen, and finally the GDS.
- PDKs (sky130 and gf180) and standard cells. How to read slack, area, utilisation and power reports. LibreLane configs and what each knob does. Nix and why pinned toolchains matter.
- Project: harden the module 06 FIFO (16 × 16 bits) and read every report. Write `ppa.py`, which reads a run's metrics, decides whether it signs off at every corner, bisects for the fastest clock and counts cells in a netlist. Then sweep the clock period and utilisation to find the edge where timing breaks. Open the GDS in KLayout and find the flip-flops.

### Part IV: Building the accelerator

From here on every module produces a block that the next module instantiates.

**08. The MAC and the FMA** (2 to 3 evenings)
- An INT8×INT8 multiplier with INT32 accumulation: array multipliers, Booth encoding and Wallace/CSA trees. How wide the accumulator must be (the overflow maths), and saturation.
- Then a BF16 FMA: alignment, normalisation and round-to-nearest-even.
- Project: an array multiplier (Baugh-Wooley, module 01's full adders), a radix-4 Booth multiplier with a carry-save tree, `mac_int8.sv` able to use either or the synthesiser's own `*`, with saturation or wrap-around, and `fma_bf16.sv`. All bit-exact against the golden models: every INT8 product, and about 70,000 FMA cases aimed at the corners (`±0`, denormals flushed, max values, infinities, NaNs), cancellation and exact ties. Harden all of them and compare area and Fmax.

**09. The processing element and the systolic array** (3 evenings)
- How a PE moves data. Weight-stationary, output-stationary and row-stationary dataflows. The input skew and the output deskew. Reading a systolic array in GTKWave.
- An alternative is the dot-product block (a reduction tree instead of a wavefront), with its latency and area trade-offs.
- Project: `pe.sv`, `skew.sv`, then `systolic_array #(N)` tested at 4×4 and 8×8, and `dot_array #(N)` with the same ports. A cocotb test streams matrices through, tiles a larger matmul, and checks everything against NumPy. Harden both 4×4 arrays and report MACs/mm² and MACs/cycle.

**10. The MXU** (3 evenings)
- The array plus a weight buffer, an activation buffer and accumulator SRAM (flops at first, then an OpenRAM or DFFRAM macro), and a control FSM.
- MXU instructions: `LOAD_W`, `MATMUL`, `ACC`, `POP`. Requantisation (scale, shift, round and saturate back to INT8) and an activation unit (ReLU, plus GELU and SiLU through a small LUT).
- Every instruction has a fixed, documented latency, and that latency table is the contract with the compiler.
- Project: `pe_db.sv` and `array_db.sv` (module 09's array with double-buffered weights), `requant.sv`, and `mxu.sv` running a tiled 32×32 matmul through an 8×8 array in exactly 652 cycles, which the test asserts. `tests/golden.py` holds the latency table as a small scheduler.

**11. A deterministic core: one MXU** (3 evenings)
- The module 02 CPU becomes the control processor. It loses any cache and gains a scratchpad, a DMA engine with fixed latency, and MXU issue.
- There are no interrupts and no data-dependent timing. A cycle-accurate Python simulator of the core is written alongside the RTL, and the two must agree cycle for cycle.
- Project: `dma.sv`, a DMA engine that streams rows to and from a fixed-latency main memory, and `core.sv`, which puts the scratchpad, the DMA and MXU issue on the CPU's data bus as memory-mapped registers. A 784-32-10 INT8 MLP runs over 32 MNIST digits, bit-exact against NumPy, in exactly 33,525 cycles, which the test asserts. The learner also writes `matmul.s` and predicts its cycle count before running it.

**12. The TPU core: several MXUs** (3 to 4 evenings)
- Module 11 showed that a CPU cannot issue fast enough to keep even one MXU busy, so the CPU goes. A sequencer reads 128-bit instructions that each carry their own issue delay, and feeds M MXUs, a DMA channel, an on-chip mover (with broadcast and transpose) and a vector unit (residual add, LayerNorm, causal softmax, a 256-entry table), around a shared on-chip SRAM.
- Bandwidth vs compute and arithmetic intensity, and how to keep every MXU busy every cycle: prefetch, double buffering, port conflicts. A greedy list scheduler against the timing rules.
- Project: `tpu.sv` (parameterised as MXUs × N), `mover.sv` and `vpu.sv`. It runs GPT-2 small's first block (attention and MLP, 32 tokens) at INT8 with fixed-point LayerNorm and softmax, bit-exact against NumPy, in exactly 990,400 cycles, with the MXUs 92% busy. A plot of every unit's utilisation over the run. Several cores, each with its own schedule, are left as an exercise.

### Part V: Software and silicon

**13. The assembler, the compiler and the schedule** (3 to 4 evenings)
- A Python DSL lowers to a scheduled IR and then to machine code. Tiling, operator fusion, buffer allocation and list scheduling against the latency table.
- The output is a timetable that can be checked: the simulator proves that no two operations collide.
- Stretch: an LLM-driven search that rewrites the schedule and keeps it only when the simulator proves it is faster and still bit-exact.
- Project: compile the module 12 workload from a few lines of Python. Beat the hand-written schedule's cycle count.

**14. Signoff and tape-out** (2 to 3 evenings)
- Harden the core as a macro, then the top level hierarchically. Multi-corner STA, DRC, LVS, antenna and IR drop. Gate-level simulation of the netlist using the same cocotb tests.
- Real tape-out routes: Tiny Tapeout (a small configuration fits), ChipFoundry or OpenFrame for the full chip, and gf180 shuttles.
- Project: a clean signoff report for the learner's own TPU, plus a one-page datasheet listing Fmax, area, power, TOPS and TOPS/W, all from their own reports.

**15. Capstone** (open-ended)
- Pick one: an FP8 MXU, a 2:4 sparsity unit, an output-stationary redesign, a KV-cache engine, a bigger array that still meets timing, or a submission to an actual Tiny Tapeout shuttle.

**Total:** roughly 35 to 45 evenings, which is about a semester at part-time pace.

---

## 4. The reference design ("OpenTPU v1")

The learner rebuilds this design across the course. The reference solution lives in `hw/` and is public: if you get stuck, read it.

| Item | v1 choice | Why |
|---|---|---|
| Numerics | INT8 × INT8 → INT32 accumulation, with BF16 in module 08 and as a capstone | Integer accumulation is order-independent, so bit-exactness is easy to teach. BF16 shows why order matters |
| MXU | Weight-stationary 8×8 systolic array (64 MACs), parameterised N | Classic and easy to draw. Matches the TPU lineage |
| Core | 16-bit control CPU (from module 02) with scratchpad, DMA and 1 MXU | Re-uses the learner's own CPU |
| TPU core | 2 to 4 MXUs, a vector unit, shared SRAM | The "many arrays in one core" step |
| Memory | No caches anywhere. Scratchpads and explicit DMA | Determinism |
| Control | Every instruction has a fixed latency, there are no interlocks, and the compiler schedules everything | The thesis of the course |
| Clock target | 50 MHz on sky130 (a 20 ns period) | Comfortable for learners. Faster is a stretch task |
| Tape-out | A small configuration that fits Tiny Tapeout; the full one on OpenFrame-class harnesses | A real path to silicon |

---

## 5. Repository layout

```
OpenTPU/
├── README.md               what this is, quick start, the course map
├── flake.nix  flake.lock   the pinned toolchain (`nix develop`)
├── .devcontainer/          fallback image, the same tool versions
├── Makefile                make check P=08 · make harden P=09 · make slides · make book
├── book/                   mdBook chapters 00–15
├── slides/                 Marp decks 00–15 (rendered to HTML/PDF by CI)
├── projects/
│   └── 08-mac/
│       ├── README.md       spec, interface, latency contract, stretch goals
│       ├── src/            stubs with // TODO
│       ├── tests/          cocotb tests (the grader)
│       ├── golden/         Python reference model
│       └── flow/           LibreLane config for this block
├── hw/                     the reference design (public solutions)
├── sw/
│   ├── asm/                assembler
│   ├── sim/                cycle-exact Python simulator
│   └── compiler/           DSL → schedule → machine code
├── tools/                  check runner, PPA report parser, waveform helpers
└── .github/workflows/      tests on every push, book and slides build, a nightly harden smoke run
```

CI runs every project's tests against `hw/`, so a change that breaks a later module fails right away.

---

## 6. Principles

- **Standard formats only:** INT8 first, then BF16 and OCP FP8. Nothing proprietary.
- **Public ideas, written fresh.** Determinism, compiler-owned scheduling, no caches and fixed-latency instructions come from public work (the TPU papers, Groq's TSP paper, VLIW). Every file in this repository is written for it.
- **Credit.** The module 02 CPU and the SIMT material are modelled on the design of [tiny-gpu](https://github.com/adam-maj/tiny-gpu) by Adam Majmudar: its multi-cycle fetch, decode, request, wait, execute and update FSM. tiny-gpu has no licence, so no code is copied from it. The design is credited in NOTICE and in the chapters.
- **Solutions are public.** `hw/` holds a complete, tested answer for every project.

## 7. Build order for us

| Milestone | Contents | Done when |
|---|---|---|
| M0 skeleton | The README, licence, `flake.nix`, devcontainer, Makefile, CI, and the module 00 project | `nix develop && make check P=00 && make harden P=00` passes on macOS, Linux and WSL |
| M1 foundations | Book, slides and projects for 01 to 05, plus the cycle simulators for the module 05 ladder | Every project's tests pass against the reference solutions |
| M2 tools | Modules 06 and 07 | The FIFO hardens cleanly in CI |
| M3 compute | 08 MAC/FMA, 09 systolic array, 10 MXU | 32×32 matmul bit-exact, with the cycle count asserted |
| M4 core and TPU | 11 core, 12 TPU core, the vector unit | MNIST MLP and the GPT-2 block run bit-exact |
| M5 software | 13 compiler | The compiled schedule beats the hand-written one |
| M6 silicon | 14 signoff, the 15 capstone list, Tiny Tapeout config | Clean signoff report in CI artefacts |
| Launch | Site live, a workshop-ready deck set, contribution guide | One outside person completes 00 to 10 without help |

Each milestone is reviewed by a maintainer before it is merged.

---

## 8. Decisions

| Topic | Decision |
|---|---|
| Licence | Apache-2.0 for code and RTL, CC-BY-4.0 for `book/` and `slides/` |
| Solutions | Public, in `hw/` |
| Slides | Marp Markdown |
| Name | OpenTPU |
| Numerics | INT8 first, BF16 second |
| Tape-out | GDS for everyone, plus a Tiny Tapeout path: every project top level uses the `tt_um_` pin interface from module 00 onward |
| Prerequisites | Comfortable with Python, nothing else |
