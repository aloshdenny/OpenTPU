// SPDX-License-Identifier: Apache-2.0
// dma: the core's channel to main memory. It moves rows between main memory
// and the chip (VMEM, or an MXU's W or A) with fixed timing. Main memory
// answers a read exactly LAT edges after it is asked, so nothing waits.
//
// An instruction issues on edge g (start = 1 before it), with R = rows:
//   load   main row main_row + j is asked for on edge g + 1 + j and written
//          to the chip on edge g + 1 + j + LAT; free again on edge g + R
//   store  the chip row is read on edge g + 1 + j and written to main row
//          main_row + j on edge g + 2 + j; free again on edge g + R + 1
// err goes to 1, and stays there until reset, if start comes while the
// channel is not free. busy is 1 while anything is still to happen.
//
// The chip side is a request: space (0 VMEM, 1 W, 2 A), k (the MXU, 15 for
// every MXU) and row. tpu.sv routes it, and returns a read's row on the
// edge after (c_rd_data).
`default_nettype none

module dma #(
    parameter int N   = 8,
    parameter int LAT = 1,    // main memory's read latency, in edges (>= 1)
    parameter int MAB = 24    // main memory address bits
) (
    input  wire                 clk,
    input  wire                 rst,
    // the instruction
    input  wire                 start,
    input  wire                 store,
    input  wire  [3:0]          space,
    input  wire  [3:0]          k,
    input  wire  [MAB-1:0]      main_row,
    input  wire  [15:0]         row,
    input  wire  [15:0]         rows,
    output logic                busy,
    output logic                err,
    // main memory
    output logic                mem_rd,
    output logic                mem_wr,
    output logic [MAB-1:0]      mem_addr,
    output logic [N-1:0][7:0]   mem_wdata,
    input  wire  [N-1:0][7:0]   mem_rdata,
    // the chip
    output logic                c_rd,
    output logic [3:0]          c_rd_space,
    output logic [3:0]          c_rd_k,
    output logic [15:0]         c_rd_row,
    input  wire  [N-1:0][7:0]   c_rd_data,
    output logic                c_wr,
    output logic [3:0]          c_wr_space,
    output logic [3:0]          c_wr_k,
    output logic [15:0]         c_wr_row,
    output logic [N-1:0][7:0]   c_wr_data
);
    logic           on, st;
    logic [3:0]     sp, kk;
    logic [MAB-1:0] m;
    logic [15:0]    b, r, cnt;
    wire            last = cnt == r - 16'd1;
    wire            free = !on || (last && !st);

    // A load's rows on their way back from main memory: LAT stages.
    logic        d_v     [LAT];
    logic [15:0] d_row   [LAT];
    logic [3:0]  d_sp    [LAT];
    logic [3:0]  d_k     [LAT];
    // A store's write to main memory, one edge after the chip read.
    logic           s_v;
    logic [MAB-1:0] s_addr;

    always_ff @(posedge clk) begin
        if (rst) begin
            on  <= 1'b0;
            err <= 1'b0;
            s_v <= 1'b0;
            for (int i = 0; i < LAT; i++) d_v[i] <= 1'b0;
        end else begin
            if (on) begin
                cnt <= cnt + 16'd1;
                if (last) on <= 1'b0;
            end
            if (start) begin
                if (free) begin
                    on  <= rows != 16'd0;
                    st  <= store;
                    sp  <= space;
                    kk  <= k;
                    m   <= main_row;
                    b   <= row;
                    r   <= rows;
                    cnt <= '0;
                end else begin
                    err <= 1'b1;
                end
            end
            d_v[0] <= on && !st;
            s_v    <= on && st;
            for (int i = 1; i < LAT; i++) d_v[i] <= d_v[i-1];
        end
        d_row[0] <= b + cnt;
        d_sp[0]  <= sp;
        d_k[0]   <= kk;
        s_addr   <= m + MAB'(cnt);
        for (int i = 1; i < LAT; i++) begin
            d_row[i] <= d_row[i-1];
            d_sp[i]  <= d_sp[i-1];
            d_k[i]   <= d_k[i-1];
        end
    end

    assign mem_rd    = on && !st;
    assign mem_wr    = s_v;
    assign mem_addr  = s_v ? s_addr : m + MAB'(cnt);
    assign mem_wdata = c_rd_data;

    assign c_rd       = on && st;
    assign c_rd_space = sp;
    assign c_rd_k     = kk;
    assign c_rd_row   = b + cnt;

    assign c_wr       = d_v[LAT-1];
    assign c_wr_space = d_sp[LAT-1];
    assign c_wr_k     = d_k[LAT-1];
    assign c_wr_row   = d_row[LAT-1];
    assign c_wr_data  = mem_rdata;

    always_comb begin
        busy = on || s_v;
        for (int i = 0; i < LAT; i++) busy = busy || d_v[i];
    end
endmodule

`default_nettype wire
