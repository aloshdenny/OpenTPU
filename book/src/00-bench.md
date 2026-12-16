# 00 · The bench

A chip starts life as text. You describe the hardware in a hardware description language (this course uses SystemVerilog), and a chain of tools turns that text into a picture: the polygons of metal and silicon a foundry prints onto a wafer. In this chapter I'll walk you through that chain once, end to end, on the smallest useful circuit I could think of, a counter.

## Hardware is not a program

A line of Python runs, then the next one runs. A line of SystemVerilog describes a piece of circuit that exists all the time, in parallel with every other line. The counter in this project is two kinds of thing:

- **Flip-flops**, which hold the count. A flip-flop copies its input to its output at the rising edge of the clock and holds it until the next edge. Eight of them hold an 8-bit number.
- **Combinational logic**, which computes the next count from the current one: an adder, and a multiplexer that picks between "count + 1", "count − 1" and "count".

In SystemVerilog an `always_ff @(posedge clk)` block describes flip-flops, and the `<=` assignments inside it all happen together, at the clock edge.

## The tools, in the order you meet them

| Step | Tool | What it does |
|---|---|---|
| Simulate | Icarus Verilog, Verilator | Run the RTL as a model, cycle by cycle, so it can be tested |
| Test | cocotb | Write the testbench in Python: drive the pins, wait for clock edges, check the outputs |
| Debug | GTKWave | Show every signal over time, as waveforms |
| Synthesise | Yosys | Turn RTL into a netlist of standard cells: real gates and flip-flops from the process's library |
| Place and route | OpenROAD | Decide where each cell sits on the die, build the clock tree, and route the metal wires between cells |
| Check timing | OpenSTA | For every path from flip-flop to flip-flop, check that the signal arrives before the next clock edge |
| Check the layout | Magic, KLayout, Netgen | DRC: does the layout obey the foundry's rules? LVS: does the layout match the netlist? |
| Orchestrate | LibreLane | Run all of the above in order, with one config file |
| Look | KLayout | View the final GDS |

The process this course targets is SkyWater's open 130 nm process, **sky130**. Its whole design kit (the PDK) is public, which is why you can go from RTL to GDS on a laptop, and why Tiny Tapeout can put your design on a real chip.

## Why Nix

Chip tools are sensitive to versions: a different OpenROAD can give different timing on the same design. `nix develop` gives everyone the exact same versions of every tool, pinned in `flake.lock`, on macOS and Linux alike. If the tests pass for you, they pass for everybody.

When I started, I couldn't make sense of the tutorials or the Nix docs for setting up OpenROAD and OpenLane. Here it is one command: `nix develop`, and every tool in the table above is there.

## Slack

At the end of `make harden` you will see a number called **worst setup slack**. The clock period is 20 ns. If the slowest path through your logic takes 6 ns, the slack is roughly 14 ns: you could run that much faster. Negative slack means the circuit is too slow for the clock, and the chip would compute wrong answers. From module 08 onward, setup slack is the number you will fight hardest for.

So start reading it now, while the design is too small to go wrong. Note your counter's slack, then lower `CLOCK_PERIOD` until it goes negative, as the project README suggests. Better to find that edge on eight flip-flops than on a multiplier.

## Now build it

Go to [projects/00-bench](../../projects/00-bench) and follow the steps.
