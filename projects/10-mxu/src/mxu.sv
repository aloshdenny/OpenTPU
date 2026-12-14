// SPDX-License-Identifier: Apache-2.0
// mxu: the matrix unit. An N x N double-buffered systolic array (array_db),
// three buffers, two issue units and a requantisation pipeline, driven by
// four instructions with fixed, documented timing.
//
// Buffers (flip-flops here; SRAM macros in a real chip). Each row is N lanes:
//   W  WD rows of N INT8   the weights, written by the host
//   A  AD rows of N INT8   activations: written by the host and by POP
//   C  CD rows of N INT32  sums: written by MATMUL and ACC
//
// Instructions (64 bits, tests/golden.py encodes them):
//   [3:0] op  [15:8] a1  [23:16] a2  [31:24] m
//   POP only: [36:32] shift  [39:38] activation  [55:40] scale
//
//   LOAD_W a1        load W[a1 .. a1+N-1] into the shadow weights (W[a1+k]
//                    is row k of the matrix)
//   MATMUL a1 a2 m   C[a2+i] = A[a1+i] x weights, for i < m; the first row
//                    switches to the shadow weights
//   ACC    a1 a2 m   the same, but C[a2+i] += instead of =
//   POP    a1 a2 m   A[a2+j] = act(requant(C[a1+j], scale, shift)), j < m
//
// Timing, for an instruction that issues on edge p (instr_valid = 1 then):
//   LOAD_W  reads W on edges p+1 .. p+N, shifts weights in on p+2 .. p+N+1;
//           the weight unit is free again for an instruction on edge p+N
//   MATMUL  reads A[a1+i] on edge p+1+i, writes C[a2+i] on edge p+2N+1+i;
//           the stream unit is free again on edge p+m
//   ACC     also reads C[a2+i] on edge p+2N+i
//   POP     reads C[a1+j] on edge p+1+j, writes A[a2+j] on edge p+4+j;
//           the stream unit is free again on edge p+m
// LOAD_W uses the weight unit, the other three the stream unit, so a LOAD_W
// can run while a MATMUL streams. Nothing else is checked by the hardware:
// keeping a program's reads after the writes they need is the compiler's
// job (golden.schedule). err goes to 1, and stays there until reset, if an
// instruction arrives while its unit is busy, or with an unknown op.
// busy is 1 while anything at all is still to happen.
//
// The host may write W and A, and read A and C (rd_data on the next edge),
// only while busy is 0.
`default_nettype none

module mxu #(
    parameter int N  = 8,
    parameter int WD = 128,
    parameter int AD = 128,
    parameter int CD = 128
) (
    input  wire                 clk,
    input  wire                 rst,
    // the host
    input  wire                 wr_en,
    input  wire                 wr_sel,     // 0: W, 1: A
    input  wire  [7:0]          wr_addr,
    input  wire  [N-1:0][7:0]   wr_data,
    input  wire                 rd_en,
    input  wire                 rd_sel,     // 0: A (sign-extended), 1: C
    input  wire  [7:0]          rd_addr,
    output logic [N-1:0][31:0]  rd_data,
    // instructions
    input  wire                 instr_valid,
    input  wire  [63:0]         instr,
    output logic                busy,
    output logic                err
);
    localparam logic [3:0] OP_LOAD_W = 4'd1, OP_MATMUL = 4'd2, OP_ACC = 4'd3, OP_POP = 4'd4;
    localparam int WB = $clog2(WD), AB = $clog2(AD), CB = $clog2(CD);
    localparam int T = 2 * N;  // how deep the MATMUL tags go

    logic [N-1:0][7:0]  wmem [WD];
    logic [N-1:0][7:0]  amem [AD];
    logic [N-1:0][31:0] cmem [CD];

    // --- decode ---------------------------------------------------------------
    wire [3:0]  op    = instr[3:0];
    wire [7:0]  a1    = instr[15:8];
    wire [7:0]  a2    = instr[23:16];
    wire [7:0]  m     = instr[31:24];
    wire [4:0]  shift = instr[36:32];
    wire [1:0]  kind  = instr[39:38];
    wire [15:0] scale = instr[55:40];

    // TODO, in this order (each step is testable with one_tile first):
    //
    // 1. The weight unit. A LOAD_W is taken when the unit is free, or on its
    //    last edge. While busy, each edge reads one W row, last row first
    //    (W[a1+N-1-count]), into a register with a valid bit; that register
    //    drives array_db's w_load and w_row on the next edge.
    // 2. The stream unit, for MATMUL, ACC and POP, the same way: taken when
    //    free or on its last edge, busy for m edges, one row per edge.
    // 3. err: an instruction (op != 0) that neither unit takes.
    // 4. MATMUL and ACC: read A[a1+count] into a register for the array's x,
    //    with x_valid and x_swap (1 on the first row only). Send a tag (valid,
    //    accumulate, C row) down a shift register 2N deep beside the array,
    //    so it comes out with the row's y.
    // 5. ACC: read the old C row one edge before y arrives (from the tag one
    //    stage before the end), and add it.
    // 6. POP: read C[a1+count], requantise it in each lane (2 edges), apply
    //    act_lut, and write A[a2+count] 3 edges after the read. Carry the row,
    //    the activation, the scale and the shift down the pipeline with it:
    //    the next instruction may change them before this one is finished.
    // 7. The host's writes and reads, and busy.
    //
    // Check every edge against the latency table at the top of this file.
endmodule

`default_nettype wire
