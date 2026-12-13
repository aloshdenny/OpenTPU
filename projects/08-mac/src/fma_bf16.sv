// SPDX-License-Identifier: Apache-2.0
// fma_bf16: y = a * b + c in BF16, with one rounding at the end.
//
// The rules are module 01's: a subnormal input counts as zero (keeping its
// sign), the result is rounded to nearest with ties to even, a result too
// small to be a normal number becomes a zero with the result's sign, one too
// big becomes infinity, and every NaN result is 0x7FC0.
//
// Special cases, in order: any NaN input, inf * 0, or inf - inf gives NaN.
// Otherwise an infinite product, or else an infinite c, is the result. An
// exact zero result is -0 only when a * b and c are both -0; any other exact
// zero, such as x - x, is +0.
//
// The datapath, combinational:
//  1. Unpack. A normal significand is 1.fff_ffff, the 8-bit integer 128 + f.
//  2. Multiply the significands: 8 x 8 = 16 bits, exact. Put c's significand
//     in the same 16-bit frame by shifting it left 7. Both numbers are now
//     m * 2^(E - 141), with E = ea + eb - 127 for the product and E = ec for c.
//  3. Align. Shift the one with the smaller E right by the difference, keeping
//     G guard bits, and OR every bit shifted out past them into one sticky bit.
//  4. Add, or subtract when the signs differ. A negative difference flips the
//     result's sign.
//  5. Normalise: find the leading 1 and shift it to the top.
//  6. Round: keep 8 bits, look at the next bit (round) and everything below it
//     (sticky). Round up when round = 1 and (sticky = 1 or the kept LSB = 1).
//     Rounding 1111_1111 up carries out: the exponent goes up by one.
//  7. Pack, or overflow to infinity, or flush to zero.
`default_nettype none

module fma_bf16 (
    input  wire  [15:0] a,
    input  wire  [15:0] b,
    input  wire  [15:0] c,
    output logic [15:0] y
);
    localparam int G = 3;  // guard bits below the 16-bit significands

    // 1. Unpack.
    wire       sa = a[15], sb = b[15], sc = c[15];
    wire [7:0] ea = a[14:7], eb = b[14:7], ec = c[14:7];
    wire [6:0] fa = a[6:0], fb = b[6:0], fc = c[6:0];

    wire za = ea == 8'd0, zb = eb == 8'd0, zc = ec == 8'd0;  // zero or subnormal
    wire ia = ea == 8'hFF && fa == 7'd0;
    wire ib = eb == 8'hFF && fb == 7'd0;
    wire ic = ec == 8'hFF && fc == 7'd0;
    wire na = ea == 8'hFF && fa != 7'd0;
    wire nb = eb == 8'hFF && fb != 7'd0;
    wire nc = ec == 8'hFF && fc != 7'd0;

    wire sp = sa ^ sb;   // the product's sign
    wire pz = za || zb;  // the product is zero

    // TODO 2: both significands in one 16-bit frame, and their exponents E.
    // TODO 3: align the smaller one, with G guard bits and a sticky bit.
    // TODO 4: add or subtract, and the result's sign.
    // TODO 5: find the leading 1 and shift it to the top.
    // TODO 6: round to 8 bits, nearest even, and adjust the exponent.
    // TODO 7: the special cases first, then zero, overflow, underflow, and
    //         finally the packed result.
endmodule

`default_nettype wire
