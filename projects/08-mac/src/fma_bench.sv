// SPDX-License-Identifier: Apache-2.0
// fma_bench: fma_bf16 between two rows of flip-flops, for hardening only.
// Given: do not change it.
`default_nettype none

module fma_bench (
    input  wire        clk,
    input  wire [15:0] a,
    input  wire [15:0] b,
    input  wire [15:0] c,
    output logic [15:0] y
);
    logic [15:0] a_q, b_q, c_q;
    wire  [15:0] y_d;
    always_ff @(posedge clk) begin
        a_q <= a;
        b_q <= b;
        c_q <= c;
        y   <= y_d;
    end
    fma_bf16 fma (.a(a_q), .b(b_q), .c(c_q), .y(y_d));
endmodule

`default_nettype wire
