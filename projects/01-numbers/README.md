# 01 · Bits, gates and numbers

Read [the chapter](../../book/src/01-numbers.md) and [the slides](../../slides/01-numbers.md) first.

This project has two halves:

1. **The reference models, in Python** (`src/formats.py`). These are exact models of two's complement, fixed point, INT8 quantisation, BF16 and FP8. Every piece of hardware you build later is tested against them, so they have to be exactly right.
2. **Adders, in SystemVerilog**: a full adder, a ripple-carry adder and a carry-lookahead adder. You then take both adders to silicon and measure what speed costs.

`make check P=01` runs 70 tests: 62 on the Python and 8 on the RTL. They all fail until you fill in the TODOs.

## Part A · The reference models

Fill in every function marked `TODO` in `src/formats.py`, in this order. The docstring above each one says exactly what it must return.

| Functions | What they do |
|---|---|
| `to_twos`, `from_twos`, `saturate`, `round_half_even` | Signed integers and rounding |
| `to_fixed`, `from_fixed` | Fixed point |
| `quantize_int8`, `dequantize_int8`, `int8_dot`, `acc_bits` | INT8 quantisation, and how wide an accumulator must be |
| `bf16_to_float` | Decode a BF16 pattern |
| `_round_to_bf16` | Round an exact value to BF16, once, ties to even. Most of this part depends on it |
| `float_to_bf16`, `bf16_mul`, `bf16_add` | BF16 encode, multiply and add, using integer operations on the fields |
| `e4m3_to_float` | Decode an FP8 E4M3 pattern |

`fields`, `pack` and `_classify` are given.

Run only the Python tests with:

```bash
cd projects/01-numbers/src && python3 -m pytest ../tests/test_formats.py -x
```

`-x` stops at the first failure. Fix them one at a time.

**How the tests know you are right.** The BF16 tests never trust a shortcut. They compute every expected result with exact fractions and round it by brute force, then compare. `bf16_to_float` is checked on all 65,536 patterns. The arithmetic is checked on tens of thousands of random cases plus every pairing of zeros, infinities, NaN, subnormals and the largest and smallest normals.

**Rules** (also at the top of `formats.py`): round to nearest with ties to even, rounded once; subnormal inputs read as zero; tiny results become a signed zero; huge results become infinity; NaN gives `0x7FC0`.

## Part B · Adders

Fill in, in this order:

1. `src/full_adder.sv`: two `assign`s.
2. `src/rca.sv`: a `generate` loop of N full adders.
3. `src/cla.sv`: the four carry equations in `cla4`, then a `generate` loop of `cla4` blocks in `cla`.

Do not use `+` on the data in `rca` and `cla`. Using it would let the synthesis tool choose the adder, which defeats the experiment.

`src/adder_bench.sv` (registers around an adder, for timing) and `src/tt_um_opentpu_adder.sv` (an 8-bit adder on the Tiny Tapeout pins) are given.

| Bench | What it tests |
|---|---|
| `full_adder` | All 8 rows of the truth table |
| `rca4`, `cla4` | Every one of the 512 sums of two 4-bit numbers and a carry |
| `rca32`, `cla32` | 2,000 random 32-bit sums, plus a carry that has to ripple from every bit to the top |
| `tt` | The 8-bit adder through the Tiny Tapeout pins |

Run one bench with `make check P=01 BENCH=rca32`. To see a carry ripple, run `make waves P=01 BENCH=rca4` and look inside `bit_[0]` to `bit_[3]`.

## Part C · Measure

Each flow wraps a 32-bit adder in registers and hardens it on sky130 with a 10 ns clock, on the same die and with the same settings:

```bash
make harden P=01 FLOW=rca32       # your ripple-carry adder
make harden P=01 FLOW=cla32       # your carry-lookahead adder
make harden P=01 FLOW=builtin32   # a + b: the synthesis tool picks the adder
```

At the end of each run, and again with `make report P=01 FLOW=...`, you get the PPA. For each adder, note:

- **the area after synthesis**: the logic as Yosys built it, before anything was added to fix timing;
- **the setup slack at the typical and slow corners**: the register-to-register path through the adder is the critical path, so `10 ns − slack` is roughly how long your adder takes at that corner;
- **the final cell area**, after OpenROAD has placed, buffered and resized cells to try to meet timing.

The slow corner (slow transistors, 100 °C, 1.60 V) is the one a real chip must pass. Negative slack there means the design does not work at 100 MHz.

## Questions to answer

- How much faster is the CLA than the RCA, and how much more area did it cost after synthesis? Is the trade worth it at 32 bits? What about at 8?
- Compare each adder's area after synthesis with its final area. One of them grew far more than the others. Which one, and why? (Hint: what does a tool do to a path that misses timing?)
- Compare both with `builtin32`. What did the synthesis tool build? (The netlist is in `build/01-numbers/src/flow-builtin32/runs/*/06-yosys-synthesis/`.) Did it leave your ripple chain alone?
- `acc_bits(256)` is 24. Why would you still build a 32-bit accumulator?
- BF16 and FP16 are both 16 bits wide. For an 8-bit significand, how many bits does a BF16 multiplier's significand product need, and what about FP16 (11-bit significand)? Which multiplier is smaller?
- Why does `bf16_add` need far more care than `bf16_mul`? (Think about what happens when the two exponents are far apart, and when the two operands nearly cancel.)

## Going further

- Write a **Kogge–Stone** prefix adder (lookahead all the way up, as a tree) and add a flow for it. Where does it land on area versus delay?
- Rewrite `bf16_add` the way hardware does it: keep only 3 extra bits (guard, round and sticky) instead of shifting by up to 253 places. It must still pass every test.
- Add `e5m2_to_float` and `float_to_e4m3` (saturating to ±448 instead of overflowing to infinity, as the OCP spec allows).

Stuck? The reference solution is in [`hw/01-numbers`](../../hw/01-numbers).
