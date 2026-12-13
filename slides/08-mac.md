---
marp: true
paginate: true
title: "08 · The MAC and the FMA"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.72em; }
  pre { font-size: 0.65em; }
---

# 08 · the mac and the fma

multiply, add, repeat a few billion times

module 09 tiles hundreds of these

---

## multiplying is adding

8 rows of AND gates: cheap

adding 8 rows: everything else

---

## signed: baugh-wooley

the top bit weighs −2⁷

−x·2ᵏ = (1 − x)·2ᵏ − 2ᵏ

→ 14 ANDs become NANDs, plus 2⁸ + 2¹⁵

---

## three multipliers

- **array**: add the rows one by one, 84 full adders. small, slow
- **booth radix-4**: digits −2..2, **4 rows instead of 8**
- **carry-save tree**: 3 numbers → 2, one full adder of delay, any width
- **yosys's own** `a * b`

---

## booth digits

| b[2i+1] b[2i] b[2i−1] | digit |
|---|---|
| 000, 111 | 0 |
| 001, 010 | +1 |
| 011 | +2 |
| 100 | −2 |
| 101, 110 | −1 |

---

## how wide is the accumulator?

| products | bits |
|---|---|
| 1 | 16 |
| 4,096 | 28 |
| 131,071 | 32 |

INT8 × INT8 → INT32: safe up to 131,071 products, worst case

---

## saturate or wrap?

16-bit accumulator, exact sum 16,512

| order | saturate | wrap |
|---|---|---|
| +16384 +16384 −16256 | 16,511 | 16,512 |
| +16384 −16256 +16384 | 16,512 | 16,512 |

wrapping is modular: exact whenever the final sum fits

saturating depends on the order

---

## the fma

a × b + c, **rounded once**

rounding twice differs on 1.4% of random inputs

---

## seven steps

1. unpack: 1.fffffff
2. multiply: 8 × 8 = 16 bits, exact
3. align: shift the smaller, keep guard bits + **sticky**
4. add or subtract
5. normalise: find the leading 1
6. round: nearest, **ties to even**
7. pack, or ∞, or 0, or NaN

---

## where fmas break

- **cancellation**: c ≈ −a·b, the leading 1 falls far
- **ties**: exactly halfway

random inputs: 0.1% ties, 0.0015% deep cancellation

→ aim the tests at them

---

## results

| block | fmax | µm² | pJ / op |
|---|---|---|---|
| mac, yosys `*` | 66 MHz | 11,965 | 53 |
| mac, booth | 50 MHz | 7,875 | 24 |
| mac, array | 46 MHz | 7,856 | 45 |
| bf16 fma | 25 MHz | 14,723 | 67 |

sky130, slow corner, each at its own edge

floating point: 2× slower, 1.9× bigger than the booth MAC

---

## your turn

```bash
make check P=08                    # 32 tests
make check P=08 BENCH=mul_array
make check P=08 BENCH=fma
make harden P=08 FLOW=mac_booth
```
