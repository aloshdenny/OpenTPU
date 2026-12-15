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
    logic        on;
    logic [1:0]  k;
    logic [7:0]  b, r, cnt;
    logic [15:0] m;
    wire         last  = cnt == r - 8'd1;
    wire         store = k == 2'd2;
    // A store keeps the engine one edge longer: its last row is still to be
    // written to main memory.
    wire         free  = !on || (last && !store);

    // Rows on their way back from main memory: valid, buffer, row.
    logic       d_v   [LAT];
    logic       d_sel [LAT];
    logic [7:0] d_row [LAT];
    // A store's row on its way out: read from A, written next edge.
    logic        s_v;
    logic [15:0] s_addr;

    always_ff @(posedge clk) begin
        if (rst) begin
            on  <= 1'b0;
            err <= 1'b0;
            s_v <= 1'b0;
            for (int i = 0; i < LAT; i++) d_v[i] <= 1'b0;
        end else begin
            if (on) begin
                cnt <= cnt + 8'd1;
                if (last) on <= 1'b0;
            end
            if (start && free) begin
                on  <= rows != 8'd0;
                k   <= kind;
                b   <= buf_row;
                m   <= main_row;
                r   <= rows;
                cnt <= '0;
            end
            if (start && !free) err <= 1'b1;
            d_v[0] <= on && !store;
            s_v    <= on && store;
            for (int i = 1; i < LAT; i++) d_v[i] <= d_v[i-1];
        end
        d_sel[0] <= k[0];
        d_row[0] <= b + cnt;
        for (int i = 1; i < LAT; i++) begin
            d_sel[i] <= d_sel[i-1];
            d_row[i] <= d_row[i-1];
        end
        s_addr <= m + 16'(cnt);
    end

    always_comb begin
        mem_rd      = on && !store;
        mem_wr      = s_v;
        mem_addr    = s_v ? s_addr : m + 16'(cnt);
        buf_rd      = on && store;
        buf_rd_addr = b + cnt;
        buf_wr      = d_v[LAT-1];
        buf_wr_sel  = d_sel[LAT-1];
        buf_wr_addr = d_row[LAT-1];
        buf_wr_data = mem_rdata;
        busy = on || s_v;
        for (int i = 0; i < LAT; i++) busy = busy || d_v[i];
    end

    // A row of A comes out sign-extended to 32 bits a lane: keep the low byte.
    genvar n;
    generate
        for (n = 0; n < N; n++) begin : g_lane
            assign mem_wdata[n] = buf_rd_data[n][7:0];
        end
    endgenerate
endmodule

`default_nettype wire
