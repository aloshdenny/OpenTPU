# 01 · Bits, gates and numbers

An accelerator is a machine for doing one thing, multiply-and-add, billions of times a second. Before building one, you need to know two things exactly: how a circuit adds, and what the numbers it adds actually mean. This chapter covers both. In the project you write the reference models that every later module is tested against, and you build two adders and measure the difference between them in silicon.

## Gates

Everything on the chip is made of a handful of logic gates. In CMOS, each gate is a few transistors.

| Gate | Output is 1 when | SystemVerilog |
|---|---|---|
| NOT | the input is 0 | `~a` |
| AND | both inputs are 1 | `a & b` |
| OR | either input is 1 | `a \| b` |
| XOR | the inputs differ | `a ^ b` |

A gate is not instant. Its output changes some tens of picoseconds after its inputs do, and that delay adds up along every path through the logic. **The longest path decides how fast the chip can be clocked.** Keep that sentence in mind: it explains almost every design choice I made in this course.

## Adding

Add two binary numbers the way you add decimal numbers on paper: column by column, from the right, carrying into the next column.

```
    carry  1 1 1
    a        1 0 1 1   (11)
    b      + 0 1 1 1   ( 7)
           ---------
           1 0 0 1 0   (18)
```

One column is a **full adder**. It takes three bits (a, b and the carry in) and produces a sum bit and a carry out:

- `sum  = a ^ b ^ cin`: the sum is 1 when an odd number of the inputs are 1.
- `cout = (a & b) | (cin & (a ^ b))`: there is a carry out when at least two inputs are 1.

### Ripple carry

Chain N full adders and you have an N-bit adder. This is the **ripple-carry adder** (RCA). It is small, about five gates per bit, but slow: bit 31 cannot finish until the carry has rippled through bits 0 to 30. Its delay grows linearly with N.

### Carry lookahead

The carry out of a column can be worked out without waiting for it to ripple. For each bit define:

- **generate**, `g = a & b`: this column makes a carry whatever comes in.
- **propagate**, `p = a ^ b`: this column passes an incoming carry on.

Then the carry into bit 1 is `c1 = g0 | p0·c0`, the carry into bit 2 is `c2 = g1 | p1·g0 | p1·p0·c0`, and so on. Every carry becomes a two-level AND-OR expression of the inputs, with no chain. The cost is that the expressions grow with every bit. So in practice the lookahead is done in blocks of 4, and the blocks are chained (or looked ahead again, one level up, as in a tree). That is the **carry-lookahead adder** (CLA): more gates, less delay.

This is the first appearance of the trade that runs through all of chip design. **You can buy speed with area.** In the project you will measure exactly how much it costs.

A twist that the project will show you: synthesis tools are good at adders. If you write `a + b`, Yosys and ABC choose an adder structure for you, and they can restructure even your hand-written ripple chain. Measure before you assume.

## Signed integers: two's complement

An N-bit pattern can mean an unsigned number from 0 to 2ᴺ−1. To get negative numbers, **two's complement** gives the top bit a negative weight: in 8 bits, bit 7 is worth −128 instead of +128. So:

| Pattern | Unsigned | Signed |
|---|---|---|
| `0000 0001` | 1 | 1 |
| `0111 1111` | 127 | 127 |
| `1000 0000` | 128 | −128 |
| `1111 1111` | 255 | −1 |

Its great property is that the **same adder** adds signed and unsigned numbers. The hardware does not know or care which one you meant. To negate a number, invert every bit and add 1.

**Overflow** happens when the true result does not fit: 100 + 100 in 8-bit signed arithmetic wraps to −56. Hardware can wrap, or it can **saturate**, which means clamping to the largest or smallest value. Neural-network arithmetic almost always saturates, because a value stuck at 127 does far less damage than one that wraps to −128.

## Fixed point

Put an imaginary binary point inside an integer and you have **fixed point**. With 4 fractional bits, the raw integer 24 means 24 / 2⁴ = 1.5. Fixed-point arithmetic is just integer arithmetic plus shifts, which makes it cheap. The catch is that the range and the precision are fixed when you design the hardware.

## INT8 quantisation

Most inference accelerators do not multiply floating-point numbers at all. They multiply **8-bit integers**. A tensor of real values is mapped onto the codes −128 to 127 with one **scale** per tensor (or per channel):

