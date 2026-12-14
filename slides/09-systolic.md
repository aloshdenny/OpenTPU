---
marp: true
paginate: true
title: "09 · The PE and the systolic array"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.72em; }
  pre { font-size: 0.65em; }
---

# 09 · the pe and the systolic array

the multipliers are easy

feeding them is the hard part

---

## reuse

X (M × K) times W (K × N): M·K·N MACs

only M·K + K·N numbers in

each x is used N times, each w M times

fetch per MAC → throw the reuse away

---

## the pe

```
            w_in
             │
         ┌───▼───┐
a_in ───►│ w  ×  │───► a_out
         │    +  │
         └───┬───┘
             ▼
           p_out = p_in + a_in · w
```

a weight, an activation, a partial sum: 8 + 8 + 32 flops

no reset: data does not need one

---

## weight-stationary

PE (k, n) holds W[k][n]

x[k] flows right along row k

partial sums flow down column n

bottom of column n: y[n] = Σₖ x[k] · W[k][n]

---

## the skew

row k's partial sum arrives k edges late

so x[k] must go in k edges late

```
after edge  3: [3 2 1]  [2 1 .]  [1 . .]
after edge  4: [. 3 2]  [3 2 1]  [2 1 .]
after edge  5: [. . 3]  [. 3 2]  [3 2 1]   y = [3, 3, 3]
```

a vector becomes a diagonal wavefront

---

## the deskew

column n finishes N + n edges after its x

delay it N − 1 − n more

latency **2N − 1**: 7 at 4 × 4, 255 at 128 × 128

throughput: one vector, N² MACs, every edge

both known before the chip runs

---

## the bubble

weights must not change with data in flight

drain (2N − 1) + load (N) between matrices

busy M edges out of M + 3N − 1

module 10: double-buffered weights

---

## other dataflows

| | stays | moves | example |
|---|---|---|---|
| weight-stationary | weight | x right, sums down | TPU |
| output-stationary | sum | x right, w down | ShiDianNao |
| row-stationary | filter row | inputs, sums | Eyeriss |

---

## the other shape: dot products

N units, each x · column n, an adder tree

latency 1, no skew registers

but: every x[k] drives N multipliers

and the clock waits for log₂ N adders

the systolic clock does not depend on N

---

## results: 4 × 4, sky130, slow corner

| | Fmax | cell area | per MAC | GMAC/s | pJ/MAC |
|---|---|---|---|---|---|
| systolic, yosys `*` | 71 MHz | 125,861 | 7,866 | 1.14 | 65 |
| systolic, booth | 51 MHz | 94,765 | 5,923 | 0.82 | 35 |
| dot-product | 50 MHz | 91,040 | 5,690 | 0.80 | 97 |
| *module 08 MAC* | *66 MHz* | *11,965* | *11,965* | *0.07* | *53* |

a PE is a third smaller than a MAC

at 4 × 4 the dot array is smaller, the systolic one faster

per mm²: all within 5%

---

## why the wavefront wins at scale

systolic critical path: one PE, at any N

dot array: one more adder level per doubling of N

and a broadcast that crosses the whole array

---

## bigger blocks, longer wires

slew at the slow corner: repair margin 30% → 50%

clock root over its load: a buffer every 100 µm

neither showed up in module 08

---

## your turn

```bash
python3 projects/09-systolic/tests/golden.py   # watch the wavefront
make check P=09                                # 50 tests
make check P=09 BENCH=array4
make waves P=09 BENCH=array4
make harden P=09 FLOW=array4
```
