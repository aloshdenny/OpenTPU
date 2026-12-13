// SPDX-License-Identifier: Apache-2.0
// mac_int8: multiply two INT8 numbers and add the product to an accumulator.
//
// On each rising edge with en = 1:
//   acc <= (clear ? 0 : acc) + a * b
// so the first product of a new dot product goes in with clear = 1, and the
// rest with clear = 0. With en = 0, nothing changes.
//
// When the sum does not fit in ACC_W signed bits:
//   SATURATE = 1: acc becomes the largest or smallest ACC_W-bit number,
//   SATURATE = 0: acc wraps around, as two's complement does.
// Either way `sat` goes to 1 and stays there until the next clear (a clear
// whose own sum overflows sets it again) or reset.
//
// KIND picks the multiplier: 0 the synthesiser's own (a * b), 1 mul8_array,
// 2 mul8_booth.
`default_nettype none

module mac_int8 #(
    parameter int KIND     = 0,
    parameter int ACC_W    = 32,
    parameter int SATURATE = 1
) (
    input  wire                     clk,
    input  wire                     rst,
    input  wire                     en,
    input  wire                     clear,
    input  wire signed [7:0]        a,
    input  wire signed [7:0]        b,
    output logic signed [ACC_W-1:0] acc,
    output logic                    sat
);
    // TODO: p = a * b, from the multiplier KIND picks (a generate if).
    //       For KIND 0, mind the widths: an 8-bit times an 8-bit number in
    //       an 8-bit context keeps only 8 bits.
    // TODO: the sum, one bit wider than the accumulator, and whether it fits.
    // TODO: the clocked logic: reset, then on en the new acc and sat.
endmodule

`default_nettype wire
