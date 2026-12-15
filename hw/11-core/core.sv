// SPDX-License-Identifier: Apache-2.0
// core: module 11's deterministic core. The module 02 CPU, unchanged, with
// three things on its data bus: a scratchpad, the module 10 MXU and a DMA
// engine. tests/golden.py has the memory map and the timing, and is the
// cycle-accurate model this must match.
//
//   0x0000 .. SPAD-1   the scratchpad
//   0xFFC0 .. 0xFFFF   control registers (as negative offsets from 0):
//     -1 MX_LOAD_W  -2 MX_MATMUL  -3 MX_ACC  -4 MX_POP      issue the MXU
//     -5 DMA_TO_W   -6 DMA_TO_A   -7 DMA_FROM_A             issue the DMA
//     -8 MX_DST  -9 MX_ROWS  -10 MX_SCALE  -11 MX_SHIFT  -12 MX_ACT
//     -13 DMA_MAIN  -14 DMA_ROWS                             settings
//
// The bus answers every access on the cycle it is asked for, so every
// instruction takes Li + 5 cycles. A store to an issue register starts the
// instruction on that store's edge, with the stored value as its first
// operand and the settings for the rest.
`default_nettype none

module core #(
    parameter int N       = 8,
    parameter int WD      = 32,
    parameter int AD      = 256,
    parameter int CD      = 128,
    parameter int SPAD    = 256,
    parameter int PC_BITS = 8,
    parameter int LAT     = 1
) (
    input  wire                 clk,
    input  wire                 rst,
    // program memory
    output wire                 imem_valid,
    output wire  [PC_BITS-1:0]  imem_addr,
    input  wire                 imem_ready,
    input  wire  [15:0]         imem_data,
    // main memory
    output wire                 mem_rd,
    output wire                 mem_wr,
    output wire  [15:0]         mem_addr,
    output wire  [N-1:0][7:0]   mem_wdata,
    input  wire  [N-1:0][7:0]   mem_rdata,
    // status
    output wire                 halted,
    output wire                 err
);
    // --- the CPU ----------------------------------------------------------------
    wire        d_valid, d_we, cpu_halted;
    wire [15:0] d_addr, d_wdata;
    logic [15:0] d_rdata;
    cpu #(.PC_BITS(PC_BITS)) u_cpu (
        .clk(clk), .rst(rst),
        .imem_valid(imem_valid), .imem_addr(imem_addr),
        .imem_ready(imem_ready), .imem_data(imem_data),
        .dmem_valid(d_valid), .dmem_we(d_we), .dmem_addr(d_addr),
        .dmem_wdata(d_wdata), .dmem_ready(d_valid), .dmem_rdata(d_rdata),
        .halted(cpu_halted), .pc_out()
    );

    // --- the scratchpad -----------------------------------------------------------
    localparam int SB = $clog2(SPAD);
    logic [15:0] spad [SPAD];
    wire in_spad = d_addr < 16'(SPAD);
    always_ff @(posedge clk)
        if (d_valid && d_we && in_spad) spad[SB'(d_addr)] <= d_wdata;
    assign d_rdata = in_spad ? spad[SB'(d_addr)] : 16'd0;

    // --- the control registers ------------------------------------------------------
    wire       ctl = d_valid && d_we && d_addr[15:6] == 10'h3FF;
    wire [5:0] reg_n = ~d_addr[5:0];   // 0 for -1 (0xFFFF), 1 for -2, ...

    logic [7:0]  dst, mrows, dma_rows;
    logic [15:0] scale, dma_main;
    logic [4:0]  shift;
    logic [1:0]  act;
    always_ff @(posedge clk) begin
        if (rst) begin
            dst <= '0; mrows <= '0; scale <= '0; shift <= '0; act <= '0;
            dma_main <= '0; dma_rows <= '0;
        end else if (ctl) begin
            case (reg_n)
                6'd7:  dst      <= d_wdata[7:0];
                6'd8:  mrows    <= d_wdata[7:0];
                6'd9:  scale    <= d_wdata;
                6'd10: shift    <= d_wdata[4:0];
                6'd11: act      <= d_wdata[1:0];
                6'd12: dma_main <= d_wdata;
                6'd13: dma_rows <= d_wdata[7:0];
                default: ;
            endcase
        end
    end

    // -1 .. -4 issue LOAD_W, MATMUL, ACC, POP: MXU ops 1 .. 4.
    wire        mx_issue = ctl && reg_n < 6'd4;
    wire [3:0]  mx_op    = 4'(reg_n) + 4'd1;
    wire [63:0] instr    = {8'd0, scale, act, 1'b0, shift, mrows, dst, d_wdata[7:0], 4'd0, mx_op};
    // -5 .. -7 issue the DMA: kinds 0 .. 2.
    wire        dma_issue = ctl && reg_n >= 6'd4 && reg_n < 6'd7;
    wire [1:0]  dma_kind  = 2'(reg_n - 6'd4);

    // --- the DMA and the MXU --------------------------------------------------------
    wire                b_wr, b_wr_sel, b_rd;
    wire [7:0]          b_wr_addr, b_rd_addr;
    wire [N-1:0][7:0]   b_wr_data;
    wire [N-1:0][31:0]  b_rd_data;
    wire                dma_busy, dma_err, mxu_busy, mxu_err;

    dma #(.N(N), .LAT(LAT)) u_dma (
        .clk(clk), .rst(rst),
        .start(dma_issue), .kind(dma_kind), .buf_row(d_wdata[7:0]),
        .main_row(dma_main), .rows(dma_rows), .busy(dma_busy), .err(dma_err),
        .mem_rd(mem_rd), .mem_wr(mem_wr), .mem_addr(mem_addr),
        .mem_wdata(mem_wdata), .mem_rdata(mem_rdata),
        .buf_wr(b_wr), .buf_wr_sel(b_wr_sel), .buf_wr_addr(b_wr_addr), .buf_wr_data(b_wr_data),
        .buf_rd(b_rd), .buf_rd_addr(b_rd_addr), .buf_rd_data(b_rd_data)
    );

    mxu #(.N(N), .WD(WD), .AD(AD), .CD(CD)) u_mxu (
        .clk(clk), .rst(rst),
        .wr_en(b_wr), .wr_sel(b_wr_sel), .wr_addr(b_wr_addr), .wr_data(b_wr_data),
        .rd_en(b_rd), .rd_sel(1'b0), .rd_addr(b_rd_addr), .rd_data(b_rd_data),
        .instr_valid(mx_issue), .instr(instr), .busy(mxu_busy), .err(mxu_err)
    );

    assign halted = cpu_halted && !dma_busy && !mxu_busy;
    assign err    = dma_err || mxu_err;
endmodule

`default_nettype wire
