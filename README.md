# OpenTPU

<p align="center">
  <img src="img/dgx1.jpg" alt="Jensen Huang delivering the DGX-1 to OpenAI" width="600"><br>
  <em>Jensen Huang delivering the DGX-1, the first AI super computer to Elon Musk's OpenAI</em>
</p>

OpenTPU is a free, hands-on course in which you build an AI inference accelerator from a single gate up to a chip layout you could send to a fab.

I have prepared 12 modules. Each module has a short chapter, a slide deck and a project. The project gives you stub RTL with `// TODO`s and a test suite. When the tests pass, you have built that part, and the next module builds on top of it.

By the end of this course, you should be fairly capable of building:

- a 16-bit CPU
- an INT8 MAC and a BF16 FMA
- a systolic array
- a matrix unit (MXU)
- a deterministic control core
- a TPU core with several MXUs

Additionally, you will write a compiler that schedules every cycle ahead of time, run an MNIST MLP and a GPT-2 block on your own RTL with results bit-exact against NumPy, and take the design to GDS on SkyWater's open 130 nm process. Small configurations fit on [Tiny Tapeout](https://tinytapeout.com), so you can get real silicon too.

The idea for OpenTPU is to go into first principles of what exactly is required to build a deterministic chip that does tensor math and makes no decisions of its own. It has no caches, no branch predictor and no arbitration, and every instruction takes a fixed, known time. The compiler (or increasingly, an AI) decides everything before the program runs, so devs know the exact cycle count pre-launch and prefill.

**You need:** to be comfortable with Python. Bonus points if you can digest Verilog!

## Quick start

```bash
# 1. Install Nix (once): https://nixos.org/download  (or use the devcontainer, below)
git clone https://github.com/aloshdenny/OpenTPU.git
cd OpenTPU
nix develop          # the first run downloads the toolchain, which takes a while

# 2. Check that your bench works
make check P=00      # simulate the module 00 project
make harden P=00     # take it all the way to GDS
make view P=00       # open the layout in KLayout
```

No Nix? Open the repository in VS Code and choose **Reopen in Container**. The devcontainer has the same tools.

## The course

| Part | Module | You build | Slides |
|---|---|---|---|
| 0 · Setup | [00 The bench](projects/00-bench) | A counter, from simulation to GDS | [PDF](slides/pdf/00-bench.pdf) |
| I · How computers compute | [01 Bits, gates and numbers](projects/01-numbers) | Adders, plus INT8 and BF16 reference models | [PDF](slides/pdf/01-numbers.pdf) |
| | [02 How a CPU works](projects/02-cpu) | A 16-bit multi-cycle CPU and its assembler | [PDF](slides/pdf/02-cpu.pdf) |
| | [03 The accelerator zoo](projects/03-zoo) | A roofline study of GPT-2 on a CPU, a TPU and a GPU, and a tour of the rest | [PDF](slides/pdf/03-zoo.pdf) |
| II · Determinism | [04 Where non-determinism comes from](projects/04-nondeterminism) | A cache that makes timing depend on history, and FP32 sums in many orders | [PDF](slides/pdf/04-nondeterminism.pdf) |
| | [05 Moving the scheduler into software](projects/05-scheduler) | One dot product on an in-order CPU, a VLIW and a timetable machine | [PDF](slides/pdf/05-scheduler.pdf) |
| III · The tools | [06 SystemVerilog you can synthesise](projects/06-sv) | A FIFO and a UART transmitter, lint- and synthesis-clean, and a five-bug hunt in the waveforms | [PDF](slides/pdf/06-sv.pdf) |
| | [07 From RTL to silicon](projects/07-flow) | Every step of the flow and its reports, then sweep the clock and the utilisation until the FIFO breaks | [PDF](slides/pdf/07-flow.pdf) |
| IV · The accelerator | [08 The MAC and the FMA](projects/08-mac) | Array, Booth and the synthesiser's multipliers in an INT8 MAC, and a BF16 FMA, all bit-exact and hardened | [PDF](slides/pdf/08-mac.pdf) |
| | [09 The PE and the systolic array](projects/09-systolic) | A weight-stationary N×N array with its skew and deskew, against a dot-product array with the same ports, both hardened | [PDF](slides/pdf/09-systolic.pdf) |
| | [10 The MXU](projects/10-mxu) | Double-buffered weights, buffers, LOAD_W/MATMUL/ACC/POP with a fixed latency table, requantisation and a GELU/SiLU table; a 32×32 matmul in exactly 652 cycles | [PDF](slides/pdf/10-mxu.pdf) |
| | [11 A deterministic core](projects/11-core) | Module 02's CPU with a scratchpad, a fixed-latency DMA engine and MXU issue through memory-mapped registers; an INT8 MLP over 32 MNIST digits in exactly 33,525 cycles, bit-exact | [PDF](slides/pdf/11-core.pdf) |
| | [12 The TPU core](projects/12-tpu) | A sequencer of timed instructions, four MXUs, a DMA channel, a mover and a vector unit; GPT-2 small's first block in INT8, bit-exact, in exactly 990,400 cycles with the MXUs 92% busy | [PDF](slides/pdf/12-tpu.pdf) |
| V · Software and silicon | 13 The compiler | A Python DSL that compiles to a cycle-exact schedule | |
| | 14 Signoff and tape-out | A clean signoff and a Tiny Tapeout submission | |
| | 15 Capstone | FP8, sparsity, a KV-cache engine, a larger array... | |

