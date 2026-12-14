// SPDX-License-Identifier: Apache-2.0
// dot_array: the same job and the same ports as systolic_array, done with
// N dot-product units instead of a wavefront.
//
// Weights load exactly as in systolic_array (w_load shifts the rows down a
// column of registers; send W[N-1] first). On every edge, y[n] becomes
// sum over k of x[k] * W[k][n], all in one cycle: N*N multipliers whose
// products go through N adder trees. So LAT = 1: y_valid is x_valid one
// edge late. Each x[k] drives N multipliers at once (a broadcast), and the
// clock has to wait for a multiplier plus log2(N) levels of adders.
`default_nettype none

module dot_array #(
    parameter int N     = 4,
    parameter int KIND  = 0,
    parameter int ACC_W = 32
) (
    input  wire                     clk,
    input  wire                     rst,
    input  wire                     w_load,
    input  wire  [N-1:0][7:0]       w_row,
    input  wire                     x_valid,
    input  wire  [N-1:0][7:0]       x,
    output logic                    y_valid,
    output logic [N-1:0][ACC_W-1:0] y
);
    // TODO: N rows of N weights, shifted down on w_load (row 0 takes w_row).
    // TODO: the N * N products, sign-extended to ACC_W bits.
    // TODO: the N sums, in an always_comb block.
    // TODO: y <= the sums and y_valid <= x_valid (reset to 0), on every edge.
endmodule

`default_nettype wire
