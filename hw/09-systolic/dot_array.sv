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
    // The weights: wt[k] is row k of W.
    logic [N-1:0][7:0] wt [N];
    always_ff @(posedge clk) begin
        if (w_load) begin
            wt[0] <= w_row;
            for (int k = 1; k < N; k++) wt[k] <= wt[k-1];
        end
    end

    // Every product, sign-extended to ACC_W bits.
    wire [ACC_W-1:0] prod [N][N];
    genvar k, n;
    generate
        for (k = 0; k < N; k++) begin : g_row
            for (n = 0; n < N; n++) begin : g_col
                wire signed [15:0] p;
                if (KIND == 1) begin : g_array
                    mul8_array u_mul (.a(x[k]), .b(wt[k][n]), .p(p));
                end else if (KIND == 2) begin : g_booth
                    mul8_booth u_mul (.a(x[k]), .b(wt[k][n]), .p(p));
                end else begin : g_builtin
                    wire signed [15:0] a16 = {{8{x[k][7]}}, x[k]};
                    wire signed [15:0] w16 = {{8{wt[k][n][7]}}, wt[k][n]};
                    assign p = a16 * w16;
                end
                assign prod[k][n] = {{(ACC_W-16){p[15]}}, p};
            end
        end
    endgenerate

    // The sums. Written as a loop, the synthesiser builds each one as an
    // adder tree of its own choosing.
    logic [N-1:0][ACC_W-1:0] sum;
    always_comb begin
        for (int c = 0; c < N; c++) begin
            sum[c] = '0;
            for (int r = 0; r < N; r++) sum[c] = sum[c] + prod[r][c];
        end
    end

    always_ff @(posedge clk) begin
        y <= sum;
        if (rst) y_valid <= 1'b0;
        else     y_valid <= x_valid;
    end
endmodule

`default_nettype wire
