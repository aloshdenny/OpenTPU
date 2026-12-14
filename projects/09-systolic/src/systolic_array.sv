// SPDX-License-Identifier: Apache-2.0
// systolic_array: an N x N weight-stationary array of pe, with the input
// skew and the output deskew, so that from outside it multiplies a stream
// of row vectors by a stored N x N INT8 matrix W:
//
//   y = x W        y[n] = sum over k of x[k] * W[k][n]
//
// Loading W. With w_load = 1, every PE takes the weight of the PE above it,
// and the top row takes w_row (lane n goes to column n). After N such edges
// row k holds what went in on edge N-1-k, so send the rows of W last first:
// W[N-1], then W[N-2], ..., then W[0]. Only load while no activation is in
// the array (from the first x_valid of a batch until its last y_valid).
//
// Streaming. On every edge with x_valid = 1, lane k of x is x[k]. Exactly
// LAT = 2N-1 edges later y_valid is 1 and y holds that vector's product,
// lane n = y[n], wrapped to ACC_W bits. A new x can go in on every edge, so
// in steady state the array does N*N multiply-accumulates per cycle. When
// x_valid = 0, x is ignored and the matching y_valid is 0.
//
// Inside: row k of the PE grid gets x[k] k edges late (skew), activations
// move right one PE per edge, partial sums move down one PE per edge, and
// column n's result leaves the bottom row N+n edges after its x went in. The
// deskew delays column n by N-1-n more edges, so all of y leaves together.
`default_nettype none

module systolic_array #(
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
    localparam int LAT = 2 * N - 1;

    // TODO: the skew in front of the grid (a skew instance, REVERSE = 0).
    // TODO: the N x N grid of pe in a nested generate loop. Declare the wires
    //       between PEs first: one more column of activations than PEs, one
    //       more row of partial sums and of weights. The top row's p_in is 0
    //       and its w_in is w_row.
    // TODO: the deskew on the bottom row's partial sums (REVERSE = 1).
    // TODO: y_valid: x_valid delayed LAT edges, through flops that reset.
endmodule

`default_nettype wire
