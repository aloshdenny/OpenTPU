// SPDX-License-Identifier: Apache-2.0
// pe: one processing element of a weight-stationary systolic array.
//
// It holds one INT8 weight. On every rising edge:
//   - if w_load, the weight becomes w_in (otherwise it stays);
//   - a_out becomes a_in, so the activation moves one PE to the right;
//   - p_out becomes p_in + a_in * weight, so the partial sum moves one PE
//     down with one more product in it.
// w_out is the stored weight, wired to the w_in of the PE below: with w_load
// held, the weights of a column shift down one PE per edge.
//
// The partial sum wraps around at ACC_W bits, like two's complement. It
// never needs to saturate: with ACC_W = 32 it cannot overflow before a
// column has 131,071 rows (module 08's acc_bits).
//
// There is no reset. Every register here is data that the next valid input
// overwrites, and flip-flops without a reset are smaller. Control (valid
// bits) is reset in systolic_array.
//
// KIND picks the multiplier, as in module 08's mac_int8: 0 the synthesiser's
// own, 1 mul8_array, 2 mul8_booth.
`default_nettype none

module pe #(
    parameter int KIND  = 0,
    parameter int ACC_W = 32
) (
    input  wire                     clk,
    input  wire                     w_load,
    input  wire signed [7:0]        w_in,
    output logic signed [7:0]       w_out,
    input  wire signed [7:0]        a_in,
    output logic signed [7:0]       a_out,
    input  wire signed [ACC_W-1:0]  p_in,
    output logic signed [ACC_W-1:0] p_out
);
    wire signed [15:0] prod;
    generate
        if (KIND == 1) begin : g_array
            mul8_array u_mul (.a(a_in), .b(w_out), .p(prod));
        end else if (KIND == 2) begin : g_booth
            mul8_booth u_mul (.a(a_in), .b(w_out), .p(prod));
        end else begin : g_builtin
            wire signed [15:0] a16 = {{8{a_in[7]}}, a_in};
            wire signed [15:0] w16 = {{8{w_out[7]}}, w_out};
            assign prod = a16 * w16;
        end
    endgenerate

    wire signed [ACC_W-1:0] prod_ext = {{(ACC_W-16){prod[15]}}, prod};

    always_ff @(posedge clk) begin
        if (w_load) w_out <= w_in;
        a_out <= a_in;
        p_out <= p_in + prod_ext;
    end
endmodule

`default_nettype wire
