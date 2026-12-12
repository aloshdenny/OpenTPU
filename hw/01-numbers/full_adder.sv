// SPDX-License-Identifier: Apache-2.0
// Module 01: a one-bit full adder, built from gates.
`default_nettype none

module full_adder (
    input  wire a,
    input  wire b,
    input  wire cin,
    output wire sum,
    output wire cout
);
    assign sum  = a ^ b ^ cin;
    assign cout = (a & b) | (cin & (a ^ b));
endmodule

`default_nettype wire
