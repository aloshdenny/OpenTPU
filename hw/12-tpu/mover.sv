// SPDX-License-Identifier: Apache-2.0
// mover: moves rows inside the chip, from VMEM or an MXU's A buffer to VMEM
// or an MXU's W or A buffer, or to every MXU at once (k = 15). It can also
// transpose one N x N block on the way: the block's row k is then lane k of
// each source row, which is how K becomes the weights of Q K^T.
//
// An instruction issues on edge g (start = 1 before it), with R = rows:
//   move       source row srow + j is read on edge g + 1 + j and written to
//              drow + j on edge g + 2 + j; free again on edge g + R
//   transpose  source rows srow + j (j < N) are read on edge g + 1 + j, and
//              row drow + k of the result written on edge g + N + 3 + k;
//              free again on edge g + 2N + 1
// err goes to 1, and stays there until reset, if start comes while the
// mover is not free. busy is 1 while anything is still to happen.
//
// A source read returns its row on the edge after (s_data); tpu.sv routes
// both sides.
`default_nettype none

module mover #(
    parameter int N = 8
) (
    input  wire                 clk,
    input  wire                 rst,
    // the instruction
    input  wire                 start,
    input  wire                 tr,
    input  wire  [3:0]          src,
    input  wire  [3:0]          sk,
    input  wire  [3:0]          dst,
    input  wire  [3:0]          dk,
    input  wire  [15:0]         srow,
    input  wire  [15:0]         drow,
    input  wire  [15:0]         rows,
    output logic                busy,
    output logic                err,
    // the source
    output logic                s_rd,
    output logic [3:0]          s_space,
    output logic [3:0]          s_k,
    output logic [15:0]         s_row,
    input  wire  [N-1:0][7:0]   s_data,
    // the destination
    output logic                d_wr,
    output logic [3:0]          d_space,
    output logic [3:0]          d_k,
    output logic [15:0]         d_row,
    output logic [N-1:0][7:0]   d_data
);
    localparam logic [15:0] TLAST = 16'(2 * N);

    logic        on, t;
    logic [3:0]  sp, skk, dp, dkk;
    logic [15:0] sb, db, r, cnt;
    wire         last = t ? cnt == TLAST : cnt == r - 16'd1;
    wire         free = !on || last;

    // the transpose buffer, and the row being captured into it
    logic [N-1:0][7:0] tb [N];
    logic              cap_v;
    logic [15:0]       cap_i;
    // the write stage: what is written on the next edge
    logic              w_v, w_tr;
    logic [3:0]        w_sp, w_k;
    logic [15:0]       w_row;
    logic [N-1:0][7:0] w_col;

    wire [15:0] col = cnt - 16'(N + 1);   // the column a transpose writes next

    always_ff @(posedge clk) begin
        if (rst) begin
            on    <= 1'b0;
            err   <= 1'b0;
            cap_v <= 1'b0;
            w_v   <= 1'b0;
        end else begin
            if (on) begin
                cnt <= cnt + 16'd1;
                if (last) on <= 1'b0;
            end
            if (start) begin
                if (free) begin
                    on  <= tr || rows != 16'd0;
                    t   <= tr;
                    sp  <= src;
                    skk <= sk;
                    dp  <= dst;
                    dkk <= dk;
                    sb  <= srow;
                    db  <= drow;
                    r   <= rows;
                    cnt <= '0;
                end else begin
                    err <= 1'b1;
                end
            end
            cap_v <= on && t && cnt < 16'(N);
            w_v   <= on && (t ? (cnt > 16'(N) && cnt <= TLAST) : 1'b1);
        end
        cap_i <= cnt;
        if (cap_v) tb[cap_i[$clog2(N)-1:0]] <= s_data;
        w_tr  <= t;
        w_sp  <= dp;
        w_k   <= dkk;
        w_row <= db + (t ? col : cnt);
        for (int i = 0; i < N; i++) w_col[i] <= tb[i][col[$clog2(N)-1:0]];
    end

    assign s_rd    = on && (!t || cnt < 16'(N));
    assign s_space = sp;
    assign s_k     = skk;
    assign s_row   = sb + cnt;

    assign d_wr    = w_v;
    assign d_space = w_sp;
    assign d_k     = w_k;
    assign d_row   = w_row;
    assign d_data  = w_tr ? w_col : s_data;

    assign busy = on || w_v;
endmodule

`default_nettype wire
