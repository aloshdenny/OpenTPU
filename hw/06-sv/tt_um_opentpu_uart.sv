// SPDX-License-Identifier: Apache-2.0
// Module 06 on Tiny Tapeout: bytes in through the pins, out on a serial line.
//
//   ui_in[7:0]   the byte to send
//   uio_in[0]    write strobe: each rising edge pushes ui_in into the FIFO
//   uo_out[0]    tx, the serial line (idles high)
//   uo_out[1]    the FIFO is full: further writes are dropped
//   uo_out[2]    the FIFO is empty
//   uo_out[3]    the transmitter is sending
//
// The FIFO holds 8 bytes. CLKS_PER_BIT = 87 gives 115,200 baud from a
// 10 MHz clock; the tests use a smaller value so frames are short.
`default_nettype none

module tt_um_opentpu_uart #(
    parameter int CLKS_PER_BIT = 87
) (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire rst = !rst_n;

    // Turn the strobe into one push per rising edge. The pins are not synced
    // to clk, so they pass through two flip-flops first.
    reg [2:0] strobe;
    always_ff @(posedge clk) begin
        if (rst) strobe <= 3'b000;
        else     strobe <= {strobe[1:0], uio_in[0]};
    end
    wire push = strobe[1] && !strobe[2];

    reg [7:0] byte_s1, byte_s2;   // the byte, delayed to line up with push
    always_ff @(posedge clk) begin
        byte_s1 <= ui_in;
        byte_s2 <= byte_s1;
    end

    wire [7:0] head;
    wire       full, empty, ready, tx, busy;
    wire [3:0] count;

    fifo #(.WIDTH(8), .DEPTH(8)) queue (
        .clk(clk), .rst(rst),
        .push(push), .wdata(byte_s2),
        .pop(ready && !empty), .rdata(head),
        .full(full), .empty(empty), .count(count)
    );

    uart_tx #(.CLKS_PER_BIT(CLKS_PER_BIT)) serial (
        .clk(clk), .rst(rst),
        .valid(!empty), .data(head), .ready(ready),
        .tx(tx), .busy(busy)
    );

    assign uo_out  = {4'b0000, busy, empty, full, tx};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;

    wire _unused = &{ena, uio_in[7:1], count, 1'b0};
endmodule

`default_nettype wire
