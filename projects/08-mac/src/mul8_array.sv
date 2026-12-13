// SPDX-License-Identifier: Apache-2.0
// mul8_array: an 8 x 8 signed multiplier built as an array of full adders.
//
// Signed operands use the modified Baugh-Wooley trick. Write a and b in two's
// complement: the top bit of each has weight -2^7 instead of +2^7. Expanding
// a * b gives 64 one-bit products a[i] & b[j] with weight 2^(i+j), where the
// 14 products that pair one sign bit with one ordinary bit are negative.
// Each negative term -x * 2^k equals (~x) * 2^k - 2^k, and the 14 leftover
// -2^k terms add up to a constant. Modulo 2^16 that constant is 2^8 + 2^15.
// So: invert those 14 bits, add 2^8 + 2^15, and every partial product is a
// plain unsigned bit.
//
// The array then adds the eight rows one at a time. Row j is shifted left by
// j and added to the running sum with a ripple of full adders. The longest
// carry chain crosses every row: that is why this multiplier is slow.
`default_nettype none

module mul8_array (
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output wire signed [15:0] p
);
    // TODO: the 64 partial-product bits, with the 14 mixed-sign ones inverted.
    // TODO: start the running sum from row 0 plus the constant 2^8 + 2^15.
    // TODO: add rows 1 to 7, each shifted left by its row number, with a
    //       ripple of full_adder instances (module 01's, ports a, b, cin,
    //       sum, cout). A generate loop over rows, and one over bits, does it.
endmodule

`default_nettype wire
