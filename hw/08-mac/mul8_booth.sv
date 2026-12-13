// SPDX-License-Identifier: Apache-2.0
// mul8_booth: an 8 x 8 signed multiplier with radix-4 Booth encoding and a
// carry-save adder tree.
//
// Booth encoding. Look at b two bits at a time, with one bit of overlap:
// digit i is -2*b[2i+1] + b[2i] + b[2i-1] (with b[-1] = 0), a number from -2
// to 2, and b = sum of digit_i * 4^i. So a * b needs only four partial
// products, each one of 0, a, 2a, -a or -2a: a shift, a negation and a mux,
// instead of eight rows of AND gates.
//
// Carry-save addition. A 3:2 compressor (a row of full adders with no carry
// chain) turns three numbers into two with the same sum, in the delay of one
// full adder. Two of them take the four partial products down to two, and
// one ordinary adder at the end makes the product.
`default_nettype none

module mul8_booth (
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output wire signed [15:0] p
);
    // The five multiples of a, as 10-bit signed numbers. The negations are
    // computed once and shared by all four digits.
    wire signed [9:0] one = {{2{a[7]}}, a};
    wire signed [9:0] two = {a[7], a, 1'b0};
    wire signed [9:0] neg_one = -one;
    wire signed [9:0] neg_two = -two;

    wire [8:0]  bx = {b, 1'b0};  // b with the b[-1] = 0 bit below it
    wire [63:0] pp;              // pp[16*i +: 16]: digit i's partial product, in place

    genvar i;
    generate
        for (i = 0; i < 4; i = i + 1) begin : g_digit
            wire [2:0] bits = bx[2*i +: 3];
            logic [9:0] mult;
            always_comb begin
                case (bits)
                    3'b001, 3'b010: mult = one;
                    3'b011:         mult = two;
                    3'b100:         mult = neg_two;
                    3'b101, 3'b110: mult = neg_one;
                    default:        mult = 10'd0;  // 000 and 111: digit 0
                endcase
            end
            // Sign-extend to 16 bits, then shift into place by 2i.
            wire [15:0] ext = {{6{mult[9]}}, mult};
            assign pp[16*i +: 16] = ext << (2 * i);
        end
    endgenerate

    wire [15:0] s1, c1, s2, c2;
    csa #(.W(16)) l1 (.x(pp[15:0]), .y(pp[31:16]), .z(pp[47:32]), .s(s1), .c(c1));
    csa #(.W(16)) l2 (.x(s1),       .y(c1),        .z(pp[63:48]), .s(s2), .c(c2));
    assign p = s2 + c2;
endmodule

`default_nettype wire