The detailed plan is in [ROADMAP.md](ROADMAP.md). Modules come online in order. Modules 00 to 12 are ready now.

## How a project works

```
projects/NN-name/
├── README.md     the spec: interface, behaviour, timing contract
├── src/          your files to fill in (look for TODO)
├── tests/        the cocotb tests: the grader
├── golden/       the Python reference model (from module 01 onward)
└── flow/         the LibreLane config to harden it
```

`make check P=NN` runs the tests. If you are stuck, the complete reference solution for every project is in [`hw/`](hw). You can read it, but try first.

Every project's top level uses the [Tiny Tapeout](https://tinytapeout.com) pin interface (`tt_um_*`: 8 inputs, 8 outputs, 8 bidirectional pins, clock and reset), so anything you build can go on a shuttle.

## Commands

| Command | What it does |
|---|---|
| `make check P=NN` | Run project NN's tests against your `src/` |
| `make check P=NN IMPL=hw` | Run them against the reference solution |
| `make waves P=NN` | Open the last simulation's waveform in GTKWave |
| `make harden P=NN` | RTL to GDS with LibreLane on sky130 |
| `make view P=NN` | Open the GDS in KLayout |
| `make slides` | Render the decks in `slides/` to HTML |
| `make slides-pdf` | Render them to PDF in `slides/pdf/` |
| `make book` | Build the book in `book/` |

## Contributing

Issues and pull requests are welcome, especially fixes to the chapters and new tests. CI runs every project's tests against `hw/` on every push.

## Why I built OpenTPU

<p align="center">
  <img src="img/verified.jpg" alt="Me celebrating at my laptop after the accelerator's design verified" width="600"><br>
  <em>The moment I had successfully verified my accelerator's design after months of being stuck in development hell. Pic credits: Jazeel, TinkerSpace</em>
</p>

I began curating OpenTPU as an open-source cousin to [SuperFloat](https://github.com/superfloat/superfloat), which has now moved to its own self-maintained repo.

The vision for OpenTPU is to create as simple an entrypoint as possible for early VLSI enthusiasts to tape out. In uni, one of my seniors, who was working on his capstone micro-architecture project, called me up, and we spoke for probably the better part of two hours about why our department should have its own Silicon Club. I think it was mostly fueled by our common spite for childish webapp projects and crappy slideshows.

My personal journey through learning VLSI was jagged. Coming from a CS background, I had absolutely no reason to dig into chip design. It was instead a personal hobby project that piqued my interest in custom accelerators. I was unemployed too, so I had a lot of time to kill. I still remember how I couldn't make sense of any of those YouTube tutorials or the Nix docs on setting up OpenROAD/OpenLane. Then, while scrolling through LinkedIn, I came across a chip designer who had just done their first tapeout.

I read through their blog and immediately felt small. Maybe I should just back out. I think the little ounce of confidence in me is what made me message them. What happened next was a three-month journey of blossoming mentorship that taught me more than a four-year degree would have. It was the definition of locked-in.

I'm grateful that, after two years of conversations, calls and self-learning, I'm able to present a well-documented roadmap for indie devs and hobbyists alike to tinker with their own accelerators for personal development. Have fun, and cheers!

## Licence

Code, RTL and tests: [Apache-2.0](LICENSE). Book and slides: [CC-BY-4.0](LICENSE-CC-BY-4.0). The control CPU's design follows [tiny-gpu](https://github.com/adam-maj/tiny-gpu). See [NOTICE](NOTICE).
