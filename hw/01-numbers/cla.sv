// SPDX-License-Identifier: Apache-2.0
// Module 01: an N-bit carry-lookahead adder made of 4-bit lookahead blocks.
//
// Inside a block every carry is computed straight from the inputs, with no
// chain: for each bit, generate g = a & b and propagate p = a ^ b, then
//   c1 = g0 | p0 c0
//   c2 = g1 | p1 g0 | p1 p0 c0
//   c3 = g2 | p2 g1 | p2 p1 g0 | p2 p1 p0 c0
//   c4 = g3 | p3 g2 | p3 p2 g1 | p3 p2 p1 g0 | p3 p2 p1 p0 c0
// and sum_i = p_i ^ c_i. The blocks are chained: block k's c4 is block k+1's c0.
// N must be a multiple of 4. Do not use the + operator on the data.
`default_nettype none

module cla4 (
    input  wire [3:0] a,
    input  wire [3:0] b,
    input  wire       cin,
    output wire [3:0] sum,
    output wire       cout
);
    wire [3:0] g = a & b;
    wire [3:0] p = a ^ b;
    wire [4:0] c;

    assign c[0] = cin;
    assign c[1] = g[0] | (p[0] & c[0]);
    assign c[2] = g[1] | (p[1] & g[0]) | (p[1] & p[0] & c[0]);
    assign c[3] = g[2] | (p[2] & g[1]) | (p[2] & p[1] & g[0]) | (p[2] & p[1] & p[0] & c[0]);
    assign c[4] = g[3] | (p[3] & g[2]) | (p[3] & p[2] & g[1]) | (p[3] & p[2] & p[1] & g[0])
                | (p[3] & p[2] & p[1] & p[0] & c[0]);

    assign sum  = p ^ c[3:0];
    assign cout = c[4];
endmodule

module cla #(
    parameter int N = 8
) (
    input  wire [N-1:0] a,
    input  wire [N-1:0] b,
    input  wire         cin,
    output wire [N-1:0] sum,
    output wire         cout
);
    localparam int BLOCKS = N / 4;
    wire [BLOCKS:0] c;
    assign c[0] = cin;

    genvar k;
    generate
        for (k = 0; k < BLOCKS; k = k + 1) begin : block
            cla4 u (
                .a(a[4*k +: 4]), .b(b[4*k +: 4]), .cin(c[k]),
                .sum(sum[4*k +: 4]), .cout(c[k+1])
            );
        end
    endgenerate

    assign cout = c[BLOCKS];
endmodule

`default_nettype wire
