# 06 · SystemVerilog you can synthesise

Read [the chapter](../../book/src/06-sv.md) and [the slides](../../slides/06-sv.md) first.

You write a FIFO and a UART transmitter, the way they would be written for a chip. The two together, behind the given Tiny Tapeout top, turn bytes on the input pins into a serial line. Then you hunt five bugs that someone else left in the same design.

`make check P=06` runs 22 tests, and they all fail until you write the two modules:

- **16 simulation tests** check the FIFO against a Python model on every cycle, the UART bit by bit, and the Tiny Tapeout top end to end;
- **6 style tests** run Verilator's linter and Yosys's synthesis on each top. They fail on latches, multiple drivers, blocking assignments in clocked logic, width mismatches and undriven signals.

## The files

| File | What it is |
|---|---|
| `src/fifo.sv` | Yours. The ports and declarations are given. |
| `src/uart_tx.sv` | Yours. The ports, states and declarations are given. |
| `src/tt_um_opentpu_uart.sv` | Given. The FIFO feeding the UART, on the Tiny Tapeout pins. |
| `bugs/1` to `bugs/5` | The whole design, five times, with one bug in each. |

## Part A · The FIFO

Fill in `src/fifo.sv`. Its header comment is the specification. Pay attention to three things:

- `count` runs from 0 to `DEPTH`, so it needs one bit more than the pointers.
- `wptr` and `rptr` wrap around by themselves, because `DEPTH` is a power of two.
- A push and a pop in the same cycle: when the FIFO is full, only the pop happens. When it is empty, only the push happens.

```bash
make check P=06 BENCH=fifo       # depth 4, 8 bits
make check P=06 BENCH=fifo16     # depth 16, 12 bits
make waves P=06 BENCH=fifo
```

## Part B · The UART transmitter

Fill in `src/uart_tx.sv`. The timing is exact, and the tests check every cycle of the line. When a check fails, it tells you which bit of which byte went wrong, and on which of its `CLKS_PER_BIT` cycles:

```
tx at cycle 23 is 0, expected 1 (data bit 4 of byte 0xa5, its cycle 2 of 4)
```

```bash
make check P=06 BENCH=uart       # 4 cycles per bit
make check P=06 BENCH=uart7      # 7 cycles per bit
make waves P=06 BENCH=uart
```

## Part C · The style checks

```bash
make check P=06                  # the style tests run first
```

If Verilator or Yosys objects, the message names the warning and explains it. Fix the code rather than silencing the warning. Every one of these warnings is in the chapter.

## Part D · The bug hunt

Each folder in `bugs/` holds the whole design, with exactly one bug. Run the tests on a folder, look at the waveform, and find the bug:

```bash
make check P=06 IMPL=bugs/1
make waves P=06 IMPL=bugs/1 BENCH=uart
make check P=06 IMPL=bugs/1 SIM=verilator
```

For each one, write down:

1. which tests fail, and the first wrong signal in the waveform;
2. the line that is wrong, and the fix;
3. whether Verilator's linter or Yosys would have caught it before any test ran.

Try every bug on both simulators. One of them passes more tests under Verilator than under Icarus. Work out why: the chapter's section on X explains it.

The answers are in [`hw/06-sv/BUGS.md`](../../hw/06-sv/BUGS.md). Do the hunt first.

## Part E · Silicon

```bash
make harden P=06                 # 161 × 111.52 µm: one Tiny Tapeout tile, 20 ns clock
make report P=06
```

The reference solution uses 119 flip-flops and 7,686 µm² of cells, about 37% of the tile, and meets timing with 11.6 ns to spare at the slow corner.

## Questions to answer

1. Your FIFO's `rdata` is a multiplexer that picks one of `DEPTH` words. How do its size and delay grow with `DEPTH`? At what depth would you use an SRAM macro instead of flip-flops?
2. The Tiny Tapeout top passes the strobe through two flip-flops before using it. Why? What could happen without them?
3. What is the largest `CLKS_PER_BIT` your UART supports? What sets the limit?
4. Bug 4 behaves differently in Icarus and Verilator. Which one is right about what the chip would do?
5. How many bytes per second can the Tiny Tapeout top send at 115,200 baud? What does the FIFO buy, if the bytes arrive faster than that?

## Going further

- **A UART receiver.** Sample the line at 16 times the baud rate, find the middle of the start bit, then sample each bit in its middle. Loop it back to your transmitter and test them together.
- **Parity.** Add an even-parity bit between the data and the stop bit, as an option set by a parameter.
- **Your own bug.** Plant a bug in your FIFO that the tests do *not* catch. Then write the test that does.
