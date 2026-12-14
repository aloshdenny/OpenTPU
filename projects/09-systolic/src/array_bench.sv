// SPDX-License-Identifier: Apache-2.0
// array_bench: systolic_array (DOT = 0) or dot_array (DOT = 1) with its
// inputs registered, for hardening only, so that every path starts and ends
// at a flip-flop inside the block. Given: do not change it.
`default_nettype none

module array_bench #(
    parameter int N    = 4,
    parameter int KIND = 0,
    parameter int DOT  = 0
) (
    input  wire               clk,
    input  wire               rst,
    input  wire               w_load,
    input  wire  [N-1:0][7:0] w_row,
    input  wire               x_valid,
    input  wire  [N-1:0][7:0] x,
    output wire               y_valid,
    output wire  [N-1:0][31:0] y
);
    logic              w_load_q, x_valid_q;
    logic [N-1:0][7:0] w_row_q, x_q;
    always_ff @(posedge clk) begin
        w_load_q  <= w_load;
        x_valid_q <= x_valid;
        w_row_q   <= w_row;
        x_q       <= x;
    end
    generate
        if (DOT != 0) begin : g_dot
            dot_array #(.N(N), .KIND(KIND)) u_array (
                .clk(clk), .rst(rst), .w_load(w_load_q), .w_row(w_row_q),
                .x_valid(x_valid_q), .x(x_q), .y_valid(y_valid), .y(y)
            );
        end else begin : g_systolic
            systolic_array #(.N(N), .KIND(KIND)) u_array (
                .clk(clk), .rst(rst), .w_load(w_load_q), .w_row(w_row_q),
                .x_valid(x_valid_q), .x(x_q), .y_valid(y_valid), .y(y)
            );
        end
    endgenerate
endmodule

`default_nettype wire
