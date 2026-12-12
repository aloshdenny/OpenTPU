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
    wire [N:0] c;
    assign c[0] = cin;

    genvar i;
    generate
        for (i = 0; i < N; i = i + 1) begin : bit_
            full_adder fa (
                .a(a[i]), .b(b[i]), .cin(c[i]),
                .sum(sum[i]), .cout(c[i+1])
            );
        end
    endgenerate

    assign cout = c[N];
endmodule

`default_nettype wire
