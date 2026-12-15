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

    // TODO, in this order (the instruction above is given):
    //
    // 1. ADD, LUT and LOADT stream: row r of a (and b) is read on edge
    //    g + 1 + r, so ra_row = a + cnt while cnt < count (256/N rows for
    //    LOADT). The data is on ra_data the edge after: write row r on edge
    //    g + 2 + r (ADD, LUT), or into the 256-entry table (LOADT).
    // 2. NORM and SOFTMAX work on groups: group q's rows are a + t*stride + q
    //    for t < nt, and c counts its edges 1 .. L. Decode from c which row
    //    is read on this edge, whose data is here, and which row is written,
    //    following the read and write edges in tests/golden.py.
    // 3. NORM: add up s1 = sum x and s2 = sum x*x over pass 1; start isqrt40
    //    (vpu_seq.sv) on d*s2 - s1*s1 once they are complete, then div31 on
    //    2^30 / root. Pass 2 reads each row again and writes y.
    // 4. SOFTMAX: pass 1 finds the largest unmasked logit (key t*N + i is
    //    masked when it is greater than q + b), pass 2 adds up
    //    exp_lut(max - logit), div31 gives (127 << 24) / sum, and pass 3
    //    writes each probability.
    // 5. w_data for every operation: golden.py's vpu_add, the table, NORM's
    //    and SOFTMAX's formulas, lane by lane.
    //
    // Check every edge against golden.py: test_rtl's vector_unit test
    // compares them for you.
    assign busy = on;
endmodule

`default_nettype wire
