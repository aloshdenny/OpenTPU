// SPDX-License-Identifier: Apache-2.0
// Module 04: a direct-mapped data cache, one 16-bit word per line.
//
// It sits between the CPU's data port (c_*) and a slower memory (m_*). Both
// sides use module 02's valid/ready handshake.
//
//   read hit    answered from the cache in the same cycle: the CPU waits 1 cycle
//   read miss   one cycle to look up, then the memory's latency L; the word is
//               stored in its line and the CPU gets it a cycle later: 2 + L
//   write       write-through: always goes to memory (2 + L). A write that hits
//               also updates the line. A write that misses does not allocate.
//
// Address bits [IB-1:0] pick the line (IB = log2 LINES); the rest are the tag.
// hits and misses count reads only.
`default_nettype none

module cache #(
    parameter int LINES = 8   // a power of two, at least 2
) (
    input  wire        clk,
    input  wire        rst,       // synchronous: empties every line, clears the counts
    // from the CPU
    input  wire        c_valid,
    input  wire        c_we,
    input  wire [15:0] c_addr,
    input  wire [15:0] c_wdata,
    output wire        c_ready,
    output wire [15:0] c_rdata,
    // to the memory
    output wire        m_valid,
    output wire        m_we,
    output wire [15:0] m_addr,
    output wire [15:0] m_wdata,
    input  wire        m_ready,
    input  wire [15:0] m_rdata,
    // statistics
    output reg  [15:0] hits,
    output reg  [15:0] misses
);
    localparam int IB = $clog2(LINES);

    reg              line_valid [LINES];
    reg [15-IB:0]    line_tag   [LINES];
    reg [15:0]       line_data  [LINES];

    wire [IB-1:0]    index = c_addr[IB-1:0];
    wire [15-IB:0]   tag   = c_addr[15:IB];
    // TODO: hit is 1 when the line at index holds this address.
    wire             hit   = 1'b0;

    reg              busy;   // waiting for the memory
    reg              done;   // the memory has answered: tell the CPU this cycle
    reg [15:0]       rbuf;   // the word the memory returned

    // TODO: drive the memory side. The CPU holds its address, write enable
    // and data steady until it gets c_ready, so they can pass straight through.
    // TODO: c_ready is 1 when the memory has answered (done), or at once for
    // a read hit while the cache is not busy. c_rdata comes from rbuf or the line.

    always_ff @(posedge clk) begin
        if (rst) begin
            // TODO: empty every line, clear busy, done and the counts.
        end else begin
            // TODO: the cache's whole behaviour, in this order:
            //   done:     clear it (the CPU took the word at this edge)
            //   busy:     when m_ready, finish: done, rbuf, fill the line on a
            //             read, update it on a write hit
            //   c_valid:  a read hit counts a hit and needs nothing else;
            //             anything else starts a memory access (and a read
            //             counts a miss)
        end
    end
endmodule

`default_nettype wire
