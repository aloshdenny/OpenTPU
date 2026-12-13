// SPDX-License-Identifier: Apache-2.0
// mul8_booth: an 8 x 8 signed multiplier with radix-4 Booth encoding and a
// carry-save adder tree.
//
// Booth encoding. Look at b two bits at a time, with one bit of overlap:
// digit i is -2*b[2i+1] + b[2i] + b[2i-1] (with b[-1] = 0), a number from -2
// to 2, and b = sum of digit_i * 4^i. So a * b needs only four partial
// products, each one of 0, a, 2a, -a or -2a: a shift, a negation and a mux,
// instead of eight rows of AND gates.
//
// Carry-save addition. A 3:2 compressor (a row of full adders with no carry
// chain) turns three numbers into two with the same sum, in the delay of one
// full adder. Two of them take the four partial products down to two, and
// one ordinary adder at the end makes the product.
`default_nettype none

module mul8_booth (
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output wire signed [15:0] p
);
    // TODO: the multiples a, 2a, -a and -2a, as 10-bit signed numbers.
    // TODO: four Booth digits from b (with a 0 below b[0]), and for each one
    //       a 16-bit partial product: the right multiple, sign-extended,
    //       shifted left by twice the digit's position.
    // TODO: two csa instances take the four partial products down to two,
    //       and one adder makes p.
endmodule

`default_nettype wire
