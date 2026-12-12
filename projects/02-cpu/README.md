# 02 · How a CPU works

Read [the chapter](../../book/src/02-cpu.md) and [the slides](../../slides/02-cpu.md) first.

You build a 16-bit CPU with eight instructions, and the assembler that turns text into its machine code. Its state machine follows the multi-cycle design of [tiny-gpu](https://github.com/adam-maj/tiny-gpu) by Adam Majmudar.

`make check P=02` runs 39 tests: 31 on the assembler and 8 on the RTL. They all fail until you fill in the TODOs.

## The ISA

8 registers, `r0` to `r7`, 16 bits each, all general purpose and all 0 after reset. Every instruction is one 16-bit word, and bits [15:13] are the opcode.

| Op | Instruction | Encoding | Meaning |
|---|---|---|---|
| 0 | `add rd, rs, rt` | `000 rd rs rt 0000` | rd = rs + rt |
| 1 | `sub rd, rs, rt` | `001 rd rs rt 0000` | rd = rs − rt |
| 2 | `mul rd, rs, rt` | `010 rd rs rt 0000` | rd = the low 16 bits of rs × rt |
| 3 | `ldi rd, imm` | `011 rd imm[9:0]` | rd = imm, sign-extended (−512 to 511) |
| 4 | `ld rd, off(rs)` | `100 rd rs off[6:0]` | rd = data[rs + off] (off from −64 to 63) |
| 5 | `st rt, off(rs)` | `101 rt rs off[6:0]` | data[rs + off] = rt |
| 6 | `bnz rs, label` | `110 rs off[9:0]` | if rs ≠ 0, pc = pc + 1 + off |
| 7 | `halt` | `111 0…0` | stop |

Register fields are 3 bits each: `rd` or `rt` in [12:10], `rs` in [9:7], `rt` in [6:4].

## Part A · The assembler

Fill in `assemble()` in `src/asm.py`. The helpers above it (`split_lines`, `parse_reg`, `parse_int`, `check_signed`) are given. Test it on its own with:

```bash
cd projects/02-cpu/src && python3 -m pytest ../tests/test_asm.py -x
```

Then try it on the example program:

```bash
python3 asm.py ../tests/programs/dot.s
```

## Part B · The parts

Fill these in, in this order. Each one has its own bench, so you can check it before moving on (for example `make check P=02 BENCH=alu`).

1. `src/alu.sv`: add, subtract and multiply.
2. `src/regfile.sv`: 8 registers, two combinational read ports and one write port.
3. `src/decoder.sv`: one instruction word in, the control signals out. `add`, `sub` and `mul` are done for you as an example.

## Part C · The CPU

Fill in the state machine in `src/cpu.sv`. The datapath (decoder, register file, ALU and the write-back multiplexer) and the memory outputs are already wired. You write what happens in each state:

```
FETCH → DECODE → REQUEST → WAIT → EXECUTE → UPDATE → FETCH ...   (halt → HALTED)
```

### The memory handshake

The CPU raises `imem_valid` (in FETCH) or `dmem_valid` (in WAIT, for `ld` and `st`) and holds it. The memory raises `*_ready` for exactly one cycle when the word is there, or when a write is done. The tests use memories whose latency they can change.

### The timing contract

Your CPU must take exactly this many cycles per instruction:

```
Li + 1 + 1 + W + 1 + 1        W = Ld for ld and st, 1 for everything else
```

`Li` and `Ld` are the program and data memory latencies: how many cycles `valid` is high before `ready` is seen. The tests run programs with several latencies and compare the cycle count from reset to `halted` with this formula. Your CPU must match it to the cycle. `tests/isa.py` is the Python model the tests use, and it counts cycles the same way.

| Bench | What it tests |
|---|---|
| `alu` | Add, sub and mul on 500 random pairs plus corner cases |
| `regfile` | Reset, then 300 random reads and writes on both ports |
| `decoder` | The control signals for every instruction |
| `cpu` | A program per instruction, the dot product, a Fibonacci loop, and the timing contract with slow memories |
| `tt` | The CPU on the Tiny Tapeout pins: load a program and data through the pins, run it, read the result back |

Watch it run with `make waves P=02 BENCH=cpu`. Add `state`, `pc`, `ir`, `imem_valid` and `imem_ready` from the `cpu` instance.

## Part D · Silicon

```bash
make harden P=02 FLOW=cpu   # the CPU on its own, with its memory buses as pins
make harden P=02 FLOW=tt    # the CPU with 16 words of program and 8 words of data, on the Tiny Tapeout pins
```

`src/tt_um_opentpu_cpu.sv` is given. It holds the memories, a loader that writes them one byte at a time through the pins, and a port to read data memory back. Its header comment explains the commands.

The `tt` flow uses a 3×2-tile Tiny Tapeout footprint (508 × 225 µm) and a 25 ns clock (40 MHz). The memories are built from flip-flops, 384 of them, and they take most of the area. Squeezed into 2×2 tiles, the long wires broke the slew and timing limits.

## Questions to answer

- Use the timing contract to work out how many cycles the dot product takes with 1-cycle memories, then check it in the waveform. What fraction of those cycles does the CPU spend on actual multiply-adds?
- The CPU spends 4 cycles of every instruction on DECODE, REQUEST, EXECUTE and UPDATE. Which of those states could be merged, and what would merging them do to the critical path?
- The `FLOW=cpu` report gives a cell count and area. Roughly what fraction is the register file? (Count the flip-flops.) What does that tell you about where a CPU's area goes even before caches?
- `r0` is an ordinary register here. Many ISAs make `r0` always read 0. What would that save in our programs?
- Why is the timing contract possible here, and impossible on a CPU with a cache?

## Going further

- Add `and`, `or` and a shift. There is no spare opcode, so you will have to change the encoding: use the unused low 4 bits of R-type instructions as a function field.
- Make the CPU **pipelined**: fetch the next instruction while the current one executes. Handle the hazards with stalls, and check that the tests still pass. (The timing contract will change: write the new one.)
- Write `memcpy`, `max` and integer division by repeated subtraction in assembly. Run them on the CPU.

Stuck? The reference solution is in [`hw/02-cpu`](../../hw/02-cpu).
