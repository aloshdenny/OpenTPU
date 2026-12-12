// SPDX-License-Identifier: Apache-2.0
// Module 01: puts registers before and after an adder, so that static timing
// analysis measures the adder alone as a register-to-register path.
//   KIND 0: your ripple-carry adder (rca)
//   KIND 1: your carry-lookahead adder (cla)
//   KIND 2: a + b, leaving the choice of adder to the synthesis tool
// This file is given: you do not need to change it.
`default_nettype none

module adder_bench #(
    parameter int N    = 32,
    parameter int KIND = 0
) (
    input  wire         clk,
    input  wire [N-1:0] a,
    input  wire [N-1:0] b,
    input  wire         cin,
    output reg  [N-1:0] sum,
    output reg          cout
);
    reg  [N-1:0] a_q, b_q;
    reg          cin_q;
    wire [N-1:0] s;
    wire         co;

    generate
        if (KIND == 0) begin : g_rca
            rca #(.N(N)) u (.a(a_q), .b(b_q), .cin(cin_q), .sum(s), .cout(co));
        end else if (KIND == 1) begin : g_cla
            cla #(.N(N)) u (.a(a_q), .b(b_q), .cin(cin_q), .sum(s), .cout(co));
        end else begin : g_builtin
            assign {co, s} = {1'b0, a_q} + {1'b0, b_q} + {{N{1'b0}}, cin_q};
        end
    endgenerate

    always @(posedge clk) begin
        a_q   <= a;
        b_q   <= b;
        cin_q <= cin;
        sum   <= s;
        cout  <= co;
    end
endmodule

`default_nettype wire
