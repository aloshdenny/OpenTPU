// SPDX-License-Identifier: Apache-2.0
// mac_int8: multiply two INT8 numbers and add the product to an accumulator.
//
// On each rising edge with en = 1:
//   acc <= (clear ? 0 : acc) + a * b
// so the first product of a new dot product goes in with clear = 1, and the
// rest with clear = 0. With en = 0, nothing changes.
//
// When the sum does not fit in ACC_W signed bits:
//   SATURATE = 1: acc becomes the largest or smallest ACC_W-bit number,
//   SATURATE = 0: acc wraps around, as two's complement does.
// Either way `sat` goes to 1 and stays there until the next clear (a clear
// whose own sum overflows sets it again) or reset.
//
// KIND picks the multiplier: 0 the synthesiser's own (a * b), 1 mul8_array,
// 2 mul8_booth.
`default_nettype none

module mac_int8 #(
    parameter int KIND     = 0,
    parameter int ACC_W    = 32,
    parameter int SATURATE = 1
) (
    input  wire                     clk,
    input  wire                     rst,
    input  wire                     en,
    input  wire                     clear,
    input  wire signed [7:0]        a,
    input  wire signed [7:0]        b,
    output logic signed [ACC_W-1:0] acc,
    output logic                    sat
);
    wire signed [15:0] p;
    generate
        if (KIND == 1) begin : g_array
            mul8_array u_mul (.a(a), .b(b), .p(p));
        end else if (KIND == 2) begin : g_booth
            mul8_booth u_mul (.a(a), .b(b), .p(p));
        end else begin : g_builtin
            // The product of two 8-bit numbers always fits in 16 bits, so
            // multiplying them as 16-bit numbers (mod 2^16) is exact.
            wire signed [15:0] a16 = {{8{a[7]}}, a};
            wire signed [15:0] b16 = {{8{b[7]}}, b};
            assign p = a16 * b16;
        end
    endgenerate

    localparam logic signed [ACC_W-1:0] MAX = {1'b0, {(ACC_W-1){1'b1}}};
    localparam logic signed [ACC_W-1:0] MIN = {1'b1, {(ACC_W-1){1'b0}}};

    // One bit wider than the accumulator, so the true sum always fits.
    wire signed [ACC_W:0] base = clear ? {(ACC_W+1){1'b0}} : {acc[ACC_W-1], acc};
    wire signed [ACC_W:0] p_ext = {{(ACC_W-15){p[15]}}, p};
    wire signed [ACC_W:0] sum = base + p_ext;
    // It fits in ACC_W bits exactly when the top two bits agree.
    wire over = sum[ACC_W] != sum[ACC_W-1];

    always_ff @(posedge clk) begin
        if (rst) begin
            acc <= '0;
            sat <= 1'b0;
        end else if (en) begin
            if (over && SATURATE != 0) acc <= sum[ACC_W] ? MIN : MAX;
            else                       acc <= sum[ACC_W-1:0];
            sat <= (sat && !clear) || over;
        end
    end
endmodule

`default_nettype wire
