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
    // TODO, in this order:
    //
    // 1. The instruction: latch it when start comes and the mover is free,
    //    and count one edge at a time while it is on. Free means not on, or
    //    on its last counting edge: R - 1 for a move, 2N for a transpose.
    //    err: a start when it is not free. (rows = 0 moves nothing.)
    // 2. Reads: s_rd on each edge with a source row to read (R of them, or
    //    N for a transpose), s_row = srow + count. The row is on s_data on
    //    the edge after.
    // 3. A move: write each row the edge after it is read (d_wr, d_row,
    //    d_data = s_data), so register where it goes.
    // 4. A transpose: keep the N rows in an N x N buffer as they arrive.
    //    Once all are in, write row k of the result on edge g + N + 3 + k:
    //    lane i of it is lane k of source row i.
    // 5. busy: 1 while anything above is still to happen.
    //
    // Check every edge against the timing at the top of this file.
endmodule

`default_nettype wire
