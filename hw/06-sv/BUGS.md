# Module 06 · The bug hunt, answered

Do the hunt in [projects/06-sv](../../projects/06-sv) before reading this. Each bug is one change to the reference design in this folder. `diff -r hw/06-sv projects/06-sv/bugs/N` shows it.

## Bug 1 · Blocking assignments in clocked logic (`uart_tx.sv`)

```systemverilog
shift    = shift >> 1;
tx      <= shift[0];
```

`shift` is assigned with `=`, so the shift happens at once, and `tx` gets the bit *after* the one it should send. Every byte goes out shifted down by one bit, with a 0 in the top bit.

- **Tests:** the UART and Tiny Tapeout tests fail on the first data bit. The waveform shows `tx` carrying bit 1 where bit 0 should be.
- **Lint:** yes. Verilator reports `BLKSEQ` on every blocking assignment in the `always_ff` block.
- **Fix:** use `<=`. Then the order of the two lines no longer matters.

## Bug 2 · A latch (`fifo.sv`)

```systemverilog
always_comb begin
    if (push && !full) do_push = 1'b1;
end
```

When the condition is false, `do_push` is not assigned, so it keeps its value: a latch. After the first push it stays at 1 forever, and the FIFO takes in a word on every cycle.

- **Tests:** every FIFO and Tiny Tapeout test fails. `count` rises on cycles with no push.
- **Lint and synthesis:** yes, both. Verilator reports `LATCH`, and Yosys's synthesis produces a `$dlatch`.
- **Fix:** `assign do_push = push && !full;`, or a default (`do_push = 1'b0;`) at the top of the block.

## Bug 3 · A counter one bit too narrow (`fifo.sv`)

`count` is `$clog2(DEPTH)` bits wide, so it holds 0 to `DEPTH - 1`. After `DEPTH` pushes it wraps to 0: the FIFO says it is empty while it is full, `full` never rises, and further pushes overwrite unread words.

- **Tests:** the FIFO tests fail at the push that should fill the FIFO. The Tiny Tapeout test loses bytes.
- **Lint:** partly. Linted alone, the FIFO is clean: the `FULL` constant was cut to fit, which hides the mismatch. Linted inside the Tiny Tapeout top, Verilator reports `WIDTHTRUNC` on the line that connects the top's 4-bit `count` to the FIFO's 3-bit port. A reviewer who asks "how many values does this count need?" catches it at once.
- **Fix:** `count` needs `$clog2(DEPTH) + 1` bits, because 0 to `DEPTH` is `DEPTH + 1` values.

## Bug 4 · A register left out of reset (`uart_tx.sv`)

`tx` is not reset. Until the first byte is sent, the line has no defined value. On a real chip, it would power up as 0 or 1 at random. An idle UART line at 0 looks like a start bit to the receiver, so it would read garbage.

- **Tests, Icarus:** every UART and Tiny Tapeout test fails at once, because `tx` is `X`.
- **Tests, Verilator:** fewer tests fail (16 of 22 pass, against 12 under Icarus). Verilator is two-state and starts `tx` at 0. Tests that look at the line before the first byte fail with "tx must idle high", but once a byte has been sent `tx` holds real values, and some later checks pass. **The four-state simulator is the one telling the truth here:** the value really is unknown.
- **Lint:** no. Neither tool can know which registers need a reset.
- **Fix:** add `tx <= 1'b1;` to the reset branch.

## Bug 5 · Off by one (`uart_tx.sv`)

```systemverilog
localparam int LAST_CLK = CLKS_PER_BIT;      // should be CLKS_PER_BIT - 1
```

The counter runs from 0, so the last cycle of a bit is `CLKS_PER_BIT - 1`. With this bug, each bit lasts one cycle longer when `clks` can count that high. When it cannot (with `CLKS_PER_BIT = 4`, `clks` is 2 bits wide and 4 is cut to 0), each bit lasts one cycle.

- **Tests:** the UART tests fail at the end of the first bit. With 7 cycles per bit the start bit lasts 8, so the failure reads "tx at cycle 11 is 0, expected 1 (data bit 0 of byte 0xa5, its cycle 1 of 7)". With 4 cycles per bit, every bit is 1 cycle long.
- **Lint:** no. The bit-select that cuts the constant to size hides it.
- **Fix:** `CLKS_PER_BIT - 1`. Off-by-one errors in counters are the most common bug in RTL. The fix is to write down the range a counter covers before writing its comparison.