```
q = saturate(round(x / scale))        x ≈ q × scale
```

An INT8 multiplier is far smaller and cheaper than an FP32 one. Mark Horowitz's widely quoted 45 nm figures (ISSCC 2014) put it at about 1/27 of the area and 1/18 of the energy. Moving 8-bit weights also takes a quarter of the memory bandwidth. Those two facts are why INT8 dominates inference silicon.

The product of two INT8 values needs 16 bits: (−128) × (−128) = 16384. A dot product of n such products grows further, by about log₂ n bits. Accumulators are therefore usually 32 bits wide. In the project you work out exactly how many bits n products need. That number decides the size of every accumulator in modules 08 to 12.

## Floating point

Floating point stores a number as **sign × significand × 2^exponent**, much like scientific notation in base 2.

| Format | Sign | Exponent | Mantissa | Bias | Largest value |
|---|---|---|---|---|---|
| FP32 | 1 | 8 | 23 | 127 | ≈ 3.4 × 10³⁸ |
| FP16 | 1 | 5 | 10 | 15 | 65504 |
| **BF16** | 1 | 8 | 7 | 127 | ≈ 3.39 × 10³⁸ |
| FP8 E5M2 | 1 | 5 | 2 | 15 | 57344 |
| FP8 E4M3 (OCP) | 1 | 4 | 3 | 7 | 448 |

How to read a pattern:

- The exponent field is stored **biased**: the real exponent is the field minus the bias.
- For normal numbers there is a **hidden 1**: the significand is `1.mantissa`, so 7 stored bits give 8 bits of precision.
- An exponent field of 0 means zero or a **subnormal** (a tiny number with no hidden 1).
- The all-ones exponent means infinity or **NaN** in IEEE formats. E4M3 gives that up to buy range: it has no infinity, and only S.1111.111 is NaN.

**BF16** is the top 16 bits of FP32. It keeps FP32's 8-bit exponent, and therefore its range, but only 8 bits of precision. For training and inference, range matters more than precision, which is why BF16 replaced FP16 in most AI hardware. It is also why converting between BF16 and FP32 is nearly free.

### Rounding

Most real results fall between two representable values, so they must be rounded. The default is **round to nearest, ties to even** (RNE). Pick the nearer value, and on an exact tie pick the one whose last bit is 0. Ties-to-even avoids the slow upward drift that always rounding halves up would cause over millions of additions.

The rule that matters most for hardware is to **round once.** Compute the exact result (a multiplier produces it naturally) and round it a single time at the end. Rounding twice, for example to 16 bits and then to 8, can give a different answer from rounding once. Your reference models compute exactly with Python's unbounded integers and round once. Hardware keeps only three extra bits, called guard, round and sticky, which are enough to round exactly as if it had kept them all. You will build that in module 08.

### Our rules

Real FPUs spend a lot of logic on subnormals. The accelerator you'll build does what most AI hardware does: it **flushes subnormals to zero**. A subnormal input reads as zero, and a result too small to be normal becomes zero. The full rules are at the top of `formats.py`. Every module from here on uses them.

## Rules of thumb

- **Before you write any hardware, make the reference model exact.** Every later module is tested against `formats.py`, so a mistake here turns up everywhere. That is why the BF16 tests compute every expected result with exact fractions.
- **Before you hand-build an arithmetic block, harden the synthesiser's version next to it.** When I built module 08's INT8 MAC, Yosys's own multiplier reached 66 MHz at the slow corner, against 50 MHz with my Booth multiplier and 46 MHz with the array multiplier. It paid for that in area: 11,965 µm² against 7,875 and 7,856. This project's `builtin32` flow is that baseline for adders.
- **Before you size a die from the synthesis report, leave room for what the flow adds.** When I took module 06's FIFO through the flow in module 07, it grew from 11,525 µm² after synthesis to 16,498 µm² at the end: 43% more, almost all of it buffers. A design that misses timing grows more, as one of your adders will show you.
- **Size an accumulator from the worst case.** Each INT8 product can be as large as (−128) × (−128) = 16,384, and module 08 works out that INT32 is safe for a dot product of up to 131,071 of them, even when every one is that worst case. Work the width out with `acc_bits` before you write the RTL.

## Now build it

Go to [projects/01-numbers](../../projects/01-numbers).
