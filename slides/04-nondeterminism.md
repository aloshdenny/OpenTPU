---
marp: true
paginate: true
title: "04 · Where non-determinism comes from"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.75em; }
---

# 04 · where non-determinism comes from

same program, same input

different time. sometimes, different answer

---

## two kinds

- **timing**: how long the work takes
- **numerical**: what the work produces

---

## timing: the usual suspects

- caches: a hit is a few cycles, a miss hundreds
- dram refresh: every 7.8 µs, busy for a few hundred ns
- arbitration: two requesters, one wins, one waits
- branch prediction, out-of-order: shaped by history
- interrupts, the os, clock frequency

each buys **average speed** and pays in **variance**

---

## numerical: float addition is not associative

near 10⁸, fp32 numbers are 8 apart

```
((1e8 + 1) - 1e8) + 1   = 1
(1e8 + 1) + (-1e8 + 1)  = 0
exactly                 = 2
```

---

## parallel hardware changes the order

- reductions: a tree whose shape depends on thread count
- split-k: the library picks the split per shape and gpu
- atomics: whoever arrives first adds first
- batch shape: your answer depends on who else is on the server

---

## integers don't care

integer addition is associative, even with wrap-around

int8 products into an int32: **any order, same bits**

one reason we build int8 first

---

## why it matters

- tail latency: the slow 0.1% sets the promise
- real time: a late answer is a wrong answer
- certification: show the worst case, don't measure it
- reproducibility: a flaky test is not a test

---

## what the project measures

| | dot product cycles |
|---|---|
| no cache | **429**, every time |
| 8 lines, a and b collide | 463: slower than no cache |
| 16 lines, cold / warm | 463 / 383 |
| 16 lines, after 1,000 other programs | 10 different counts, 418 to 463 |

and 4,096 fp32 numbers, 1,000 orders: **125 different sums**

---

## removing it costs something

| source | replacement | who pays |
|---|---|---|
| caches | scratchpads | the compiler places every byte |
| arbitration | a fixed schedule | the compiler plans every transfer |
| prediction, ooo | static schedules | the compiler finds the parallelism |
| float order | a fixed order in hardware | flexibility |

every row moves a decision from hardware to software

**that's module 05**

---

## your turn

```bash
make check P=04                  # 20 tests
make waves P=04 BENCH=cache16
cd projects/04-nondeterminism/src && python3 spread.py
```

then: why is the 8-line cache slower than no cache at all?
