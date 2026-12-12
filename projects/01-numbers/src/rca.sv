// SPDX-License-Identifier: Apache-2.0
// Module 01: an N-bit ripple-carry adder: N full adders in a chain.
// Do not use the + operator on the data: build it from full_adder.
`default_nettype none

module rca #(
    parameter int N = 8
) (
    input  wire [N-1:0] a,
    input  wire [N-1:0] b,
    input  wire         cin,
    output wire [N-1:0] sum,
    output wire         cout
);
    wire [N:0] c;  // c[i] is the carry into bit i
    assign c[0] = cin;

    // TODO: a generate loop that places one full_adder per bit:
    //   bit i adds a[i], b[i] and c[i], writes sum[i] and passes its carry to c[i+1].

    assign cout = c[N];
endmodule

`default_nettype wire
