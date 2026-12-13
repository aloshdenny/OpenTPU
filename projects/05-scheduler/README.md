# 05 · Moving the scheduler into software

Read [the chapter](../../book/src/05-scheduler.md) and [the slides](../../slides/05-scheduler.md) first.

You get three machines, rungs 2, 3 and 6 of the ladder, as Python simulators. You write the same 8-element dot product for each, and predict how many cycles each will take **before** you run it.

`make check P=05` runs 19 tests. They all fail until you write the programs and the predictions.

## The machines

`src/machines.py` is given; its header comment is the full specification. In short, all three share:

- 16 registers, `r0` to `r15`, all 0 at the start. Never write `r0` and it stays 0.
- `li`, `add`, `sub`, `addi` on the ALU, 1 cycle. `mul` on the multiplier, 3 cycles, and a new one can start every cycle. `ld` on the memory unit, 2 cycles; `st`, 1.
- `a[0..7]` at addresses 0 to 7, `b[0..7]` at 8 to 15. Leave the sum at address 16.

| | Rung 2: `run_inorder` | Rung 3: `run_vliw` | Rung 6: `run_static` |
|---|---|---|---|
| Program | one instruction per line, with labels and `bnz` | one bundle per line, ops separated by `\|` | `@cycle op` lines |
| Per cycle | 1 instruction | 2 ALU, 1 MUL, 1 MEM, 1 branch | 2 ALU, 1 MUL, 1 MEM |
| Inputs not ready | the hardware stalls | you get the old value | the simulator rejects the program |
| Loads | a 16-line cache; a miss adds 8 cycles | the same cache; a miss freezes everything for 8 | a scratchpad: always 2 |
| Taken branch | 1 empty cycle | 1 empty cycle | no branches |

Run a program with `src/run.py`. It fills `a` and `b` with random INT8 values and checks the sum:

```bash
cd projects/05-scheduler/src
python3 run.py inorder dot_inorder.s            # from a cold cache
python3 run.py inorder dot_inorder.s --warm     # run twice, report the second
python3 run.py inorder dot_inorder.s --trace    # every cycle: issue, stall, miss
python3 run.py static dot_static.s
```

## Part A · Rung 2, a loop

Write `src/dot_inorder.s` as an ordinary loop, the way module 02's `dot.s` did. Before running it, write your cold-cache prediction in `src/predictions.py` as `INORDER`, with your working in the comment. Then run it with `--trace` and find where your count went wrong.

Try moving instructions around to fill the cycles spent waiting for loads. How far can you get?

## Part B · Rung 6, a timetable

Write `src/dot_static.s`. Every operation gets a cycle. Decide when each load issues, when each product starts, and when it is added to the sum. Remember that results take time to arrive, and that a unit takes only so many operations per cycle.

The simulator checks every read against every write. If your timetable is wrong, it tells you which line, which register and when the value arrives.

It must take **24 cycles or fewer**. 22 is possible: work out why it cannot be fewer. Predict `STATIC` before you run it. **This prediction must be exact.** On this machine there is nothing else to know.

## Part C · Rung 3, bundles

Write `src/dot_vliw.s`. With a warm cache, it must beat rung 2. Packing your rung 6 timetable into bundles is one way; a loop of bundles is another.

Then predict `VLIW` from a cold cache, run it, and compare.

The tests want `INORDER` and `VLIW` within 10% of the real count, and `STATIC` exact.

## Questions to answer

1. Your rung 3 program is fastest warm and slowest cold. Why does a miss cost rung 3 more than rung 2?
2. Move one `mul` in your rung 6 timetable a cycle earlier and run it. Then make the same change in your rung 3 program. What does each machine do? Which would you rather debug?
3. Why can the dot product not finish in fewer than 22 cycles on rung 6? Which unit is the bottleneck? What would a second memory unit buy you?
4. Your rung 6 timetable adds the products in a fixed order. Write down that order. What would have to change for the sum to come out in a different order?
5. Rung 2 needs no prediction to run correctly. Rung 6 needs a perfect one. What does each one need from the compiler, and what from the hardware?

## Going further

- **The AI writes the kernel, the simulator proves it.** Give an AI assistant `machines.py`'s header comment and ask it for a rung 6 timetable for a 16-element dot product (`a` at 0 to 15, `b` at 16 to 31, the sum at 32). Run it through `run_static`. If it is rejected, paste the error back and ask again. How many rounds does it take? Did it find the fastest timetable? How would you know?
- **Write a scheduler.** Write a Python function that takes the dot product's operations and their dependencies and produces a legal rung 6 timetable by **list scheduling**: on each cycle, start every ready operation that has a free unit. Does it find 22 cycles?
- **Two memory units.** Change `SLOTS` to allow two memory operations per cycle. What is the new fastest timetable?
