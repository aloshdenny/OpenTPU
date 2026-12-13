# 08 · The MAC and the FMA

Read [the chapter](../../book/src/08-mac.md) and [the slides](../../slides/08-mac.md) first.

You build two multipliers by hand, an INT8 MAC that can use either of them or the synthesiser's own `*`, and a BF16 fused multiply-add. Every one is checked bit for bit against a golden model in `tests/golden.py`. Then you harden them and compare.

`make check P=08` runs 32 tests, and they all fail until your modules are written:

- **24 simulation tests**, across 8 benches. Each multiplier gets all 65,536 products. The MAC gets random dot products, the extremes, overflow with saturation and with wrap-around, and reset. The FMA gets about 70,000 cases: every combination of 27 special values, random inputs, near-total cancellation, exact ties and overflow.
- **8 style tests**: module 06's Verilator lint and Yosys synthesis checks, on every module.

The array multiplier uses module 01's `full_adder`. The tests take it from `hw/01-numbers`, so you do not need your own copy.

## The files

| File | What it is |
|---|---|
| `src/mul8_array.sv` | Yours. A Baugh-Wooley array of full adders. |
| `src/csa.sv` | Yours. A 3:2 carry-save compressor. |
| `src/mul8_booth.sv` | Yours. Radix-4 Booth digits and a tree of two `csa`s. |
| `src/mac_int8.sv` | Yours. Multiply, accumulate, saturate or wrap. |
| `src/fma_bf16.sv` | Yours. The unpacking is given, and the seven steps are listed. |
| `src/mac_bench.sv`, `src/fma_bench.sv` | Given. Flip-flops around each block, for hardening. |
| `tests/golden.py` | Given. The golden models. |

## Part A · The array multiplier

Fill in `src/mul8_array.sv`. The header comment derives the Baugh-Wooley constant. Check it on paper for 2-bit numbers first: −2 × −2, −2 × 1 and 1 × 1.

```bash
make check P=08 BENCH=mul_array
```

On Icarus this test takes about a minute: 65,536 products through 84 full-adder instances. Verilator takes under a second.

## Part B · Booth and the carry-save tree

Fill in `src/csa.sv`, then `src/mul8_booth.sv`.

```bash
make check P=08 BENCH=mul_booth
```

A wrong digit table fails on about a quarter of all products, and the failure message shows which `a` and `b`. Work out which group of three bits of `b` they share.

## Part C · The MAC

Fill in `src/mac_int8.sv`. Read the header carefully: `clear` starts a new sum with this cycle's product, and `sat` is sticky.

```bash
make check P=08 BENCH=mac          # KIND 0: the synthesiser's a * b
make check P=08 BENCH=mac_array    # KIND 1
make check P=08 BENCH=mac_booth    # KIND 2
make check P=08 BENCH=mac16        # a 16-bit accumulator that saturates
make check P=08 BENCH=mac16_wrap   # and one that wraps
```

## Part D · The FMA

Fill in `src/fma_bf16.sv`. It is the hardest piece of RTL so far. Work in this order:

1. Write the seven steps as Python first, on integers, and compare with `golden.bf16_fma` on a million random triples. When the two agree, translating to SystemVerilog is mechanical.
2. Then the RTL, step by step, using the same names.
3. Run the corner test first. It is the fastest to debug, because each failure names the inputs.

```bash
make check P=08 BENCH=fma
```

A failure prints the inputs as hex: `3b80 * 3f80 + 3f81 gave 3f81, not 3f82`. Decode them with module 01's `bf16_to_float` and work out what the right answer is, and why.

## Part E · Silicon

```bash
make harden P=08 FLOW=mac_builtin
make harden P=08 FLOW=mac_array
make harden P=08 FLOW=mac_booth
make harden P=08 FLOW=fma
```

Each flow hardens a bench: the block between rows of flip-flops, so that its own critical path is what is measured. Each flow's clock is the reference solution's edge, so yours may need longer. Then find each one's edge with module 07's method: a short script that passes your `ppa.find_edge` a function which calls `harden.run_flow("08", "src", "mac_booth", {"CLOCK_PERIOD": p}, tag=f"p{p}")` and reads the run's `final/metrics.json` with `ppa.summary`. Module 07's `sweep.py` shows how. Run the four bisections in parallel threads if your machine has the cores. The chapter has the reference results.

## Questions to answer

1. How many full adders does your array multiplier use, and how many are left after synthesis? (Look at the netlist with module 07's `cell_histogram`.)
2. Which path limits each MAC, the multiplier or the accumulator's adder? Read the slow-corner path and find where the product's bits become the sum's.
3. Retime the MAC: put a register between the multiplier and the accumulator. What does that do to the critical path, the area, and the latency of a dot product?
4. Your FMA's `G` is 3. Try 0, 1 and 2. Do the tests still pass? Can you prove that some G is enough, for BF16?
5. With a 24-bit accumulator, how long a dot product of INT8 values is always safe? And in the worst case where every product is −128 × −128?

## Going further

- **Radix-8 Booth.** Digits from −4 to 4 need the hard multiple 3a. How many partial products are left, and does it pay off at 8 bits?
- **A Dadda tree** for the eight rows of the array multiplier, instead of a ripple per row.
- **Pipelined FMA.** Split it after the multiplier and after the adder. Find the edge again.
