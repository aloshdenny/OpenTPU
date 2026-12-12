// SPDX-License-Identifier: Apache-2.0
// Module 02: the ALU. 16-bit add, subtract and multiply (low 16 bits).
`default_nettype none

module alu (
    input  wire [1:0]  op,   // 0 add, 1 sub, 2 mul (3: same as add)
    input  wire [15:0] a,
    input  wire [15:0] b,
    output reg  [15:0] y
);
    always_comb begin
        // TODO: y = a + b, a - b or a * b, chosen by op. Keep the low 16 bits.
        // Treat op 3 like op 0. Here you may use +, - and *: the adders of
        // module 01 have made their point.
        y = 16'd0;
    end
endmodule

`default_nettype wire
