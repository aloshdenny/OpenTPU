---
marp: true
paginate: true
title: "02 · How a CPU works"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.8em; }
---

# 02 · how a cpu works

eight instructions, six states, and a lot of guessing we will not do

---

## instructions are numbers

- a program is a list of numbers in memory
- opcode: what to do
- the other bits: which registers, which constant
- the **ISA** is the contract between hardware and software

---

## our ISA

| op | instruction | meaning |
|---|---|---|
| 0 | `add rd, rs, rt` | rd = rs + rt |
| 1 | `sub rd, rs, rt` | rd = rs − rt |
| 2 | `mul rd, rs, rt` | low 16 bits of rs × rt |
| 3 | `ldi rd, imm` | rd = −512..511 |
| 4 | `ld rd, off(rs)` | rd = mem[rs + off] |
| 5 | `st rt, off(rs)` | mem[rs + off] = rt |
| 6 | `bnz rs, label` | jump if rs ≠ 0 |
| 7 | `halt` | stop |

8 registers × 16 bits, every instruction one 16-bit word

---

## encoding

```
add r1, r2, r3   →   000 001 010 011 0000
ldi r2, -1       →   011 010 1111111111
ld  r4, 0(r1)    →   100 100 001 0000000
```

top 3 bits: opcode

---

## the assembler

- text → words
- pass 1: where is every label?
- pass 2: encode each line
- ~60 lines of python: **you write it**

---

## datapath and control

- **datapath**: register file, ALU, muxes, memories
- **control**: which mux, which write, this cycle
- **decoder**: instruction word → control signals

---

## six states

```
FETCH → DECODE → REQUEST → WAIT → EXECUTE → UPDATE
```

- one instruction at a time
- a **multi-cycle** cpu
- the shape of tiny-gpu (Adam Majmudar)

---

## talking to memory

- cpu raises **valid** + address, holds it
- memory raises **ready** for one cycle
- the cpu never needs to know how long a memory takes

---

## the timing contract

```
cycles = Li + 1 + 1 + W + 1 + 1     W = Ld for ld/st, else 1
```

- 1-cycle memories: **6 cycles** per instruction
- the 8-element dot product: exactly **378**
- the tests check it, to the cycle

predictable timing → software can schedule it

---

## real cpus: pipelining

- overlap instructions like an assembly line
- 5 stages → up to 1 instruction per cycle
- **data hazards**: stall or forward
- **control hazards**: what comes after a branch?

---

## real cpus: branch prediction

- guess the branch, fetch from there
- right >90% of the time on typical code
- wrong → throw the work away

---

## real cpus: caches

- DRAM: ~100 ns = hundreds of cycles
- keep recent data close
- hit: a few cycles. miss: hundreds
- **the same load: 4 cycles or 400**

---

## real cpus: out of order

- a window of hundreds of instructions
- run each when its inputs are ready
- rename registers, reorder results
- speculation: run what you are not sure you need

---

## the point

most of a modern core is caches, predictors and bookkeeping

the arithmetic is a small corner

**a cpu spends most of its silicon guessing**

---

## the opposite machine

- a neural net's next billion operations are known in advance
- so: guess nothing
- spend silicon on arithmetic
- let software decide everything

this cpu is step one

---

## your turn

```bash
make check P=02                 # 39 tests
make check P=02 BENCH=decoder   # one part at a time
make waves P=02 BENCH=cpu
make harden P=02 FLOW=cpu
```

then: how many cycles does your dot product take, and why exactly that many?
