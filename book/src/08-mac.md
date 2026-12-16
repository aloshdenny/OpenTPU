# 08 · The MAC and the FMA

Every number a neural network computes comes out of one small circuit, used billions of times: multiply two numbers, add the product to a running sum. For integers it is the **MAC** (multiply-accumulate). For floating point it is the **FMA** (fused multiply-add). Module 09 tiles hundreds of them into a systolic array, so every µm² and every nanosecond you save here is saved hundreds of times over. In this module you build both. I also have you build three ways to multiply, so you can see what the synthesiser's `*` is up against.

## Multiplying is adding

Multiply two binary numbers the way you learned at school. Each bit of `b` selects either `a` or 0, shifted left by the bit's position, and the rows are added:

```
        a7 a6 a5 a4 a3 a2 a1 a0     a
      × b7 b6 b5 b4 b3 b2 b1 b0     b
      ─────────────────────────
        a·b0                        row 0: a AND b0, in place
     a·b1                           row 1: a AND b1, shifted by 1
   ...
a·b7                                row 7, shifted by 7
```

Each row is 8 AND gates, so making the **partial products** is cheap. The cost is in adding eight rows together. An 8 × 8 multiplier is mostly an adder of many numbers.

### Signed numbers: Baugh-Wooley

In two's complement the top bit of an INT8 number weighs −2⁷, not +2⁷. Expand `a × b` and the 64 one-bit products `aᵢ·bⱼ` come with weight 2^(i+j). The 14 that pair one sign bit with one ordinary bit are *negative*. A negative bit is awkward to add. The trick, due to Baugh and Wooley, rewrites each one as −x·2ᵏ = (1 − x)·2ᵏ − 2ᵏ: an inverted bit, which is an ordinary positive bit, plus a constant. All the constants add up to one number, which modulo 2¹⁶ is 2⁸ + 2¹⁵. So a signed multiplier is an unsigned one with 14 AND gates turned into NAND gates and two extra 1 bits.

## Three multipliers

### The array

The plainest way to add eight rows is one at a time. Row 1 is added to row 0, row 2 to that sum, and so on, each with a ripple-carry adder made of full adders. That is about 84 full adders laid out in a grid, which is why it is called an **array multiplier**. It is small and regular. It is also slow, because the worst carry ripples along a row and then down through every row below it.

### Booth encoding

Look at `b` two bits at a time, overlapping by one bit, and each group of three bits gives a **digit** from −2 to +2:

| b[2i+1] b[2i] b[2i−1] | digit | partial product |
|---|---|---|
| 000, 111 | 0 | 0 |
| 001, 010 | +1 | a |
| 011 | +2 | 2a (a shift) |
| 100 | −2 | −2a |
| 101, 110 | −1 | −a |

Then b = Σ digitᵢ · 4ⁱ, with four digits for an 8-bit `b`, so there are **four partial products instead of eight**. Each is chosen from five precomputed values. The negation −a is computed once and shared. This is **radix-4 Booth** encoding, and it halves the rows to add in every multiplier that uses it.

### Carry-save trees

A full adder takes three bits of the same weight and makes two: a sum bit of that weight and a carry bit of the next. Put W full adders side by side, with no carry chain between them, and you have a **3:2 compressor** (a carry-save adder): three numbers in, two numbers out, with the same total, in the delay of *one* full adder, whatever the width.

Stack compressors in a tree and n numbers come down to two in about log₁.₅(n) levels. That is a **Wallace tree**, or a Dadda tree when the adders are placed a little more cleverly. Only the final two numbers need a real adder with a carry chain. For Booth's four partial products, two levels do it:

```
pp0 pp1 pp2        pp3
  └─ csa ─┘         │
   s1   c1          │
    └──── csa ──────┘
         s2   c2
          └ + ┘      the only carry chain
            p
```

### The synthesiser's own

Write `a * b` and Yosys builds a multiplier for you. Your project hardens all three inside the same MAC, and the comparison is in the results below.

## The accumulator

The products of INT8 numbers lie between −128 × 127 = −16,256 and (−128) × (−128) = 16,384, so a product needs 16 bits. A dot product of n of them needs more:

| Products summed | Bits needed (worst case) |
|---|---|
| 1 | 16 |
| 256 | 24 |
| 4,096 | 28 |
| 65,536 | 32 |
| 131,071 | 32 |
| 131,072 | 33 |

These are module 01's `acc_bits`. A 32-bit accumulator is safe for any dot product of up to 131,071 INT8 pairs, even the worst case of all −128 × −128. Real layers sum a few thousand, so INT32 leaves a wide margin. That is why INT8 × INT8 → INT32 is the standard integer MAC. My rule is to read an accumulator's width off this table before writing any RTL.

### Saturate or wrap?

When a sum does overflow, the accumulator can **saturate**, sticking at the largest or smallest value, or **wrap**, as two's complement does by itself. Saturation looks safer. But take a 16-bit accumulator and three products, 16,384, 16,384 and −16,256, whose exact sum is 16,512:

| Order | Saturate | Wrap |
|---|---|---|
| 16,384, 16,384, −16,256 | 16,511, wrong | 16,512 |
| 16,384, −16,256, 16,384 | 16,512 | 16,512 |

Wrapping is arithmetic modulo 2¹⁶. Modular addition is associative, so whenever the *final* sum fits, the wrapped result is exact, whatever happened on the way. Saturation is not associative: once an intermediate sum clips, the answer depends on the order of the additions. Module 04 showed what order-dependence does to reproducibility. A wide enough accumulator, which wraps and never actually overflows, avoids the question. I had your MAC support both, plus a sticky `sat` flag that says an overflow happened, because an overflow should never pass silently.

## BF16 and the FMA

