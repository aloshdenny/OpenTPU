// SPDX-License-Identifier: Apache-2.0
// vpu: the vector unit. It works on VMEM rows of N INT8 lanes, through two
// read ports (a, b: a read on edge e returns its row on edge e + 1) and one
// write port. tests/golden.py has the arithmetic of every operation; this
// has the same timing, for an instruction issued on edge g:
//
//   ADD, LUT   row r read on g+1+r, written on g+2+r; free on g+count+1
//   LOADT      row r read on g+1+r; free on g+256/N+1
//   NORM       for each group q < count, starting on S = g + q*L, the rows
//   SOFTMAX    a + t*stride + q, t < nt, read and written as golden.py says
//              (NORM: L = 2nt+54, SOFTMAX: L = 3nt+33); free on g+count*L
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

    // --- the instruction, held while it runs ------------------------------------
    logic        on;
    logic [3:0]  o_op;
    logic [15:0] o_dst, o_a, o_b, o_cnt, o_st;
    logic [7:0]  o_nt;
    logic [4:0]  o_k, o_sh;
    logic [15:0] o_al, o_be;
    logic [15:0] cnt;          // ADD, LUT, LOADT: the edge, 0 .. count
    logic [15:0] q, c;         // NORM, SOFTMAX: the group, and its edge 1 .. L

    wire        grp  = o_op == NORM || o_op == SOFTMAX;
    wire [15:0] nt16 = 16'(o_nt);
    wire [15:0] glen = o_op == NORM ? 16'd2 * nt16 + 16'd54 : 16'd3 * nt16 + 16'd33;
    wire [15:0] slen = o_op == LOADT ? 16'(TROWS) : o_cnt;   // streaming: rows read
    wire        last = grp ? (q == o_cnt - 16'd1 && c == glen) : cnt == slen;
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
                    o_op  <= op;
                    o_dst <= dst;
                    o_a   <= a;
                    o_b   <= b;
                    o_cnt <= count;
                    o_nt  <= nt;
                    o_st  <= stride;
                    o_k   <= k;
                    o_al  <= alpha;
                    o_be  <= beta;
                    o_sh  <= shift;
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
    // NORM:    pass 1 reads c in [1, nt], pass 2 reads c in [nt+54, 2nt+53],
    //          writes c in [nt+55, 2nt+54]
    // SOFTMAX: pass 1 reads c in [1, nt], pass 2 [nt+1, 2nt], pass 3
    //          [2nt+33, 3nt+32], writes c in [2nt+34, 3nt+33]
    wire is_n = on && o_op == NORM;
    wire is_s = on && o_op == SOFTMAX;
    wire in1  = c >= 16'd1 && c <= nt16;
    wire n_r2 = c >= nt16 + 16'd54 && c <= 16'd2 * nt16 + 16'd53;
    wire n_w  = c >= nt16 + 16'd55 && c <= 16'd2 * nt16 + 16'd54;
    wire s_r2 = c >= nt16 + 16'd1 && c <= 16'd2 * nt16;
    wire s_r3 = c >= 16'd2 * nt16 + 16'd33 && c <= 16'd3 * nt16 + 16'd32;
    wire s_w  = c >= 16'd2 * nt16 + 16'd34 && c <= 16'd3 * nt16 + 16'd33;
    // the tile (t) of the row being read now, and of the row whose data is
    // here now (read on the edge before)
    logic [15:0] t_rd, t_dat;
    always_comb begin
        t_rd = c - 16'd1;
        if (is_n && n_r2) t_rd = c - nt16 - 16'd54;
        if (is_s && s_r2) t_rd = c - nt16 - 16'd1;
        if (is_s && s_r3) t_rd = c - 16'd2 * nt16 - 16'd33;
        if (c <= nt16 + 16'd1)            t_dat = c - 16'd2;                  // pass 1
        else if (is_s && c <= 16'd2 * nt16 + 16'd1) t_dat = c - nt16 - 16'd2; // SOFTMAX pass 2
        else if (is_n)                    t_dat = c - nt16 - 16'd55;          // NORM's writes
        else                              t_dat = c - 16'd2 * nt16 - 16'd34;  // SOFTMAX's writes
    end

    // --- the arithmetic ----------------------------------------------------------
    // NORM: the sums of pass 1, then isqrt, then the reciprocal.
    logic signed [23:0] s1;
    logic        [31:0] s2;
    logic signed [23:0] row_s1;
    logic        [31:0] row_s2;
    always_comb begin
        row_s1 = '0;
        row_s2 = '0;
        for (int i = 0; i < N; i++) begin
            row_s1 = row_s1 + 24'(signed'(ra_data[i]));
            row_s2 = row_s2 + 32'(signed'(ra_data[i]) * signed'(ra_data[i]));
        end
    end
    wire        [15:0] dn  = nt16 << LB;                         // d = nt * N
    wire signed [47:0] dv2 = 48'(dn) * 48'(s2);
    wire signed [47:0] s11 = 48'(s1) * 48'(s1);
    wire        [47:0] var_n = dv2 - s11;
    wire        [19:0] root;
    isqrt40 u_sqrt (.clk(clk), .start(is_n && c == nt16 + 16'd2), .v(var_n[39:0]), .root(root));

    // SOFTMAX: the max of pass 1, the sum of pass 2.
    logic signed [7:0]  mx, row_mx;
    logic        [31:0] sum, row_sum;
    logic        [15:0] e [N];
    logic               masked [N];
    always_comb begin
        for (int i = 0; i < N; i++)
            masked[i] = 32'(t_dat) * N + i > 32'(q) + 32'(o_b);
        row_mx = -8'sd128;
        for (int i = 0; i < N; i++)
            if (!masked[i] && signed'(ra_data[i]) > row_mx) row_mx = signed'(ra_data[i]);
        row_sum = '0;
        for (int i = 0; i < N; i++)
            row_sum = row_sum + (masked[i] ? 32'd0 : 32'(e[i]));
    end
    genvar n;
    generate
        for (n = 0; n < N; n++) begin : g_exp
            exp_lut u_exp (.j(8'(mx - signed'(ra_data[n]))), .e(e[n]));
        end
    endgenerate

    wire [30:0] inv;
    wire        div_go = (is_n && c == nt16 + 16'd23) || (is_s && c == 16'd2 * nt16 + 16'd2);
    div31 u_div (.clk(clk), .start(div_go),
                 .dividend(is_n ? 31'd1 << 30 : 31'd127 << 24),
                 .divisor(is_n ? 32'(root) : sum), .q(inv));

    always_ff @(posedge clk) begin
        if (is_n && c >= 16'd2 && c <= nt16 + 16'd1) begin
            s1 <= c == 16'd2 ? row_s1 : s1 + row_s1;
            s2 <= c == 16'd2 ? row_s2 : s2 + row_s2;
        end
        if (is_s && c >= 16'd2 && c <= nt16 + 16'd1)
            mx <= c == 16'd2 ? row_mx : (row_mx > mx ? row_mx : mx);
        if (is_s && c >= nt16 + 16'd2 && c <= 16'd2 * nt16 + 16'd1)
            sum <= c == nt16 + 16'd2 ? row_sum : sum + row_sum;
    end

    // The table for LUT, filled by LOADT one row an edge.
    logic [7:0] table_ [256];
    always_ff @(posedge clk)
        if (on && o_op == LOADT && cnt >= 16'd1)
            for (int i = 0; i < N; i++) table_[8'((32'(cnt) - 32'd1) * N + i)] <= ra_data[i];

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
    logic [N-1:0][7:0] y;
    wire               nrm  = o_op == NORM;
    wire signed [16:0] mula = nrm ? signed'({1'b0, dn}) : signed'({1'b0, o_al});
    wire signed [16:0] bes  = signed'({1'b0, o_be});
    wire signed [31:0] invs = signed'({1'b0, inv});
    wire signed [32:0] rnd  = o_sh == 5'd0 ? 33'sd0 : 33'sd1 <<< (o_sh - 5'd1);
    always_comb begin
        for (int i = 0; i < N; i++) begin
            logic signed [7:0]  xa, xb;
            logic signed [24:0] pa, pb;
            logic signed [32:0] ta;
            logic signed [25:0] mi;
            logic signed [56:0] pi;
            logic signed [63:0] tn;
            xa = signed'(ra_data[i]);
            xb = signed'(rb_data[i]);
            pa = xa * mula;
            pb = xb * bes;
            ta = ((33'(pa) + 33'(pb)) + rnd) >>> o_sh;
            mi = nrm ? 26'(pa) - 26'(s1) : signed'(26'(masked[i] ? 16'd0 : e[i]));
            pi = mi * invs;
            tn = ((64'(pi) <<< o_k) + (64'sd1 <<< 29)) >>> 30;
            y[i] = '0;
            case (o_op)
                ADD:     y[i] = sat8(64'(ta));
                LUT:     y[i] = table_[ra_data[i]];
                NORM:    y[i] = sat8(tn);
                SOFTMAX: y[i] = 8'((pi + 57'sd8388608) >>> 24);
                default: ;
            endcase
        end
    end

    wire str = on && (o_op == ADD || o_op == LUT || o_op == LOADT);
    always_comb begin
        ra_en  = (str && cnt < slen) || ((is_n || is_s) && (in1 || (is_n && n_r2) || (is_s && (s_r2 || s_r3))));
        ra_row = str ? o_a + cnt : o_a + t_rd * o_st + q;
        rb_en  = on && o_op == ADD && cnt < slen;
        rb_row = o_b + cnt;
        w_en   = (on && (o_op == ADD || o_op == LUT) && cnt >= 16'd1) || (is_n && n_w) || (is_s && s_w);
        w_row  = str ? o_dst + cnt - 16'd1 : o_dst + t_dat * o_st + q;
        w_data = y;
    end

    assign busy = on;
endmodule

`default_nettype wire
