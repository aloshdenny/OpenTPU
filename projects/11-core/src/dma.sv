// SPDX-License-Identifier: Apache-2.0
// dma: moves rows between main memory and the MXU's buffers, with fixed
// timing. It never waits for anything: main memory answers a read exactly
// LAT edges after it is asked, so the engine knows when each row arrives.
//
// An instruction issues on edge g (start = 1 before it), with R = rows:
//   kind 0, 1  main row main_row + j is asked for on edge g + 1 + j and
//              written to W (kind 0) or A (kind 1) row buf_row + j on edge
//              g + 1 + j + LAT; the engine is free again on edge g + R
//   kind 2     A row buf_row + j is read on edge g + 1 + j and written to
//              main row main_row + j on edge g + 2 + j; free again on edge
//              g + R + 1
// err goes to 1, and stays there until reset, if start comes while the
// engine is not free. busy is 1 while anything is still to happen.
`default_nettype none

module dma #(
    parameter int N   = 8,
    parameter int LAT = 1     // main memory's read latency, in edges (>= 1)
) (
    input  wire                 clk,
    input  wire                 rst,
    // the instruction
    input  wire                 start,
    input  wire  [1:0]          kind,       // 0: main -> W, 1: main -> A, 2: A -> main
    input  wire  [7:0]          buf_row,
    input  wire  [15:0]         main_row,
    input  wire  [7:0]          rows,
    output logic                busy,
    output logic                err,
    // main memory
    output logic                mem_rd,
    output logic                mem_wr,
    output logic [15:0]         mem_addr,
    output logic [N-1:0][7:0]   mem_wdata,
    input  wire  [N-1:0][7:0]   mem_rdata,
    // the MXU's host ports
    output logic                buf_wr,
    output logic                buf_wr_sel, // 0: W, 1: A
    output logic [7:0]          buf_wr_addr,
    output logic [N-1:0][7:0]   buf_wr_data,
    output logic                buf_rd,
    output logic [7:0]          buf_rd_addr,
    input  wire  [N-1:0][31:0]  buf_rd_data
);
    // TODO, in this order:
    //
    // 1. The instruction: latch kind, buf_row, main_row and rows when start
    //    comes and the engine is free, and count one row per edge while it
    //    is on. Free means not on, or on the last row of a load (a store
    //    keeps it one edge longer). err: a start when it is not free.
    // 2. Loads: ask main memory for row main_row + count on each edge
    //    (mem_rd, mem_addr). The row comes back on mem_rdata LAT edges
    //    later, so send the buffer (W or A) and the row down a shift
    //    register LAT deep, and write the buffer from its last stage
    //    (buf_wr*, with buf_wr_data = mem_rdata).
    // 3. Stores: read A row buf_row + count on each edge (buf_rd*). The row
    //    is on buf_rd_data after that edge: write it to main memory on the
    //    next one (mem_wr, mem_addr, mem_wdata = the low byte of each lane).
    // 4. busy: 1 while anything above is still to happen.
    //
    // Check every edge against the timing at the top of this file.
endmodule

`default_nettype wire
