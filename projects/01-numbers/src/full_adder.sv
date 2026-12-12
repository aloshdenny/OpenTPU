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
    // TODO: sum is 1 when an odd number of a, b and cin are 1.
    // TODO: cout is 1 when at least two of them are 1.
    // Use only &, | and ^ (one assign each).
endmodule

`default_nettype wire
