---
marp: true
paginate: true
title: "05 · Moving the scheduler into software"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.75em; }
---

# 05 · moving the scheduler into software

the core idea of the course

---

## every cycle, one question

which instruction runs now, on which unit?

whatever answers it is the **scheduler**

hardware, compiler, or you

---

## the ladder

1. out-of-order: hardware finds the parallelism
2. in-order: hardware checks and stalls
3. vliw: compiler packs bundles, hardware trusts it
4. simt lockstep: one pc, many lanes
5. systolic: the schedule is the wiring
6. **timetable**: every unit, every cycle, decided before launch

---

## rung 3: vliw

```
ld r1, 0(r0)
ld r2, 8(r0)
ld r4, 1(r0)
mul r3, r1, r2 | ld r5, 9(r0)
```

no interlocks: read too early, get the old value

a cache miss freezes everything

---

## rung 6: a timetable

```
@0   ld   r1, 0(r0)
@1   ld   r2, 8(r0)
@3   mul  r3, r1, r2     ; lands at 6
@6   addi r7, r3, 0
...
@21  st   r7, 16(r0)
```

no pc, no branches, no stalls, no cache

---

## what the hardware must promise

- fixed latencies: a load is 2 cycles, **always**
- explicit memory placement: scratchpads, not caches
- no arbiters: every shared resource is scheduled
- a fixed accumulation order
- rounding in one fixed place

in return: **the exact cycle count, before it runs**

---

## what it costs

- generality: only predictable programs run well
  (neural nets are predictable)
- tolerance: no room for surprises
- compiler effort: the work moves, it doesn't vanish

---

## the dot product, three ways

| | cold | warm |
|---|---|---|
| rung 2, in-order loop | 139 | 83 |
| rung 3, vliw | **150** | **22** |
| rung 6, timetable | 22 | 22 |

vliw: fastest when nothing misses, slowest when everything does

---

## trust vs proof

move one mul a cycle early:

- **rung 3**: runs, returns a wrong sum
- **rung 6**: refused

```
line 7, cycle 2: 'mul r3, r1, r2' reads r2,
but 'ld r2, 8(r0)' (line 5) writes it at cycle 3
```

---

## where this leads

- a schedule can be **proved**, not sampled
- a schedule can be **searched for**: the score has no noise
- the programmer can be a human, a compiler, or an ai

**the ai writes the kernel, the simulator proves it**

---

## your turn

```bash
make check P=05                    # 19 tests
cd projects/05-scheduler/src
python3 run.py inorder dot_inorder.s --trace
python3 run.py static dot_static.s
```

predict first. then run.
