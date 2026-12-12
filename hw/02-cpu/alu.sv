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
        case (op)
            2'd1:    y = a - b;
            2'd2:    y = a * b;
            default: y = a + b;
        endcase
    end
endmodule

`default_nettype wire
