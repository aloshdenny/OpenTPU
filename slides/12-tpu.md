---
marp: true
paginate: true
title: "12 · The TPU core"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.72em; }
  pre { font-size: 0.65em; }
  img { max-height: 470px; }
---


# 12 · the TPU core

module 11's MXU sat idle 62% of the time

the CPU took 54 cycles to say "MATMUL"

so: no CPU

---

## a sequencer instead

a list of 128-bit instructions

each says how many edges to wait after the last one

```
E(i) = E(i-1) + max(wait, 1)
```

a program counter and one 16-bit counter

---

## what it feeds

M MXUs: module 10's, unchanged

a DMA channel: main memory ↔ chip

a mover: rows on chip, broadcast, transpose

a vector unit: add, LayerNorm, softmax, a 256-entry table

all at once

---

## the instruction word

| bits | |
|---|---|
| 15:0 | wait |
| 19:16 | unit: END, MXU, DMA, MOVE, VPU, NOP |
| the rest | the unit's: module 10's 64 bits, rows, counts... |

one unit per edge, at most

---

## memory

| | rows | |
|---|---|---|
| VMEM | shared | where the vector unit works |
| W[k], A[k] | per MXU | through the MXU's host port |
| main | off chip | answers in exactly LAT edges |

a host port: one row in, one row out, per edge

k = 15: every MXU at once

---

## tiles

a T × C tensor: C/N tiles of T rows

token i, tile t → row base + t·T + i

a tile is what MATMUL streams

a token is one row of every tile

---

## the mover

copy a row an edge, VMEM or A → VMEM, W or A

or transpose: N rows in, N columns out

S = Q Kᵀ needs Kᵀ as weights

a transposed block of K is exactly that

---

## the vector unit

| op | |
|---|---|
| ADD | sat8((a·α + b·β + rnd) >> sh): the residual |
| LUT | table[x]: GELU |
| LOADT | fill the table |
| NORM | (x − mean) / std, one token per group |
| SOFTMAX | causal, one query per group |

---

## NORM

pass 1: Σx, Σx²

isqrt40: 20 edges, one bit each

div31: 31 edges, one bit each

pass 2: y = round(16 · (x − mean) / std)

2nt + 59 edges a token: slow, simple, 5% of the work

---

## SOFTMAX

logits in 1/16 steps → exp is a 256-entry table

pass 1: max · pass 2: Σ exp · divide once · pass 3: write

```
p = (EXP[max − l] · ((127 << 24) // Σ) + 2^23) >> 24
```

key j masked when j > q

---

## what the hardware checks

a busy unit → the instruction is dropped, err = 1

that's all

---

## what the program must keep

read a row only after its write

write it only after the reads before

one row per host port per edge

module 10's LOAD_W / MATMUL rules

golden.run() checks all of it, on every edge

---

## scheduling is search

`Scheduler.add(ins)`:

the earliest edge that breaks no rule

in order, greedy, no lookahead

the order you write things in does the rest

---

## GPT-2 in INT8

one block: LayerNorm, 12 heads, proj, LayerNorm, MLP

32 tokens, d = 768

bit-exact against NumPy

cos 0.979 against GPT-2's own float output

---

## the tricks

LayerNorm's weights fold into the next matmul

one scale per tile of N columns: module 10's POP

GELU: the input is INT8, so it's a 256-entry table

softmax: logits in 1/16, exp is a table

---

## the bias tile

one more input tile: [127, 127, ..., 127, 1]

its weights hold the bias

```
bias = 127 · (w0 + ... + w(N-2)) + w(N-1)
```

exact, for any INT32 bias

---

## one matmul job

DMA N weight rows → W[m]

LOAD_W

mover: the input tile → A[m], N rows at a time

MATMUL / ACC

POP, requantised → VMEM

---

## keeping four MXUs busy

prefetch: DMA 2M jobs ahead

LOAD_W one job ahead: its N-edge wait never blocks

input chunks go to the MXU the DMA isn't writing

---

## the run

![](https://raw.githubusercontent.com/aloshdenny/OpenTPU/main/book/src/img/12-utilisation.svg)

---

## 990,400 cycles

MXUs 92% busy · DMA 91% · mover 50% · vector unit 5%

known before it runs

---

## why both at ~90%

weights: 891,648 rows of 8 bytes → ≥ 891,648 edges of DMA

work: 226M MACs ÷ 256 a cycle → ≥ 884,736 edges

each weight row is used by T = 32 tokens

8 rows of DMA = 32 edges of MXU, × 4 MXUs: balanced

---

## arithmetic intensity

64 tokens: the MXUs are the limit

1 token (generating text): the MXUs wait 97% of the time

why inference batches, and why HBM costs what it does

---

## where the other 10% goes

attention: small matmuls, softmax waits

two LayerNorms: nothing starts until they finish

fill and drain at every boundary

module 13: a compiler

---

## the RTL

matches golden.run() on every main-memory access, to the edge

a million edges of GPT-2: under a minute on Verilator

mover: a counter and an N × N buffer

sequencer: a dozen lines

the program is the hard part, and it's data

---

## silicon: tpu2

two 4 × 4 MXUs, the vector unit, 32 rows of VMEM

| | tpu2 | core4 (module 11) |
|---|---|---|
| cell area, synthesis | 1.48 mm² | 0.44 mm² |
| die | 5.0 mm² | 1.15 mm² |
| clock, typical | 30 ns, 26.2 needed | 30 ns, 25.9 |

---

## the surprise

the vector unit: 35% of the area, 5% of the work

a 2,048-flop table and a 26 × 32 multiplier per lane

64-bit everywhere was a third bigger again

the sequencer that replaced the CPU: too small to see

---

## now build it

`projects/12-tpu`

you: the mover, the vector unit, the core

given: the DMA, isqrt, div, the exp table, the MXUs

`make check P=12`
