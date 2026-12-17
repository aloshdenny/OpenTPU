// SPDX-License-Identifier: Apache-2.0
// vpu: the vector unit. It works on VMEM rows of N INT8 lanes, through two
// read ports (a, b: a read on edge e returns its row on edge e + 1) and one
// write port. tests/golden.py has the arithmetic of every operation; this
// has the same timing, for an instruction issued on edge g:
//
//   ADD, LUT   row r read on g+1+r, written on g+5+r; free on g+count+4
//   LOADT      row r read on g+1+r; free on g+256/N+1
//   NORM       for each group q < count, starting on S = g + q*L, the rows
//   SOFTMAX    a + t*stride + q, t < nt, read and written as golden.py says
//              (NORM: L = 2nt+59, SOFTMAX: L = 3nt+38); free on g+count*L
//
// The rows read come from VMEM, across the die: the unit registers them as
// they arrive, so the wire and the arithmetic are on different edges. A row
// read on edge e is in that register from edge e + RD = e + 2. Every write
// then goes through two pipeline registers, PIPE = 2, so that no path from
// a read to a write is longer than one multiplier.
//
// err goes to 1, and stays there until reset, if start comes while the unit
// is not free. busy is 1 while anything is still to happen.
`default_nettype none

module vpu #(
    parameter int N = 8
) (
    input  wire                 clk,
    input  wire                 rst,
    // the instruction
    input  wire                 start,
    input  wire  [3:0]          op,
    input  wire  [15:0]         dst,
    input  wire  [15:0]         a,
    input  wire  [15:0]         b,
    input  wire  [15:0]         count,
    input  wire  [7:0]          nt,
    input  wire  [15:0]         stride,
    input  wire  [4:0]          k,
    input  wire  [15:0]         alpha,
    input  wire  [15:0]         beta,
    input  wire  [4:0]          shift,
    output logic                busy,
    output logic                err,
    // VMEM
    output logic                ra_en,
    output logic [15:0]         ra_row,
    input  wire  [N-1:0][7:0]   ra_data,
    output logic                rb_en,
    output logic [15:0]         rb_row,
    input  wire  [N-1:0][7:0]   rb_data,
    output logic                w_en,
    output logic [15:0]         w_row,
    output logic [N-1:0][7:0]   w_data
);
    localparam logic [3:0] ADD = 4'd1, LUT = 4'd2, LOADT = 4'd3, NORM = 4'd4, SOFTMAX = 4'd5;
    localparam int TROWS = 256 / N;
    localparam int LB = $clog2(N);
    localparam int PIPE = 2;   // the write pipeline's registers
    localparam logic [15:0] RD = 16'd2;   // a row read on edge e is in ra_q on e + RD
    localparam logic [15:0] NG = 16'd56;  // NORM's second pass reads from nt + NG
    localparam logic [15:0] SG = 16'd35;  // SOFTMAX's third pass reads from 2nt + SG

    // --- the instruction, held while it runs ------------------------------------
    logic        on;
    logic        f_add, f_lut, f_ldt, f_nrm, f_sm;   // the op, decoded
    logic [16:0] o_mula;       // ADD's alpha, or NORM's d
    logic [15:0] o_dst, o_a, o_b, o_cnt, o_st;
    logic [7:0]  o_nt;
    logic [4:0]  o_k, o_sh;
    logic [15:0] o_be;
    // The lengths, worked out at issue: the op's flags reach every lane, so
    // the control here must not wait for them.
    logic        o_grp;
    logic [15:0] o_glen, o_slen, o_qend;
    logic [15:0] cnt;          // ADD, LUT, LOADT: the edge, 0 .. count
    logic [15:0] q, c;         // NORM, SOFTMAX: the group, and its edge 1 .. L

    wire        grp  = o_grp;
    wire [15:0] nt16 = 16'(o_nt);
    wire [15:0] glen = o_glen;
    wire [15:0] rlen = f_ldt ? 16'(TROWS) : o_cnt;            // streaming: rows read
    wire [15:0] slen = o_slen;
    wire        last = grp ? (q == o_qend && c == glen) : cnt == slen;
    wire        free = !on || last;

    always_ff @(posedge clk) begin
        if (rst) begin
            on  <= 1'b0;
            err <= 1'b0;
        end else begin
            if (on) begin
                if (last) on <= 1'b0;
                cnt <= cnt + 16'd1;
                if (c == glen) begin
                    q <= q + 16'd1;
                    c <= 16'd1;
                end else begin
                    c <= c + 16'd1;
                end
            end
            if (start) begin
                if (free) begin
                    on    <= op == LOADT || ((op == ADD || op == LUT || op == NORM || op == SOFTMAX)
                                             && count != 16'd0);
                    f_add <= op == ADD;
                    f_lut <= op == LUT;
                    f_ldt <= op == LOADT;
                    f_nrm <= op == NORM;
                    f_sm  <= op == SOFTMAX;
                    o_mula <= op == NORM ? 17'(16'(nt) << LB) : {1'b0, alpha};
                    o_dst <= dst;
                    o_a   <= a;
                    o_b   <= b;
                    o_cnt <= count;
                    o_nt  <= nt;
                    o_st  <= stride;
                    o_k   <= k;
                    o_be  <= beta;
                    o_sh  <= shift;
                    o_grp  <= op == NORM || op == SOFTMAX;
                    o_glen <= op == NORM ? 16'd2 * 16'(nt) + NG - 16'd1 + RD + 16'(PIPE)
                                         : 16'd3 * 16'(nt) + SG - 16'd1 + RD + 16'(PIPE);
                    o_slen <= op == LOADT ? 16'(TROWS) : count + RD - 16'd1 + 16'(PIPE);
                    o_qend <= count - 16'd1;
                    cnt   <= '0;
                    q     <= '0;
                    c     <= 16'd1;
                end else begin
                    err <= 1'b1;
                end
            end
        end
    end

    // --- where a group's rows are ------------------------------------------------
    // NORM:    pass 1 reads c in [1, nt], pass 2 reads c in [nt+56, 2nt+55]
    // SOFTMAX: pass 1 reads c in [1, nt], pass 2 [nt+2, 2nt+1], pass 3
    //          [2nt+35, 3nt+34]
    // A row's data is here (in ra_q) RD edges after it is read, and the
    // last pass writes it PIPE edges after that.
    wire is_n = on && f_nrm;
    wire is_s = on && f_sm;
    wire in1  = c >= 16'd1 && c <= nt16;
    wire n_r2 = c >= nt16 + NG && c <= 16'd2 * nt16 + NG - 16'd1;
    wire n_d  = c >= nt16 + NG + RD && c <= 16'd2 * nt16 + NG - 16'd1 + RD;
    wire s_r2 = c >= nt16 + 16'd2 && c <= 16'd2 * nt16 + 16'd1;
    wire s_r3 = c >= 16'd2 * nt16 + SG && c <= 16'd3 * nt16 + SG - 16'd1;
    wire s_d  = c >= 16'd2 * nt16 + SG + RD && c <= 16'd3 * nt16 + SG - 16'd1 + RD;
    // the tile (t) of the row being read now
    logic [15:0] t_rd;
    always_comb begin
        t_rd = c - 16'd1;
        if (is_n && n_r2) t_rd = c - nt16 - NG;
        if (is_s && s_r2) t_rd = c - nt16 - 16'd2;
        if (is_s && s_r3) t_rd = c - 16'd2 * nt16 - SG;
    end
    // A pass reads rows a + t*stride + q for t = 0, 1, ... on consecutive
    // edges, and its writes go to dst + t*stride + q the same way, so the
    // rows are kept as running pointers rather than multiplied out: the
    // first edge of a pass, and the edge its first row's data is here.
    wire r_first = c == 16'd1 || (is_n && c == nt16 + NG)
                 || (is_s && (c == nt16 + 16'd2 || c == 16'd2 * nt16 + SG));
    wire d_first = (is_n && c == nt16 + NG + RD) || (is_s && c == 16'd2 * nt16 + SG + RD);

    // The table for LUT, filled by LOADT one row an edge, straight from the
    // read port: a write into a register file is no arithmetic.
    logic [7:0] table_ [256];
    always_ff @(posedge clk)
        if (on && f_ldt && cnt >= 16'd1)
            for (int i = 0; i < N; i++) table_[8'((32'(cnt) - 32'd1) * N + i)] <= ra_data[i];

    // The rows as they arrive, registered next to the lanes that use them.
    // LUT's table entry is looked up on the way in, into a register of its
    // own, so that ra_q drives only arithmetic.
    logic [N-1:0][7:0] ra_q, rb_q, lt_q;
    always_ff @(posedge clk) begin
        ra_q <= ra_data;
        rb_q <= rb_data;
        for (int i = 0; i < N; i++) lt_q[i] <= table_[ra_data[i]];
    end

    // --- the arithmetic ----------------------------------------------------------
    // Each row's sum (or max) is registered on the edge its data is here, and
    // added to the group's on the next.
    //
    // NORM: the sums of pass 1, then d*s2 - s1^2, then isqrt, then the
    // reciprocal.
    logic signed [23:0] s1, row_s1, rs1;
    logic        [31:0] s2, row_s2, rs2;
    always_comb begin
        row_s1 = '0;
        row_s2 = '0;
        for (int i = 0; i < N; i++) begin
            row_s1 = row_s1 + 24'(signed'(ra_q[i]));
            row_s2 = row_s2 + 32'(signed'(ra_q[i]) * signed'(ra_q[i]));
        end
    end
    wire        [15:0] dn  = nt16 << LB;                         // d = nt * N
    wire signed [47:0] dv2 = 48'(dn) * 48'(s2);
    wire signed [47:0] s11 = 48'(s1) * 48'(s1);
    wire        [47:0] var_n = dv2 - s11;
    logic       [39:0] var_q;
    wire        [19:0] root;
    isqrt40 u_sqrt (.clk(clk), .start(is_n && c == nt16 + RD + 16'd3), .v(var_q), .root(root));

    // SOFTMAX: the max of pass 1, the sum of pass 2.
    logic signed [7:0]  mx, row_mx, rmx;
    logic        [31:0] sum, row_sum, rsum;
    logic        [15:0] e [N];
    // Which keys of the row whose data is here are masked: worked out from
    // its tile, which is registered on the edge the row is read, and
    // registered again, so it is here when the row is.
    logic        [15:0] t_q;
    logic               masked [N];
    always_ff @(posedge clk) begin
        t_q <= t_rd;
        for (int i = 0; i < N; i++)
            masked[i] <= 32'(t_q) * N + i > 32'(q) + 32'(o_b);
    end
    always_comb begin
        row_mx = -8'sd128;
        for (int i = 0; i < N; i++)
            if (!masked[i] && signed'(ra_q[i]) > row_mx) row_mx = signed'(ra_q[i]);
        row_sum = '0;
        for (int i = 0; i < N; i++)
            row_sum = row_sum + (masked[i] ? 32'd0 : 32'(e[i]));
    end
    genvar n;
    generate
        for (n = 0; n < N; n++) begin : g_exp
            exp_lut u_exp (.j(8'(mx - signed'(ra_q[n]))), .e(e[n]));
        end
    endgenerate

    wire [30:0] inv;
    wire        div_go = (is_n && c == nt16 + RD + 16'd24) || (is_s && c == 16'd2 * nt16 + RD + 16'd3);
    div31 u_div (.clk(clk), .start(div_go),
                 .dividend(is_n ? 31'd1 << 30 : 31'd127 << 24),
                 .divisor(is_n ? 32'(root) : sum), .q(inv));

    always_ff @(posedge clk) begin
        rs1  <= row_s1;
        rs2  <= row_s2;
        rmx  <= row_mx;
        rsum <= row_sum;
        if (is_n && c >= RD + 16'd2 && c <= nt16 + RD + 16'd1) begin
            s1 <= c == RD + 16'd2 ? rs1 : s1 + rs1;
            s2 <= c == RD + 16'd2 ? rs2 : s2 + rs2;
        end
        if (is_n && c == nt16 + RD + 16'd2)
            var_q <= var_n[39:0];
        if (is_s && c >= RD + 16'd2 && c <= nt16 + RD + 16'd1)
            mx <= c == RD + 16'd2 ? rmx : (rmx > mx ? rmx : mx);
        if (is_s && c >= nt16 + RD + 16'd3 && c <= 16'd2 * nt16 + RD + 16'd2)
            sum <= c == nt16 + RD + 16'd3 ? rsum : sum + rsum;
    end

    // --- what is written -----------------------------------------------------------
    function automatic logic [7:0] sat8(input logic signed [63:0] v);
        sat8 = v > 64'sd127 ? 8'h7F : v < -64'sd128 ? 8'h80 : v[7:0];
    endfunction

    // Every product is as wide as its operands need, no wider, and the
    // operations that never run together share their multipliers: the
    // values are the same as golden.py's 64-bit ones.
    //   pa  ADD's a*alpha, or NORM's d*x: 8 x 17 bits
    //   pb  ADD's b*beta: 8 x 17 bits
    //   pi  NORM's (d*x - s1) * inv, or SOFTMAX's e * inv: 26 x 32 bits
    // NORM's product is then shifted left by k in 64 bits, wrapping as
    // golden.py's int64 does.
    //
    // Every row is written through two pipeline registers, PIPE edges after
    // its data is here (in ra_q):
    //   stage 1 (m1)  ADD's a*alpha + b*beta, LUT's table entry, NORM's
    //                 d*x - s1 or SOFTMAX's e
    //   stage 2       ADD's and LUT's result (y2), or pi
    // and NORM's shift and rounding of pi run on the edge it is written.
    // Each lane keeps its own copy of the reciprocal, registered, so the
    // divider's result crosses the unit on an edge of its own.
    logic signed [25:0] m0 [N], m1 [N];
    logic signed [56:0] pi_q [N];
    logic        [7:0]  y1 [N], y2 [N];
    logic [N-1:0][7:0]  yw;
    logic               v1, v2;        // a row in stage 1, 2
    logic        [15:0] row1, row2;    // ... and the row it goes to
    logic        [15:0] rp;            // the next row a pass reads
    wire signed [16:0] mula = signed'(o_mula);
    wire signed [16:0] bes  = signed'({1'b0, o_be});
    logic signed [31:0] inv_l [N];
    wire signed [32:0] rnd  = o_sh == 5'd0 ? 33'sd0 : 33'sd1 <<< (o_sh - 5'd1);
    always_comb begin
        for (int i = 0; i < N; i++) begin
            logic signed [24:0] pa, pb;
            logic signed [32:0] ta;
            pa = signed'(ra_q[i]) * mula;
            pb = signed'(rb_q[i]) * bes;
            if (f_add)      m0[i] = 26'(pa) + 26'(pb);
            else if (f_lut) m0[i] = 26'(lt_q[i]);
            else if (f_nrm) m0[i] = 26'(pa) - 26'(s1);
            else            m0[i] = signed'(26'(masked[i] ? 16'd0 : e[i]));
            ta = (33'(m1[i]) + rnd) >>> o_sh;
            y1[i] = f_add ? sat8(64'(ta)) : 8'(m1[i]);
        end
    end
    always_ff @(posedge clk) begin
        for (int i = 0; i < N; i++) begin
            m1[i]   <= m0[i];
            y2[i]   <= y1[i];
            inv_l[i] <= signed'({1'b0, inv});
            pi_q[i] <= m1[i] * inv_l[i];
        end
        v1   <= (on && (f_add || f_lut) && cnt >= RD && cnt <= o_cnt + RD - 16'd1)
                || (is_n && n_d) || (is_s && s_d);
        v2   <= v1;
        row1 <= !grp ? o_dst + cnt - RD : d_first ? o_dst + q : row1 + o_st;
        rp   <= ra_row + o_st;
        row2 <= row1;
        if (rst) begin
            v1 <= 1'b0;
            v2 <= 1'b0;
        end
    end
    always_comb begin
        for (int i = 0; i < N; i++) begin
            logic signed [63:0] tn;
            tn = ((64'(pi_q[i]) <<< o_k) + (64'sd1 <<< 29)) >>> 30;
            if (f_nrm)     yw[i] = sat8(tn);
            else if (f_sm) yw[i] = 8'((pi_q[i] + 57'sd8388608) >>> 24);
            else           yw[i] = y2[i];
        end
    end

    wire str = on && (f_add || f_lut || f_ldt);
    always_comb begin
        ra_en  = (str && cnt < rlen) || ((is_n || is_s) && (in1 || (is_n && n_r2) || (is_s && (s_r2 || s_r3))));
        ra_row = str ? o_a + cnt : r_first ? o_a + q : rp;
        rb_en  = on && f_add && cnt < rlen;
        rb_row = o_b + cnt;
        w_en   = v2;
        w_row  = row2;
        w_data = yw;
    end

    assign busy = on;
endmodule

`default_nettype wire
