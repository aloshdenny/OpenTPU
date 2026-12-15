// SPDX-License-Identifier: Apache-2.0
// tpu: module 12's TPU core. No CPU: a sequencer reads 128-bit timed
// instructions and issues each on the edge its wait field names, to M MXUs
// (module 10's, unchanged), a DMA channel to main memory, an on-chip mover
// and a vector unit, which all run at once. tests/golden.py has the
// instruction word, the timing of every unit and the rules a program must
// keep, and is the cycle-accurate model this must match.
//
// Memories, every row N lanes of INT8:
//   VMEM        VD rows, shared. Four read ports (DMA, mover, VPU a and b)
//               and three write ports (DMA, mover, VPU). A read on edge e
//               returns its row on edge e + 1.
//   W[k], A[k]  MXU k's buffers, reached through its host port: one write
//               and one read an edge, shared by the DMA and the mover.
//
// The sequencer: instruction i issues on edge E(i) = E(i-1) + max(wait, 1),
// with E(-1) the edge reset is released after. END stops it; halted is 1
// once it has stopped and every unit is idle. err is 1 once any unit has
// been given an instruction while busy (it drops it).
`default_nettype none

module tpu #(
    parameter int N   = 8,
    parameter int M   = 4,
    parameter int WD  = 32,
    parameter int AD  = 256,
    parameter int CD  = 256,
    parameter int VD  = 65536,
    parameter int LAT = 1,
    parameter int PB  = 20,   // program address bits
    parameter int MAB = 24    // main memory address bits
) (
    input  wire                 clk,
    input  wire                 rst,
    // program memory: answers on the same cycle
    output wire  [PB-1:0]       imem_addr,
    input  wire  [127:0]        imem_data,
    // main memory: answers a read asked for on edge e on edge e + LAT
    output wire                 mem_rd,
    output wire                 mem_wr,
    output wire  [MAB-1:0]      mem_addr,
    output wire  [N-1:0][7:0]   mem_wdata,
    input  wire  [N-1:0][7:0]   mem_rdata,
    // status
    output wire                 halted,
    output wire                 err
);
    localparam logic [3:0] U_END = 4'd0, U_MXU = 4'd1, U_DMA = 4'd2, U_MOVE = 4'd3, U_VPU = 4'd4;
    localparam logic [3:0] S_VMEM = 4'd0, S_W = 4'd1, S_A = 4'd2, ALL = 4'd15;
    localparam int VB = $clog2(VD);

    // --- the sequencer --------------------------------------------------------
    logic [PB-1:0] pc;
    logic [15:0]   wcnt;
    logic          done;
    wire  [127:0]  w    = imem_data;
    wire  [3:0]    unit = w[19:16];
    wire  [15:0]   wt   = w[15:0] == 16'd0 ? 16'd1 : w[15:0];
    wire           fire = !done && wcnt + 16'd1 >= wt;
    assign imem_addr = pc;

    always_ff @(posedge clk) begin
        if (rst) begin
            pc   <= '0;
            wcnt <= '0;
            done <= 1'b0;
        end else if (fire) begin
            pc   <= pc + 1'b1;
            wcnt <= '0;
            if (unit == U_END) done <= 1'b1;
        end else if (!done) begin
            wcnt <= wcnt + 16'd1;
        end
    end

    // --- the DMA channel ----------------------------------------------------------
    wire              dma_busy, dma_err, dma_crd, dma_cwr;
    wire [3:0]        dma_rsp, dma_rk, dma_wsp, dma_wk;
    wire [15:0]       dma_rrow, dma_wrow;
    wire [N-1:0][7:0] dma_rdata, dma_wdata;
    dma #(.N(N), .LAT(LAT), .MAB(MAB)) u_dma (
        .clk(clk), .rst(rst),
        .start(fire && unit == U_DMA), .store(w[28]), .space(w[27:24]), .k(w[23:20]),
        .main_row(w[MAB+31:32]), .row(w[79:64]), .rows(w[95:80]),
        .busy(dma_busy), .err(dma_err),
        .mem_rd(mem_rd), .mem_wr(mem_wr), .mem_addr(mem_addr), .mem_wdata(mem_wdata),
        .mem_rdata(mem_rdata),
        .c_rd(dma_crd), .c_rd_space(dma_rsp), .c_rd_k(dma_rk), .c_rd_row(dma_rrow), .c_rd_data(dma_rdata),
        .c_wr(dma_cwr), .c_wr_space(dma_wsp), .c_wr_k(dma_wk), .c_wr_row(dma_wrow), .c_wr_data(dma_wdata)
    );

    // --- the mover ----------------------------------------------------------------
    wire              mov_busy, mov_err, mov_rd, mov_wr;
    wire [3:0]        mov_rsp, mov_rk, mov_wsp, mov_wk;
    wire [15:0]       mov_rrow, mov_wrow;
    wire [N-1:0][7:0] mov_rdata, mov_wdata;
    mover #(.N(N)) u_mov (
        .clk(clk), .rst(rst),
        .start(fire && unit == U_MOVE), .tr(w[36]), .src(w[27:24]), .sk(w[23:20]),
        .dst(w[31:28]), .dk(w[35:32]), .srow(w[63:48]), .drow(w[79:64]), .rows(w[95:80]),
        .busy(mov_busy), .err(mov_err),
        .s_rd(mov_rd), .s_space(mov_rsp), .s_k(mov_rk), .s_row(mov_rrow), .s_data(mov_rdata),
        .d_wr(mov_wr), .d_space(mov_wsp), .d_k(mov_wk), .d_row(mov_wrow), .d_data(mov_wdata)
    );

    // --- the vector unit -------------------------------------------------------------
    wire              vpu_busy, vpu_err, va_en, vb_en, vw_en;
    wire [15:0]       va_row, vb_row, vw_row;
    wire [N-1:0][7:0] vw_data;
    logic [N-1:0][7:0] va_q, vb_q;
    vpu #(.N(N)) u_vpu (
        .clk(clk), .rst(rst),
        .start(fire && unit == U_VPU), .op(w[23:20]), .dst(w[39:24]), .a(w[55:40]), .b(w[71:56]),
        .count(w[87:72]), .nt(w[95:88]), .stride(w[111:96]), .k(w[116:112]),
        .alpha(w[103:88]), .beta(w[119:104]), .shift(w[124:120]),
        .busy(vpu_busy), .err(vpu_err),
        .ra_en(va_en), .ra_row(va_row), .ra_data(va_q),
        .rb_en(vb_en), .rb_row(vb_row), .rb_data(vb_q),
        .w_en(vw_en), .w_row(vw_row), .w_data(vw_data)
    );

    // --- VMEM -------------------------------------------------------------------------
    logic [N-1:0][7:0] vmem [VD];
    logic [N-1:0][7:0] vdma_q, vmov_q;
    always_ff @(posedge clk) begin
        if (dma_crd && dma_rsp == S_VMEM) vdma_q <= vmem[VB'(dma_rrow)];
        if (mov_rd && mov_rsp == S_VMEM)  vmov_q <= vmem[VB'(mov_rrow)];
        if (va_en) va_q <= vmem[VB'(va_row)];
        if (vb_en) vb_q <= vmem[VB'(vb_row)];
        if (dma_cwr && dma_wsp == S_VMEM) vmem[VB'(dma_wrow)] <= dma_wdata;
        if (mov_wr && mov_wsp == S_VMEM)  vmem[VB'(mov_wrow)] <= mov_wdata;
        if (vw_en) vmem[VB'(vw_row)] <= vw_data;
    end

    // --- the MXUs ------------------------------------------------------------------------
    wire [N-1:0][31:0] mrd [M];
    wire [M-1:0]       mbusy, merr;
    genvar k;
    generate
        for (k = 0; k < M; k++) begin : g_mxu
            wire dma_w = dma_cwr && dma_wsp != S_VMEM && (dma_wk == ALL || dma_wk == 4'(k));
            wire mov_w = mov_wr && mov_wsp != S_VMEM && (mov_wk == ALL || mov_wk == 4'(k));
            wire dma_r = dma_crd && dma_rsp == S_A && dma_rk == 4'(k);
            wire mov_r = mov_rd && mov_rsp == S_A && mov_rk == 4'(k);
            mxu #(.N(N), .WD(WD), .AD(AD), .CD(CD)) u_mxu (
                .clk(clk), .rst(rst),
                .wr_en(dma_w || mov_w),
                .wr_sel(dma_w ? dma_wsp == S_A : mov_wsp == S_A),
                .wr_addr(dma_w ? dma_wrow[7:0] : mov_wrow[7:0]),
                .wr_data(dma_w ? dma_wdata : mov_wdata),
                .rd_en(dma_r || mov_r), .rd_sel(1'b0),
                .rd_addr(dma_r ? dma_rrow[7:0] : mov_rrow[7:0]),
                .rd_data(mrd[k]),
                .instr_valid(fire && unit == U_MXU && w[23:20] == 4'(k)), .instr(w[127:64]),
                .busy(mbusy[k]), .err(merr[k])
            );
        end
    endgenerate

    // A read's row comes back on the next edge, from where it was read.
    logic       dma_from_v, mov_from_v;
    logic [3:0] dma_from_k, mov_from_k;
    always_ff @(posedge clk) begin
        if (dma_crd) begin
            dma_from_v <= dma_rsp == S_VMEM;
            dma_from_k <= dma_rk;
        end
        if (mov_rd) begin
            mov_from_v <= mov_rsp == S_VMEM;
            mov_from_k <= mov_rk;
        end
    end
    // An A row read through the host port comes back sign-extended to 32
    // bits a lane: keep the low byte.
    wire [N-1:0][7:0] mlow [M];
    genvar n;
    generate
        for (k = 0; k < M; k++) begin : g_low
            for (n = 0; n < N; n++) begin : g_lane
                assign mlow[k][n] = mrd[k][n][7:0];
            end
        end
    endgenerate
    localparam int MB = M > 1 ? $clog2(M) : 1;
    assign dma_rdata = dma_from_v ? vdma_q : mlow[MB'(dma_from_k)];
    assign mov_rdata = mov_from_v ? vmov_q : mlow[MB'(mov_from_k)];

    assign halted = done && !dma_busy && !mov_busy && !vpu_busy && !(|mbusy);
    assign err    = dma_err || mov_err || vpu_err || (|merr);
endmodule

`default_nettype wire
