---
marp: true
paginate: true
title: "11 · A deterministic core"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.72em; }
  pre { font-size: 0.65em; }
---


# 11 · a deterministic core

the MXU needs someone to feed it

module 02's CPU, unchanged

plus a scratchpad, a DMA engine, and nothing that guesses

---

## what is left out

no cache

no interrupts

no instruction that waits

no status register to poll

so: every cycle count is known before the run

---

## memory-mapped I/O

| addresses | what |
|---|---|
| 0x0000 .. SPAD-1 | scratchpad |
| 0xFFC0 .. 0xFFFF | control registers |
| the rest | nothing |

the CPU just stores; the core decides what a store means

---

## negative offsets

keep r0 = 0

`st r1, -1(r0)` writes 0xFFFF

the whole control block, no address to build

---

## a store is an issue

-1 LOAD_W · -2 MATMUL · -3 ACC · -4 POP

-5 DMA → W · -6 DMA → A · -7 A → DMA

the stored value is the first operand

the rest sit in settings: -8 .. -14

a tiled MATMUL: one store

---

## Li + 5, always

the bus answers on the cycle it is asked

every instruction: Li + 5 cycles

a store's edge: S + Li + 3

S: the cycles before it, known in advance

---

## the DMA engine

main memory answers on edge e + LAT, every time

so the DMA needs no handshake

| | rows | free again |
|---|---|---|
| main → W / A | asked g+1+j, written g+1+j+LAT | g + R |
| A → main | read g+1+j, written g+2+j | g + R + 1 |

R rows: R + LAT edges, not R × LAT

---

## real DRAM varies

refresh, row hits, row misses

two ways to stay deterministic:

keep everything in SRAM (Groq)

or buffer to a fixed worst case

the compiler sees a number either way

---

## no status register

polling makes timing depend on the hardware

so the program has to know

---

## the rules

1. a unit is free when you issue to it
2. a read comes after the write it needs
3. a write comes after the old value's last read
4. a row is written before it is read at all
5. module 10's two weight rules

the hardware checks only rule 1: `err`

the rest: a wrong answer, silently

---

## the simulator is the contract

`golden.run()`:

run the CPU, count Li + 5 per instruction

note each issue's edge

list every row read and written, with its edge

check the five rules

compute in issue order

the RTL must agree on every access, to the edge

---

## a compiler in a dozen lines

`pad_until_legal()`:

before each store, insert `add r0, r0, r0`

until the simulator finds no broken rule

the simulator is the oracle

---

## the MLP

784 → 32 (ReLU) → 10, INT8, no biases

96.4% on MNIST (float: 96.5%)

32 digits at a time

layer 1: 98 × 4 tiles of 8 × 8

---

## nothing fits

weights: 3,136 rows · input: 3,136 rows

a buffer: 256 rows

so both stream through the DMA

two W slots, two A slots: double buffering

---

## the loop

for each input block (98):

  prefetch the next block

  for each column tile (4):

    prefetch the next weights

    LOAD_W, MATMUL or ACC

then POP: ReLU, straight into layer 2's layout

---

## the run

171 instructions of program

5,578 executed

**33,525 cycles, bit-exact, 31/32 right**

any 32 digits: the same 33,525

---

## the bug the model missed

the first block DMA'd with 0 rows

the model started its buffers at 0

the block was the blank top-left corner

right answer, from a row never written

the RTL read X

now the model checks rule 4

---

## where the cycles go

| | busy | share |
|---|---|---|
| MXU stream unit | 12,992 | 39% |
| DMA | 6,441 | 19% |
| CPU | 33,468 | 100% |

38% of the array's peak

---

## the CPU is the bottleneck

a tile: 9 instructions, 54 cycles

the MATMUL it issues: 32 edges

more rows? A holds 256, this layout needs 8B

cheaper issue: CISC (TPU v1), VLIW (Groq), a queue

---

## results: core4, 30 ns

| | core4 | mxu4 alone |
|---|---|---|
| area after synthesis | 444,146 µm² | 429,637 µm² |
| cells | 78,026 | 74,380 |
| die | 1.15 mm² | 1.11 mm² |
| DRC, LVS | 0, 0 | 0, 0 |

CPU + scratchpad + DMA + registers: **+3%**

control is cheap; a weak controller costs time, not area

3 slew violations: the clock pin's net, slow corner, by 0.1 ns

---

## build it

`dma.sv`: the engine, edge by edge

`core.sv`: the memory map and the issue

`matmul.s`: a program, and its cycle count, predicted

`make check P=11`
