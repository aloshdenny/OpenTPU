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

    // Each lane of the skew carries the activation and the switch flag.
    wire [N-1:0][8:0] lanes_in, lanes;
    genvar k, n;
    generate
        for (k = 0; k < N; k++) begin : g_in
            assign lanes_in[k] = {x_swap & x_valid, x[k]};
        end
    endgenerate
    skew #(.N(N), .W(9), .REVERSE(0)) u_skew (.clk(clk), .in(lanes_in), .out(lanes));

    wire [7:0]  a [N][N+1];
    wire        f [N][N+1];
    wire [31:0] p [N+1][N];
    wire [7:0]  w [N+1][N];
    wire [N-1:0][31:0] bottom;

    generate
        for (k = 0; k < N; k++) begin : g_left
            assign a[k][0] = lanes[k][7:0];
            assign f[k][0] = lanes[k][8];
        end
        for (n = 0; n < N; n++) begin : g_top
            assign p[0][n] = '0;
            assign w[0][n] = w_row[n];
            assign bottom[n] = p[N][n];
        end
        for (k = 0; k < N; k++) begin : g_row
            for (n = 0; n < N; n++) begin : g_col
                pe_db u_pe (
                    .clk(clk), .w_load(w_load),
                    .w_in(w[k][n]), .w_out(w[k+1][n]),
                    .a_in(a[k][n]), .f_in(f[k][n]),
                    .a_out(a[k][n+1]), .f_out(f[k][n+1]),
                    .p_in(p[k][n]), .p_out(p[k+1][n])
                );
            end
        end
    endgenerate

    skew #(.N(N), .W(32), .REVERSE(1)) u_deskew (.clk(clk), .in(bottom), .out(y));

    logic [LAT-1:0] valid;
    always_ff @(posedge clk) begin
        if (rst) valid <= '0;
        else     valid <= {valid[LAT-2:0], x_valid};
    end
    assign y_valid = valid[LAT-1];
endmodule

`default_nettype wire