Module 01 defined BF16: 1 sign bit, 8 exponent bits and 7 fraction bits, the same range as FP32 with far less precision. An **FMA** computes `a × b + c` and rounds **once**, at the end. Multiplying and then adding with two separate operations rounds twice. When I ran 195,315 random triples of normal BF16 numbers, rounding twice gave a different answer from the FMA 1.43% of the time. The FMA is also cheaper than two separate units, because the multiplier's exact 16-bit product goes straight into the adder.

The rules are module 01's: subnormal inputs count as zero, results round to nearest with ties to even, results too small for a normal number become zero, and every NaN is `0x7FC0`. The datapath runs in seven steps:

1. **Unpack.** A normal significand is 1.fffffff, the 8-bit integer 128 + f.
2. **Multiply** the two significands: 8 × 8 = 16 bits, exact. Put c's significand in the same frame, shifted left 7.
3. **Align.** Shift the operand with the smaller exponent right by the exponent difference. Keep a few **guard bits**, and OR every bit that falls off the end into one **sticky** bit, which remembers that *something* nonzero was there.
4. **Add**, or subtract when the signs differ. A negative result flips the sign.
5. **Normalise.** Find the leading 1 (a leading-zero count) and shift it to the top. After a subtraction of two close numbers, the leading 1 can be far down: this is **cancellation**, and the shifter must handle it.
6. **Round.** Keep 8 bits. The next bit is the **round** bit, and everything below it, plus the sticky bit, is the **sticky** part. Round up when the round bit is 1 and either the sticky part is nonzero or the kept LSB is 1. That last condition is **ties to even**: exactly halfway, pick the even neighbour, so rounding errors do not drift one way.
7. **Pack**, or overflow to infinity, or flush to zero, or return a special value: a NaN input, ∞ × 0 and ∞ − ∞ give NaN.

The sticky bit is subtle, and it is the step I'd slow down on. It must sit *below* the bits that are added, as one more bit at the bottom of the word, and not be ORed into the bottom bit. When the smaller operand is subtracted, "there was something below" changes the bits above it, and only a separate bit gets that right.

Why did I aim so many of the test bench's cases at cancellation and at ties? Those are the two places FMA designs go wrong, and random inputs rarely hit them. In the same 195,315 random triples, 0.1% landed exactly on a tie and 0.0015% (three cases) cancelled 8 or more leading bits. A bug there would pass a purely random test bench almost every time. So the bench sends about 70,000 cases, aimed at specials, cancellation and exact ties as well as random inputs.

## Results

I hardened each block between rows of flip-flops, and module 07's `find_edge` bisected for its shortest clean period (to within 0.5 ns, sky130, slow corner):

| Block | Shortest clean period | Fmax | Cells | Cell area | Power | Energy per operation |
|---|---|---|---|---|---|---|
| MAC, Yosys `a * b` | 15.125 ns | 66.1 MHz | 1,553 | 11,965 µm² | 3.47 mW | 53 pJ |
| MAC, Booth + carry-save | 20 ns | 50.0 MHz | 1,018 | 7,875 µm² | 1.20 mW | 24 pJ |
| MAC, array | 21.844 ns | 45.8 MHz | 999 | 7,856 µm² | 2.08 mW | 45 pJ |
| BF16 FMA | 40.625 ns | 24.6 MHz | 2,002 | 14,723 µm² | 1.65 mW | 67 pJ |

Energy per operation is power × period, the energy of one multiply-accumulate. Like all flow power numbers, it is an estimate from assumed switching activity.

What the table says:

- **Yosys's own multiplier is the fastest by a third** (66 MHz against 50 and 46) and the largest by half: speed bought with area, as with module 01's adders.
- **Booth and the array are the same size**, within 0.3%, and Booth is 9% faster. With only 8-bit operands there are few rows to save, so Booth's advantage is small here. It grows with the operand width.
- **The slow corner is about twice as slow as the typical one.** When I ran the array MAC at 10 ns, its worst path took 9.1 ns at the typical corner and 17.5 ns at the slow one. A sky130 MAC that "runs at 110 MHz" in a typical-corner report signs off at about half that.
- **The FMA is twice as slow as the Booth MAC and nearly twice as big** (1.9×), and it needs 2.8 times the energy per operation. Alignment, normalisation and rounding are all on its critical path, in series with the multiplier. This is the price of floating point, and one reason inference hardware leans on INT8.

The sweep taught me one more thing: the edge is not perfectly sharp. Booth passed at 20 ns and failed at 19.5 and 18 ns. When I asked for 10 ns, the repair worked much harder and brought the slow-corner path down to 14.4 ns, still failing, but faster than the "edge". A target clock changes how hard the tools try. Bisection finds where they stop having to try, not the fastest the circuit can be pushed.

## Rules of thumb

- **Before you quote a clock for sky130, read it at the slow corner, or halve the typical one.** When I ran the array MAC at 10 ns, its worst path took 9.1 ns at the typical corner and 17.5 ns at the slow one.
- **Before you call a bisected period the fastest a block can go, try one target well past it.** Booth passed at 20 ns and failed at 19.5, yet asked for 10 ns the repair got its path to 14.4 ns. The edge tells you where the tools stop trying.
- **Before you trust a random test bench on floating point, aim cases at cancellation and exact ties.** In my 195,315 random triples only 0.1% were ties and three cancelled 8 or more bits.
- **Before you budget an array, start from one hardened MAC.** Mine took 7,856 to 11,965 µm² of cells at 46 to 66 MHz on the slow corner, and the BF16 FMA 14,723 µm² at 25 MHz. In module 09 a PE came out a third cheaper than the MAC, so for cell area these are a safe upper bound.

## Now build it

Go to [projects/08-mac](../../projects/08-mac).
