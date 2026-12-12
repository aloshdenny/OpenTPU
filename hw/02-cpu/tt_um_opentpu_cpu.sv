// SPDX-License-Identifier: Apache-2.0
// Module 02 on the Tiny Tapeout pins: the CPU with its own small memories,
// 16 words of program and 8 words of data, loaded and read through the pins.
// This file is given: you do not need to change it.
//
//   uio_in[1:0]  command, every clock:
//                  0  run: the CPU runs from pc 0 until halt
//                  1  write ui_in to the next program byte (low byte first)
//                  2  write ui_in to the next data byte (low byte first)
//                  3  set the load pointer back to 0
//                The CPU is held in reset while the command is not 0.
//   uio_in[2]    1: uo_out = {halted, 000, pc[3:0]}
//                0: uo_out = a byte of data memory: word uio_in[7:5], byte uio_in[4]
//
// The memories answer the CPU two cycles after valid (latency 2 in the
// timing contract).
`default_nettype none

module tt_um_opentpu_cpu (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire [1:0] cmd     = uio_in[1:0];
    wire       cpu_rst = !rst_n || cmd != 2'd0;

    reg [15:0] prog [0:15];
    reg [15:0] data [0:7];
    reg [4:0]  ptr;

    wire        imem_valid, dmem_valid, dmem_we, halted;
    wire [3:0]  imem_addr, pc;
    wire [15:0] dmem_addr, dmem_wdata;
    reg         imem_ready, dmem_ready;
    reg  [15:0] imem_data, dmem_rdata;

    cpu #(.PC_BITS(4)) core (
        .clk(clk), .rst(cpu_rst),
        .imem_valid(imem_valid), .imem_addr(imem_addr),
        .imem_ready(imem_ready), .imem_data(imem_data),
        .dmem_valid(dmem_valid), .dmem_we(dmem_we), .dmem_addr(dmem_addr),
        .dmem_wdata(dmem_wdata), .dmem_ready(dmem_ready), .dmem_rdata(dmem_rdata),
        .halted(halted), .pc_out(pc)
    );

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            ptr <= 5'd0;
        end else begin
            case (cmd)
                2'd1: begin
                    if (ptr[0]) prog[ptr[4:1]][15:8] <= ui_in;
                    else        prog[ptr[4:1]][7:0]  <= ui_in;
                    ptr <= ptr + 5'd1;
                end
                2'd2: begin
                    if (ptr[0]) data[ptr[3:1]][15:8] <= ui_in;
                    else        data[ptr[3:1]][7:0]  <= ui_in;
                    ptr <= ptr + 5'd1;
                end
                2'd3: ptr <= 5'd0;
                default: begin
                    if (dmem_valid && !dmem_ready && dmem_we)
                        data[dmem_addr[2:0]] <= dmem_wdata;
                end
            endcase
        end
    end

    // The memories' side of the handshake: answer one cycle after valid,
    // then drop ready for a cycle.
    always_ff @(posedge clk) begin
        if (cpu_rst) begin
            imem_ready <= 1'b0;
            dmem_ready <= 1'b0;
        end else begin
            imem_ready <= imem_valid && !imem_ready;
            dmem_ready <= dmem_valid && !dmem_ready;
        end
        imem_data  <= prog[imem_addr];
        dmem_rdata <= data[dmem_addr[2:0]];
    end

    wire [15:0] peek = data[uio_in[7:5]];
    assign uo_out  = uio_in[2] ? {halted, 3'b000, pc} : (uio_in[4] ? peek[15:8] : peek[7:0]);
    assign uio_out = 8'd0;
    assign uio_oe  = 8'd0;

    wire _unused = &{1'b0, ena, uio_in[3], dmem_addr[15:3]};
endmodule

`default_nettype wire
