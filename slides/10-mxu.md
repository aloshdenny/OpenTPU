---
marp: true
paginate: true
title: "10 · The MXU"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.72em; }
  pre { font-size: 0.65em; }
---

# 10 · the mxu

an array is not a unit

buffers, a weight switch, a way back to INT8

and a table that says when everything happens

---

## double-buffered weights

active weight: multiplies

shadow weight: loads, while the active one works

module 09 paid drain + load between matrices

now: nothing

---

## the switch rides with the data

a vector reaches PE (k, n) k + n edges late

so the switch can't be a global signal

the first vector of a matrix carries a flag

each PE switches when the flag arrives

next load waits 2N − 2 edges: the flag must cross first

---

## three buffers

| | rows of | written by | read by |
|---|---|---|---|
| W | N × INT8 | host | LOAD_W |
| A | N × INT8 | host, POP | MATMUL, ACC |
| C | N × INT32 | MATMUL, ACC | POP, ACC |

POP writes into A: layer 2 reads layer 1's output in place

TPU v1: 24 MiB of A, 4 MiB of C

---

## four instructions

`LOAD_W a1` → shadow weights

`MATMUL a1 a2 m` → C = A × W

`ACC a1 a2 m` → C += A × W

`POP a1 a2 m` → A = act(requant(C))

two units: weights, stream

---

## back to INT8

q = sat(round(acc × scale / 2^shift))

0.0123 ≈ 25,795 / 2²¹

round half up: −1.5 → −1

not Python's `round`: say which rule, match it exactly

---

## gelu and silu: a table

256 inputs → 256 outputs

computed once in Python, written as a case statement

q stands for q/16: GELU(−0.75) = −3/16

---

## the contract

| | reads | writes | busy |
|---|---|---|---|
| LOAD_W | p+1+j | p+2+j | N |
| MATMUL | p+1+i | p+2N+1+i | m |
| ACC | + C on p+2N+i | p+2N+1+i | m |
| POP | p+1+j | p+4+j | m |

hardware checks one rule. the compiler keeps the rest

---

## the compiler's rules

1. one instruction per edge, in order
2. the unit must be free
3. MATMUL ≥ N after LOAD_W
4. LOAD_W ≥ 2N − 2 after MATMUL
5. read after write, row by row

one edge early is wrong: the table is exact

---

## 32 × 32 on 8 × 8

a MATMUL every 32 edges, loads hidden inside

array streaming 512 of 520 edges

finished after edge **651**: known before it runs

78.5% of peak overall. module 09's way: ~1,012 edges

---

## the small mxu on silicon

N = 4, 16 rows per buffer, clean at 30 ns (path: 26.0 ns)

| | |
|---|---|
| cells | 74,380 (21,572 repair buffers) |
| area | 581,348 µm² |
| power | 82 mW, ~154 pJ / MAC |

buffers + muxes 51% · requantisers 26% · PEs 21%

the array is a fifth of the MXU

---

## four lessons

the slowest path was a rounding add: round after the shift

address decode drives long wires: cap them at 100 µm

the clock pin landed in a corner: pin it

the repair crashed: the cap fixed that too

---

## your turn

```bash
python3 projects/10-mxu/tests/golden.py   # the schedule
make check P=10                           # 42 tests
make check P=10 BENCH=mxu8
make harden P=10 FLOW=mxu4
```
