---
marp: true
paginate: true
title: "01 · Bits, gates and numbers"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.8em; }
---

# 01 · bits, gates and numbers

how a circuit adds, and what the numbers mean

---

## an accelerator does one thing

multiply, then add

billions of times a second

so first: how does a circuit add?

---

## gates

| gate | 1 when | verilog |
|---|---|---|
| not | input is 0 | `~a` |
| and | both are 1 | `a & b` |
| or | either is 1 | `a \| b` |
| xor | they differ | `a ^ b` |

every gate takes time: **the longest path sets the clock**

---

## adding on paper

```
    carry  1 1 1
    a        1 0 1 1   (11)
    b      + 0 1 1 1   ( 7)
           ---------
           1 0 0 1 0   (18)
```

one column = one **full adder**

---

## the full adder

- `sum  = a ^ b ^ cin`
- `cout = (a & b) | (cin & (a ^ b))`

three bits in, two bits out

---

## ripple carry

- chain N full adders
- small: ~5 gates per bit
- slow: bit 31 waits for bits 0..30
- delay grows **linearly** with N

---

## carry lookahead

- generate `g = a & b`: this bit makes a carry
- propagate `p = a ^ b`: this bit passes one on
- `c2 = g1 | p1·g0 | p1·p0·c0`, with no chain
- in 4-bit blocks, then chained or in a tree

more gates, less delay

---

## the trade

**speed costs area**

you will measure exactly how much

(and see what the synthesis tool does with `a + b`)

---

## two's complement

| pattern | unsigned | signed |
|---|---|---|
| `0111 1111` | 127 | 127 |
| `1000 0000` | 128 | −128 |
| `1111 1111` | 255 | −1 |

the top bit weighs −128, and **the same adder** does both

---

## overflow

- 100 + 100 in 8-bit signed → **−56** (wraps)
- or **saturate**: clamp to 127
- neural nets saturate: stuck at 127 hurts less than flipping to −128

---

## fixed point

- an imaginary binary point inside an integer
- 4 fractional bits: raw 24 = 24 / 16 = **1.5**
- integer hardware + shifts = cheap
- range and precision fixed at design time

---

## INT8 quantisation

```
q = saturate(round(x / scale))      x ≈ q × scale
```

- far smaller and cheaper than FP32 multiply
- a quarter of the bandwidth
- why most inference silicon is INT8

---

## how wide is the accumulator?

- one product: (−128)·(−128) = 16384 → **16 bits**
- n products → about log₂ n more bits
- so accumulators are usually 32 bits
- you will compute the exact number

---

## floating point

sign × significand × 2^exponent

| format | exp | mant | max |
|---|---|---|---|
| FP32 | 8 | 23 | 3.4e38 |
| FP16 | 5 | 10 | 65504 |
| **BF16** | 8 | 7 | 3.39e38 |
| FP8 E5M2 | 5 | 2 | 57344 |
| FP8 E4M3 | 4 | 3 | 448 |

---

## reading a pattern

- exponent stored **biased** (minus 127 for BF16)
- normals have a **hidden 1**: 7 stored bits, 8 bits of precision
- exponent 0 → zero or subnormal
- all ones → inf / NaN (E4M3: only S.1111.111 is NaN)

---

## why BF16

- the top half of FP32
- same range, less precision
- range matters more than precision for AI
- BF16 ↔ FP32 is nearly free

---

## rounding

- round to nearest, **ties to even**
- 2.5 → 2, 3.5 → 4
- no upward drift over millions of adds
- **round once**, at the end

---

## our rules

- RNE, rounded once
- subnormals flush to zero
- too big → inf, too small → 0
- NaN in → NaN out (0x7FC0)

the same rules hold until the end of the course

---

## your turn

```bash
make check P=01                   # 70 tests: python and rtl
make check P=01 BENCH=rca32       # one bench at a time
make harden P=01 FLOW=rca32
make harden P=01 FLOW=cla32
make harden P=01 FLOW=builtin32
```

which adder wins, by how much, and what did it cost?
