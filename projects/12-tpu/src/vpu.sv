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
    localparam logic [15:0] RD = 16'd2;   // a row read on edge e is in your input register on e + RD
    localparam logic [15:0] NG = 16'd56;  // NORM's second pass reads from nt + NG
    localparam logic [15:0] SG = 16'd35;  // SOFTMAX's third pass reads from 2nt + SG

    // --- the instruction, held while it runs ------------------------------------
    logic        on;
    logic [3:0]  o_op;
    logic [15:0] o_dst, o_a, o_b, o_cnt, o_st;
    logic [7:0]  o_nt;
    logic [4:0]  o_k, o_sh;
    logic [15:0] o_al, o_be;
    // The lengths, worked out at issue: the op reaches every lane, so the
    // control here must not wait for it.
    logic        o_grp;
    logic [15:0] o_glen, o_slen, o_qend;
    logic [15:0] cnt;          // ADD, LUT, LOADT: the edge, 0 .. count
    logic [15:0] q, c;         // NORM, SOFTMAX: the group, and its edge 1 .. L

    wire        grp  = o_grp;
    wire [15:0] nt16 = 16'(o_nt);
    wire [15:0] glen = o_glen;
    wire [15:0] rlen = o_op == LOADT ? 16'(TROWS) : o_cnt;   // streaming: rows read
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

    // TODO, in this order (the instruction above is given):
    //
    // 1. ADD, LUT and LOADT stream: row r of a (and b) is read on edge
    //    g + 1 + r, so ra_row = a + cnt while cnt < rlen. The data is on
    //    ra_data the edge after. LOADT puts it straight into the 256-entry
    //    table. ADD and LUT register it first (ra_q, rb_q: RD edges after
    //    the read), then send it down the write pipeline, to be written on
    //    g + 5 + r. Look LUT's entry up on the way in, into a register of
    //    its own: 32 lookups on ra_q would load it down for the multipliers.
    // 2. NORM and SOFTMAX work on groups: group q's rows are a + t*stride + q
    //    for t < nt, and c counts its edges 1 .. L. Decode from c which row
    //    is read on this edge and whose data is here, following the read
    //    edges in tests/golden.py. Every pass's data goes through the same
    //    input register, so it is here RD edges after its read.
    // 3. NORM: add up s1 = sum x and s2 = sum x*x over pass 1, registering
    //    each row's sums before adding them in; register d*s2 - s1*s1 once
    //    they are complete and start isqrt40 (vpu_seq.sv) on it, then div31
    //    on 2^30 / root. Pass 2 reads each row again and sends it down the
    //    write pipeline. Give each lane its own register of the reciprocal:
    //    the divider sits far from some lanes, and NG has an edge for it.
    // 4. SOFTMAX: pass 1 finds the largest unmasked logit (key t*N + i is
    //    masked when it is greater than q + b), pass 2 adds up
    //    exp_lut(max - logit), each row registered first as in NORM, div31
    //    gives (127 << 24) / sum, and pass 3 sends each row down the write
    //    pipeline.
    // 5. The write pipeline, PIPE registers, then w_data: golden.py's
    //    vpu_add, the table, NORM's and SOFTMAX's formulas, lane by lane.
    //    Split each one so that no stage has more than one multiplier.
    //
    // Check every edge against golden.py: test_rtl's vector_unit test
    // compares them for you.
    assign busy = on;
endmodule

`default_nettype wire
