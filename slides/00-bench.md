---
marp: true
paginate: true
title: "00 · The bench"
style: |
  section { font-family: Inter, Helvetica, Arial, sans-serif; background: #fff; color: #111; }
  h1, h2 { font-weight: 600; }
  code { background: #f3f3f3; }
---

# 00 · the bench

from text to silicon, once, end to end

---

## a chip starts life as text

```
write RTL → simulate → test → waveforms → synthesise → place & route → GDS
```

today you run every arrow on an 8-bit counter

---

## hardware is not a program

- python: one line runs, then the next
- verilog: every line is a piece of circuit, **all running at once**
- `always_ff @(posedge clk)` → flip-flops
- `assign` → wires and gates

---

## the counter

- 8 flip-flops hold the count
- an adder computes count ± 1
- a mux picks: +1, −1, or hold
- reset forces 0

---

## the pins: tiny tapeout

| pin | meaning |
|---|---|
| `ui_in[0]` | enable |
| `ui_in[1]` | direction |
| `uo_out` | the count |
| `clk`, `rst_n` | clock, reset (active low) |

every OpenTPU project uses these pins, so anything you build can go on a shuttle

---

## the tools

| step | tool |
|---|---|
| simulate | icarus, verilator |
| test | cocotb (python) |
| debug | gtkwave |
| synthesise | yosys |
| place & route | openroad |
| timing | opensta |
| DRC / LVS | magic, klayout, netgen |
| all of it | librelane |

---

## sky130

- skywater's 130 nm process
- the whole PDK is open
- RTL → GDS on a laptop
- real silicon through tiny tapeout

---

## slack

- clock period: 20 ns
- slowest path: say 6 ns
- slack ≈ +14 ns → room to spare
- negative slack → wrong answers

the number you will fight for from module 08 on

---

## your turn

```bash
nix develop
make check P=00    # fails: fill in the TODO
make waves P=00
make harden P=00
make view P=00
```

find your 8 flip-flops in the layout
