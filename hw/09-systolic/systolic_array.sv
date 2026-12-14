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

    // The grid's wires. a[k][n] enters PE (k, n) from the left, p[k][n] from
    // above and w[k][n] is the weight coming down into it.
    wire [7:0]       a [N][N+1];
    wire [ACC_W-1:0] p [N+1][N];
    wire [7:0]       w [N+1][N];

    wire [N-1:0][7:0]       x_skewed;
    wire [N-1:0][ACC_W-1:0] bottom;

    skew #(.N(N), .W(8), .REVERSE(0)) u_skew (.clk(clk), .in(x), .out(x_skewed));

    genvar k, n;
    generate
        for (k = 0; k < N; k++) begin : g_left
            assign a[k][0] = x_skewed[k];
        end
        for (n = 0; n < N; n++) begin : g_top
            assign p[0][n] = '0;
            assign w[0][n] = w_row[n];
            assign bottom[n] = p[N][n];
        end
        for (k = 0; k < N; k++) begin : g_row
            for (n = 0; n < N; n++) begin : g_col
                pe #(.KIND(KIND), .ACC_W(ACC_W)) u_pe (
                    .clk(clk), .w_load(w_load),
                    .w_in(w[k][n]),  .w_out(w[k+1][n]),
                    .a_in(a[k][n]),  .a_out(a[k][n+1]),
                    .p_in(p[k][n]),  .p_out(p[k+1][n])
                );
            end
        end
    endgenerate

    skew #(.N(N), .W(ACC_W), .REVERSE(1)) u_deskew (.clk(clk), .in(bottom), .out(y));

    // x_valid, LAT edges late. Control is reset; data is not.
    logic [LAT-1:0] valid;
    always_ff @(posedge clk) begin
        if (rst) valid <= '0;
        else     valid <= {valid[LAT-2:0], x_valid};
    end
    assign y_valid = valid[LAT-1];

    // a[k][N] and w[N][n], the activations leaving the right edge and the
    // weights leaving the bottom, go nowhere: synthesis removes them.
endmodule

`default_nettype wire
