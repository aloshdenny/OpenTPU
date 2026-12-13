// SPDX-License-Identifier: Apache-2.0
// mac_bench: mac_int8 with its inputs registered, for hardening only. With
// flip-flops on both sides, the critical path is the multiplier and the
// accumulator's adder, not the chip's pins. Given: do not change it.
`default_nettype none

module mac_bench #(
    parameter int KIND = 0
) (
    input  wire               clk,
    input  wire               rst,
    input  wire               en,
    input  wire               clear,
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output wire signed [31:0] acc,
    output wire               sat
);
    logic              en_q, clear_q;
    logic signed [7:0] a_q, b_q;
    always_ff @(posedge clk) begin
        en_q    <= en;
        clear_q <= clear;
        a_q     <= a;
        b_q     <= b;
    end
    mac_int8 #(.KIND(KIND)) mac (
        .clk(clk), .rst(rst), .en(en_q), .clear(clear_q),
        .a(a_q), .b(b_q), .acc(acc), .sat(sat)
    );
endmodule

`default_nettype wire
