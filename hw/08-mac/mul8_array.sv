// SPDX-License-Identifier: Apache-2.0
// mul8_array: an 8 x 8 signed multiplier built as an array of full adders.
//
// Signed operands use the modified Baugh-Wooley trick. Write a and b in two's
// complement: the top bit of each has weight -2^7 instead of +2^7. Expanding
// a * b gives 64 one-bit products a[i] & b[j] with weight 2^(i+j), where the
// 14 products that pair one sign bit with one ordinary bit are negative.
// Each negative term -x * 2^k equals (~x) * 2^k - 2^k, and the 14 leftover
// -2^k terms add up to a constant. Modulo 2^16 that constant is 2^8 + 2^15.
// So: invert those 14 bits, add 2^8 + 2^15, and every partial product is a
// plain unsigned bit.
//
// The array then adds the eight rows one at a time. Row j is shifted left by
// j and added to the running sum with a ripple of full adders. The longest
// carry chain crosses every row: that is why this multiplier is slow.
`default_nettype none

module mul8_array (
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output wire signed [15:0] p
);
    // pp[8*j + i] is partial-product bit i of row j.
    wire [63:0]  pp;
    // sum[16*j +: 16] is the running sum after adding rows 0 to j.
    wire [127:0] sum;

    genvar i, j, k;
    generate
        for (j = 0; j < 8; j = j + 1) begin : g_row
            for (i = 0; i < 8; i = i + 1) begin : g_bit
                if ((i == 7) != (j == 7)) begin : g_neg
                    assign pp[8*j + i] = ~(a[i] & b[j]);
                end else begin : g_pos
                    assign pp[8*j + i] = a[i] & b[j];
                end
            end
        end

        // Row 0, plus the constant 2^8 + 2^15 in the free bits above it.
        assign sum[15:0] = {1'b1, 6'b0, 1'b1, pp[7:0]};

        for (j = 1; j < 8; j = j + 1) begin : g_add
            /* verilator lint_off UNUSEDSIGNAL */
            wire [16:0] carry;  // only carry[j] to carry[15] are used
            /* verilator lint_on UNUSEDSIGNAL */
            assign carry[j] = 1'b0;
            for (k = 0; k < 16; k = k + 1) begin : g_col
                if (k < j) begin : g_pass
                    // Bits below j are not touched by this row.
                    assign sum[16*j + k] = sum[16*(j-1) + k];
                end else begin : g_fa
                    // Row j's bit k - j, or nothing once the row has ended.
                    wire x;
                    if (k - j < 8) begin : g_in
                        assign x = pp[8*j + k - j];
                    end else begin : g_zero
                        assign x = 1'b0;
                    end
                    full_adder fa (
                        .a(sum[16*(j-1) + k]), .b(x), .cin(carry[k]),
                        .sum(sum[16*j + k]), .cout(carry[k + 1])
                    );
                end
            end
        end
    endgenerate

    assign p = sum[127:112];
endmodule

`default_nettype wire
