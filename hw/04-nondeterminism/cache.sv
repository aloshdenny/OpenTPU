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
    wire             hit   = line_valid[index] && line_tag[index] == tag;

    reg              busy;   // waiting for the memory
    reg              done;   // the memory has answered: tell the CPU this cycle
    reg [15:0]       rbuf;   // the word the memory returned

    assign m_valid = busy;
    assign m_we    = c_we;
    assign m_addr  = c_addr;
    assign m_wdata = c_wdata;

    assign c_ready = done || (!busy && c_valid && !c_we && hit);
    assign c_rdata = done ? rbuf : line_data[index];

    always_ff @(posedge clk) begin
        if (rst) begin
            busy   <= 1'b0;
            done   <= 1'b0;
            hits   <= 16'd0;
            misses <= 16'd0;
            for (int i = 0; i < LINES; i++) line_valid[i] <= 1'b0;
        end else if (done) begin
            done <= 1'b0;                 // the CPU took the word at this edge
        end else if (busy) begin
            if (m_ready) begin
                busy <= 1'b0;
                done <= 1'b1;
                rbuf <= m_rdata;
                if (!c_we) begin          // a read miss fills its line
                    line_valid[index] <= 1'b1;
                    line_tag[index]   <= tag;
                    line_data[index]  <= m_rdata;
                end else if (hit) begin   // a write hit keeps the line current
                    line_data[index]  <= c_wdata;
                end
            end
        end else if (c_valid) begin
            if (!c_we && hit) begin
                hits <= hits + 16'd1;     // answered this cycle, through c_ready
            end else begin
                busy <= 1'b1;
                if (!c_we) misses <= misses + 16'd1;
            end
        end
    end
endmodule

`default_nettype wire
