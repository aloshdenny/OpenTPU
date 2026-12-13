// SPDX-License-Identifier: Apache-2.0
// fma_bf16: y = a * b + c in BF16, with one rounding at the end.
//
// The rules are module 01's: a subnormal input counts as zero (keeping its
// sign), the result is rounded to nearest with ties to even, a result too
// small to be a normal number becomes a zero with the result's sign, one too
// big becomes infinity, and every NaN result is 0x7FC0.
//
// Special cases, in order: any NaN input, inf * 0, or inf - inf gives NaN.
// Otherwise an infinite product, or else an infinite c, is the result. An
// exact zero result is -0 only when a * b and c are both -0; any other exact
// zero, such as x - x, is +0.
//
// The datapath, combinational:
//  1. Unpack. A normal significand is 1.fff_ffff, the 8-bit integer 128 + f.
//  2. Multiply the significands: 8 x 8 = 16 bits, exact. Put c's significand
//     in the same 16-bit frame by shifting it left 7. Both numbers are now
//     m * 2^(E - 141), with E = ea + eb - 127 for the product and E = ec for c.
//  3. Align. Shift the one with the smaller E right by the difference, keeping
//     G guard bits, and OR every bit shifted out past them into one sticky bit.
//  4. Add, or subtract when the signs differ. A negative difference flips the
//     result's sign.
//  5. Normalise: find the leading 1 and shift it to the top.
//  6. Round: keep 8 bits, look at the next bit (round) and everything below it
//     (sticky). Round up when round = 1 and (sticky = 1 or the kept LSB = 1).
//     Rounding 1111_1111 up carries out: the exponent goes up by one.
//  7. Pack, or overflow to infinity, or flush to zero.
`default_nettype none

module fma_bf16 (
    input  wire  [15:0] a,
    input  wire  [15:0] b,
    input  wire  [15:0] c,
    output logic [15:0] y
);
    localparam int G = 3;  // guard bits below the 16-bit significands

    // 1. Unpack.
    wire       sa = a[15], sb = b[15], sc = c[15];
    wire [7:0] ea = a[14:7], eb = b[14:7], ec = c[14:7];
    wire [6:0] fa = a[6:0], fb = b[6:0], fc = c[6:0];

    wire za = ea == 8'd0, zb = eb == 8'd0, zc = ec == 8'd0;  // zero or subnormal
    wire ia = ea == 8'hFF && fa == 7'd0;
    wire ib = eb == 8'hFF && fb == 7'd0;
    wire ic = ec == 8'hFF && fc == 7'd0;
    wire na = ea == 8'hFF && fa != 7'd0;
    wire nb = eb == 8'hFF && fb != 7'd0;
    wire nc = ec == 8'hFF && fc != 7'd0;

    wire sp = sa ^ sb;   // the product's sign
    wire pz = za || zb;  // the product is zero

    // 2. Both significands in one frame: m * 2^(E - 141).
    wire [15:0] ma16 = {8'd0, 1'b1, fa};
    wire [15:0] mb16 = {8'd0, 1'b1, fb};
    wire [15:0] mp = pz ? 16'd0 : ma16 * mb16;
    wire [15:0] mc = zc ? 16'd0 : {1'b0, 1'b1, fc, 7'd0};
    wire signed [10:0] e_p = $signed({3'b0, ea}) + $signed({3'b0, eb}) - 11'sd127;
    wire signed [10:0] e_c = $signed({3'b0, ec});

    // 3. Align the smaller one to the bigger one.
    wire p_big = !pz && (zc || e_p >= e_c);
    wire [15:0] m_big    = p_big ? mp : mc;
    wire [15:0] m_small  = p_big ? mc : mp;
    wire        s_big  = p_big ? sp : sc;
    wire        s_small = p_big ? sc : sp;
    wire signed [10:0] e_big = p_big ? e_p : e_c;
    // When the smaller one is zero this difference is meaningless, and harmless.
    wire signed [10:0] diff = p_big ? e_p - e_c : e_c - e_p;
    wire [4:0] d = diff > 11'sd31 ? 5'd31 : diff[4:0];

    wire [16+G-1:0] m_small_g = {m_small, {G{1'b0}}};
    wire [16+G-1:0] m_small_sh = m_small_g >> d;
    wire sticky = (m_small_sh << d) != m_small_g;  // a 1 was shifted out

    // 4. Add or subtract, with the sticky bit as one more bit at the bottom.
    wire [16+G+1:0] bx = {1'b0, m_big, {G{1'b0}}, 1'b0};
    wire [16+G+1:0] sx = {1'b0, m_small_sh, sticky};
    wire subtract = s_big != s_small;
    wire negative = subtract && sx > bx;
    wire [16+G+1:0] mag = !subtract ? bx + sx : (negative ? sx - bx : bx - sx);
    wire s = negative ? s_small : s_big;

    // 5 to 7.
    localparam int M = 16 + G + 2;  // width of mag
    localparam int TOP_I = M - 1;
    localparam int E_OFF_I = 15 + G;
    localparam logic [4:0] TOP = TOP_I[4:0];
    localparam logic signed [10:0] E_OFF = E_OFF_I[10:0];
    integer i;
    logic [4:0] lead;
    logic [M-1:0] norm;
    logic round_bit, sticky_r, up;
    /* verilator lint_off UNUSEDSIGNAL */
    logic [8:0] kept;  // bit 8: rounding carried out. Bit 7: the hidden 1
    /* verilator lint_on UNUSEDSIGNAL */
    logic signed [10:0] e_out;
    always_comb begin
        lead = 5'd0;
        for (i = 0; i < M; i = i + 1)
            if (mag[i]) lead = i[4:0];
        norm = mag << (TOP - lead);
        round_bit = norm[M-9];
        sticky_r  = |norm[M-10:0];
        up = round_bit && (sticky_r || norm[M-8]);
        kept = {1'b0, norm[M-1:M-8]} + {8'd0, up};
        // The value is kept * 2^(e_big - 141 - G - 1 + lead - 7), so the
        // biased exponent of 1.xxx is that plus 7 + 127.
        e_out = e_big + $signed({6'd0, lead}) - E_OFF;
        if (kept[8]) begin
            kept = 9'd128;
            e_out = e_out + 11'sd1;
        end

        if (na || nb || nc || (ia && zb) || (ib && za) || ((ia || ib) && ic && sp != sc))
            y = 16'h7FC0;
        else if (ia || ib)
            y = {sp, 8'hFF, 7'd0};
        else if (ic)
            y = {sc, 8'hFF, 7'd0};
        else if (mag == '0)
            y = {sp & sc, 15'd0};
        else if (e_out >= 11'sd255)
            y = {s, 8'hFF, 7'd0};
        else if (e_out <= 11'sd0)
            y = {s, 15'd0};
        else
            y = {s, e_out[7:0], kept[6:0]};
    end
endmodule

`default_nettype wire
