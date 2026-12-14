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
    genvar i;
    generate
        for (i = 0; i < N; i++) begin : g_lane
            localparam int D = (REVERSE != 0) ? N - 1 - i : i;
            if (D == 0) begin : g_wire
                assign out[i] = in[i];
            end else begin : g_delay
                logic [W-1:0] r [D];
                always_ff @(posedge clk) begin
                    r[0] <= in[i];
                    for (int j = 1; j < D; j++) r[j] <= r[j-1];
                end
                assign out[i] = r[D-1];
            end
        end
    endgenerate
endmodule

`default_nettype wire
