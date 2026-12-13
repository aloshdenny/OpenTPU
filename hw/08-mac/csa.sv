// SPDX-License-Identifier: Apache-2.0
// csa: a 3:2 compressor, W full adders side by side with no carry chain.
// Three numbers in, two out, with the same sum: s holds each column's sum bit
// and c each column's carry, moved one column left.
`default_nettype none

module csa #(
    parameter int W = 16
) (
    input  wire [W-1:0] x,
    input  wire [W-1:0] y,
    input  wire [W-1:0] z,
    output wire [W-1:0] s,
    output wire [W-1:0] c
);
    // s + c == x + y + z (modulo 2^W). The carry out of the top bit is lost.
    wire [W-2:0] maj = (x[W-2:0] & y[W-2:0]) | (x[W-2:0] & z[W-2:0]) | (y[W-2:0] & z[W-2:0]);
    assign s = x ^ y ^ z;
    assign c = {maj, 1'b0};
endmodule

`default_nettype wire
