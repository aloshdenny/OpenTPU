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
    // TODO: s + c must equal x + y + z, modulo 2^W, with no carry chain.
endmodule

`default_nettype wire
