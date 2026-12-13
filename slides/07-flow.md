---
marp: true
paginate: true
title: "07 · From RTL to silicon"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
  table { font-size: 0.72em; }
  pre { font-size: 0.6em; }
---

# 07 · from rtl to silicon

one command, about 75 steps

every step leaves a report

---

## the flow

| step | tool | the fifo, at 10 ns |
|---|---|---|
| synthesis | yosys | 763 cells, 11,525 µm² |
| floorplan, power grid | openroad | 181 × 192 µm die |
| placement + repair | openroad | 166 buffers on 41 nets |
| clock tree | openroad | 273 flip-flops, 3 levels, 0.26 ns skew |
| timing repair | openroad | 521 hold buffers |
| routing | openroad | 34 mm of wire, 9,204 vias |
| signoff sta | opensta | 9 corners |
| drc, lvs | magic, klayout, netgen | 0, 0 |

---

## 43% of the area came after synthesis

| class | cells | µm² |
|---|---|---|
| flip-flops | 273 | 5,807 |
| logic | 469 | 5,639 |
| repair buffers | 729 | 3,649 |
| clock tree | 55 | 805 |
| taps | 416 | 520 |

---

## standard cells

`sky130_fd_sc_hd__dfxtp_2`

- **df**: d flip-flop
- **x**: no reset or set
- **t**: true output (q) only
- **p**: rising edge
- **_2**: drive strength

rows 2.72 µm tall, like books on a shelf

---

## a timing path, slow corner

```
 1.115  clock tree, 3 buffers
 0.677  flip-flop clock to q        read pointer
 1.405  3 fanout buffers            1 bit → 64 mux selects
 2.462  mux4, mux2, a22o            pick 1 of 16 words
 0.354  output buffer
 6.032  arrival
 7.750  required = 10 − 0.25 uncertainty − 2.0 output delay
 1.718  slack
```

**wires and fanout cost as much as logic**

---

## corners

| corner | setup slack |
|---|---|
| slow, 100 °C, 1.60 V | +1.82 ns |
| typical, 25 °C, 1.80 V | +4.70 ns |
| fast, −40 °C, 1.95 V | +5.84 ns |

setup: hardest when slow. hold: hardest when fast

the flow only stops on the typical corner. **read the slack yourself**

---

## hold

each memory word: flip-flop → mux → the same flip-flop

about 0.4 ns. too fast for hold + 0.25 uncertainty + margin

→ 521 buffers just to slow it down. 12% of the area

a systolic array has thousands of these paths

---

## how full?

| FP_CORE_UTIL | final | slack | |
|---|---|---|---|
| 25% | 32% | +1.27 | clean |
| 45% | 53% | +1.70 | clean |
| 60% | 68% | +1.67 | clean |
| 65% | | | placement fails |

sparse is not faster: longer wires

---

## how fast?

| period | slow slack | power | |
|---|---|---|---|
| 10 ns | +1.72 | 4.24 mW | clean |
| **8.03 ns** | **+0.14** | 5.28 mW | **the edge: 124.5 MHz** |
| 7.81 ns | −0.03 | 5.43 mW | fails |
| 3 ns | −3.01 | 16.1 mW | fails |

6.03 + 0.25 ≤ 0.8 × period → period ≥ 7.85 ns

7 flow runs, by bisection

---

## the repair works on guesses

at 7.38 ns, before routing: "no setup violations found"

after routing, at signoff: −0.38 ns

the netlist did not change from 10 ns down to 7.38 ns

---

## your turn

```bash
make harden P=07
make check P=07                       # ppa.py: 33 tests
make sweep KIND=period
make sweep KIND=util ARGS="25 45 60 65"
make view P=07                        # find a flip-flop
```
