# 04 · Where non-determinism comes from

Read [the chapter](../../book/src/04-nondeterminism.md) and [the slides](../../slides/04-nondeterminism.md) first.

You build a data cache for module 02's CPU and measure how it makes one program's running time depend on history. Then you sum one list of numbers in many orders, the ways parallel hardware does, and count the different answers.

`make check P=04` runs 20 tests. The three `nocache` tests pass from the start: they are the baseline, the CPU with no cache, and do not use your code. The other 17 fail until you fill in the TODOs.

The CPU is module 02's reference solution (`hw/02-cpu`), so a bug left in your own CPU cannot affect this module.

## The files

| File | What it is |
|---|---|
| `src/cache.sv` | Yours. The cache. |
| `src/cached_cpu.sv` | Given. Module 02's CPU, with or without the cache. |
| `src/floatorder.py` | Yours. Sums in different orders. |
| `src/spread.py` | Given. Measures the spread once both work. |
| `tests/machine.py` | Given. A Python model of the CPU and cache, cycle for cycle. |

## Part A · The cache

Fill in `src/cache.sv`. It is **direct-mapped** with one 16-bit word per line: the low bits of the address pick the line, and the remaining bits, the **tag**, say which address the line holds. The header comment gives the exact timing:

| Access | The CPU waits |
|---|---|
| read hit | 1 cycle: answered at once, from the line |
| read miss | 2 + L cycles: one to look up, L for memory, then the word is stored in the line |
| write | 2 + L cycles: **write-through**, it always goes to memory. A write that hits also updates the line. A write that misses does not take a line. |

Here L is the memory's latency. The counters `hits` and `misses` count reads only.

Test the cache alone first. The `cache` bench drives it directly, step by step, and says which step went wrong:

```bash
make check P=04 BENCH=cache
make waves P=04 BENCH=cache
```

Then run the whole CPU. Each bench runs the dot product from module 02 cold, then warm (resetting only the CPU, so the cache keeps its lines), then after five other programs, and checks every cycle count against `tests/machine.py`:

```bash
make check P=04 BENCH=cache8
make check P=04 BENCH=cache16
```

## Part B · The order of a sum

Fill in `src/floatorder.py`. Each function adds the same numbers in FP32, in a different order: one thread left to right, a tree like a parallel reduction, split-K, and random orders like atomic adds. Then fill in `exact_sum`, which adds with no rounding at all using Python's `Fraction`, and `ulps_apart`, which measures how far apart two FP32 results are.

`ulps_apart` counts the FP32 numbers between two values. To get it, read each value's 32 bits as an integer, then map negative numbers so that the integers increase with the values they encode. `np.array(x, dtype=np.float32).view(np.uint32)` gives the bits.

```bash
make check P=04          # the python tests run first
```

## Part C · Measure

```bash
cd projects/04-nondeterminism/src
python3 spread.py
```

It runs the dot product after 1,000 different programs with no cache, 8 lines and 16 lines, and prints a histogram of the cycle counts. Then it sums 4,096 FP32 numbers every way you wrote, plus 1,000 atomic orders.

## Questions to answer

1. With 8 lines, the dot product is **slower** than with no cache. Why? Which two addresses fight over each line?
2. Move `b` so that the 8-line cache stops thrashing, without changing the cache. (The test `dot_product_with_b_moved` gives one try: why does it not work for 8 lines?)
3. With 16 lines, the dot product's time ranges from 418 to 463 cycles depending on what ran before. Which program before it gives the fastest time? Write one that does.
4. What is the worst-case time of the dot product with the 16-line cache? Is it ever worse than with no cache? By how much?
5. Split-K with k = 2 landed exactly on the correctly rounded sum, and k = 32 was 14 ulps away. Is k = 2 more accurate in general, or was that luck? Try other inputs.
6. Why do small integers summed in FP32 give one answer in every order, and at what size does that stop?

## Going further

- **A two-way set-associative cache.** Each address can live in either of two lines, with least-recently-used replacement. Does it stop the thrashing? What does it do to the spread?
- **Arbitration.** Put two CPUs on one memory with a round-robin arbiter. Measure how one CPU's dot product time depends on what the other is running.
- **Kahan summation.** Add a compensated sum to `floatorder.py`. Is it closer to the exact sum? Does it give the same answer in every order?
