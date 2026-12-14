// SPDX-License-Identifier: Apache-2.0
// array_db: module 09's systolic array, built from pe_db, so it can load the
// next weight matrix while it multiplies by the current one.
//
// Loading. w_load shifts one row into the top of the shadow weights, as in
// module 09: N edges load a matrix, and the rows go in last first.
//
// Switching. x_swap goes in with an x (x_valid = 1). That vector, and every
// one after it, uses the matrix in the shadow weights. x_swap goes through
// the skew with x, so the switch reaches row k k edges late, and then moves
// right with the vector: PE (k, n) switches k+n edges after the vector went
// in. The shadow weights must not change until the switch has reached the
// last PE: wait 2N-2 edges after an x_swap before the next w_load.
//
// Timing is module 09's: a vector's y comes out LAT = 2N-1 edges after it.
`default_nettype none

module array_db #(
    parameter int N = 8
) (
    input  wire                 clk,
    input  wire                 rst,
    input  wire                 w_load,
    input  wire  [N-1:0][7:0]   w_row,
    input  wire                 x_valid,
    input  wire                 x_swap,
    input  wire  [N-1:0][7:0]   x,
    output logic                y_valid,
    output logic [N-1:0][31:0]  y
);
    localparam int LAT = 2 * N - 1;

    // TODO: module 09's systolic_array, with three changes:
    //   - each skew lane is 9 bits: {x_swap & x_valid, x[k]};
    //   - pe_db instead of pe, with a wire for the flag beside each activation;
    //   - no KIND or ACC_W parameters: the products are a * b, 32-bit sums.
endmodule

`default_nettype wire
