// SPDX-License-Identifier: Apache-2.0
// skew: N lanes of W bits, each delayed by a different number of edges.
//
//   REVERSE = 0: lane i comes out i edges after it went in (lane 0 at once);
//   REVERSE = 1: lane i comes out N-1-i edges after it went in.
//
// A lane with no delay is a wire. The systolic array uses the first to stagger
// its input vector into a wavefront, and the second to line the outputs up
// again. There is no reset: these are data registers.
`default_nettype none

module skew #(
    parameter int N       = 4,
    parameter int W       = 8,
    parameter int REVERSE = 0
) (
    input  wire                  clk,
    input  wire  [N-1:0][W-1:0]  in,
    output logic [N-1:0][W-1:0]  out
);
    // TODO: a generate loop over the lanes. Work out lane i's delay D; with
    //       D = 0 the lane is a wire, otherwise a chain of D registers.
endmodule

`default_nettype wire
