# 09 · The PE and the systolic array

Read [the chapter](../../book/src/09-systolic.md) and [the slides](../../slides/09-systolic.md) first.

You build a processing element (PE), the delay lines that skew and deskew a vector, and an N × N weight-stationary systolic array from them. From outside, the array multiplies a stream of INT8 vectors by a stored INT8 matrix: `y = x W`, with 32-bit results. Then you build a second block with the same ports, made of dot-product units instead of a wavefront, and harden both.

`make check P=09` runs 50 tests:

- **33 simulation tests**, across 10 benches. The PE gets 4,000 random edges, with a 32-bit and a 16-bit partial sum. The delay lines are checked lane by lane. Each array, at 4 × 4 and 8 × 8, gets one vector with its exact latency, the weight-loading order, back-to-back bursts, random bubbles, the extremes, and a tiled matmul checked against NumPy.
- **8 style tests**: module 06's Verilator lint and Yosys synthesis checks.
- **7 model tests**, which check `tests/golden.py` itself against NumPy. They pass before you write anything; the other 43 fail until your modules are written.

The PE uses module 08's multipliers, and the tests take them from `hw/08-mac`, so you do not need your own copies.

## The interface

Both arrays have these ports. Lanes are packed, lane 0 in the low bits.

| Port | Width | Meaning |
|---|---|---|
| `w_load` | 1 | Shift one row of weights in from the top. |
| `w_row` | N × 8 | That row: lane n goes to column n. |
| `x_valid` | 1 | `x` holds a vector this edge. |
| `x` | N × 8 | Lane k is x[k]. |
| `y_valid` | 1 | `y` holds a result this edge. |
| `y` | N × 32 | Lane n is y[n] = Σₖ x[k] · W[k][n], wrapped to 32 bits. |

The contract:

- **Loading.** N edges with `w_load = 1` load W. Send the rows last first: W[N−1], then W[N−2], …, then W[0]. Only load while no activation is in the array.
- **Latency.** Every valid x comes back exactly `LAT` edges later: 2N − 1 for `systolic_array`, 1 for `dot_array`. Nothing else ever sets `y_valid`.
- **Throughput.** One vector per edge, with no gaps needed between them.
- **Don't care.** When `x_valid = 0`, `x` must not matter, and the same goes for `w_row` when `w_load = 0`. The tests put random junk there.

## The files

| File | What it is |
|---|---|
| `src/pe.sv` | Yours. One weight, one multiplier, one adder, three registers. |
| `src/skew.sv` | Yours. N lanes, lane i delayed i edges (or N−1−i). |
| `src/systolic_array.sv` | Yours. Skew, an N × N grid of `pe`, deskew, and the valid bit. |
| `src/dot_array.sv` | Yours. The same ports, with N dot-product units. |
| `src/array_bench.sv` | Given. Flip-flops in front of either array, for hardening. |
| `tests/golden.py` | Given. `Stream`, the array as seen from its ports, and `Systolic`, every register of it. |

## Part A · The PE

Fill in `src/pe.sv`. It has no reset: the header says why.

```bash
make check P=09 BENCH=pe
make check P=09 BENCH=pe_booth   # with module 08's Booth multiplier
make check P=09 BENCH=pe16       # a 16-bit partial sum, which wraps
```

The product must use the weight held *before* the edge. If your PE multiplies by `w_in`, it passes as long as `w_load` is 0 and fails as soon as it is not.

## Part B · The skew

Fill in `src/skew.sv`, a generate loop over the lanes.

```bash
make check P=09 BENCH=skew      # N = 4, lane i delayed i edges
make check P=09 BENCH=deskew    # N = 5, lane i delayed N-1-i edges
```

## Part C · The systolic array

Fill in `src/systolic_array.sv`. Before writing any RTL, run the register-level model and read what it prints:

```bash
python3 projects/09-systolic/tests/golden.py
```

It is a 3 × 3 array with every weight 1. Watch three vectors cross it as diagonal wavefronts, and note on which edge the first result comes out. Then:

```bash
make check P=09 BENCH=array4
make check P=09 BENCH=array8
make check P=09 BENCH=array4_booth
```

If `y_valid` is right but every `y` is wrong, look at `weight_rows_land_in_order` first. To see the wavefront in your own design:

```bash
make waves P=09 BENCH=array4
```

In GTKWave, open `systolic_array`, then `g_row[0].g_col[0].u_pe`, and add `a_out` and `p_out`. Do the same for `g_row[1].g_col[1]` and `g_row[3].g_col[3]`. The same vector reaches each of them one edge later than the last: a diagonal across the waveform.

## Part D · The dot-product array

Fill in `src/dot_array.sv`. The tests are the same, with `LAT = 1`.

```bash
make check P=09 BENCH=dot4
make check P=09 BENCH=dot8
```

## Part E · Silicon

```bash
make harden P=09 FLOW=array4          # 4 x 4 systolic, the synthesiser's multiplier
make harden P=09 FLOW=array4_booth    # 4 x 4 systolic, Booth
make harden P=09 FLOW=dot4            # 4 x 4 dot-product array
```

Each flow's clock is the reference solution's shortest clean period. Find your own edges with module 07's method, as in module 08. Then work out, for each:

- **MACs per cycle** in steady state, and averaged over the `tiled_matmul` test (the test prints it).
- **MACs/mm²**: N² divided by the core area.
- **GMAC/s**: MACs per cycle × Fmax.
- **Energy per MAC**: power × period ÷ N².

Compare them with module 08's single MAC. The chapter has the reference results.

## Questions to answer

1. The tests run a tiled 24 × 12 by 12 × 8 matmul on the 4 × 4 array. Count the edges spent loading weights, streaming and draining. What fraction of the array's peak did it reach? How long would X need to be to reach 90%?
2. The 4 × 4 array declares 1,015 flip-flops and Yosys keeps 839. Which ones does it remove, and why can it? The reference keeps 16, 17, 27 and 32 bits of partial sum in rows 0 to 3. Why does Yosys stop narrowing after row 1?
3. How wide does the partial sum have to be at row k of an N-row array? Make the width a function of k. How many flip-flops does it save at N = 4, and at N = 128?
4. In `systolic_array` the last column's `a_out` goes nowhere. What does synthesis do with those registers?
5. `dot_array` has latency 1 and no skew registers. At what N do you expect it to stop winning, and what would limit it first: the adder tree, the broadcast wires, or the area?

## Going further

- **Double-buffered weights.** Give each PE a second weight register, load the next W into it while the current one is in use, and switch with a signal that travels down the array with the data. The bubbles between matrices disappear. Module 10 needs this.
- **Output-stationary.** Write `os_array.sv`: each PE keeps its own sum, and x flows right while W flows down. Compare the ports, the skew and the PPA.
- **Narrow partial sums.** Use your answer to question 3 and harden again.
