// SPDX-License-Identifier: Apache-2.0
// Module 01 on the Tiny Tapeout pins: an 8-bit carry-lookahead adder.
//   ui_in  = a, uio_in = b (all bidirectional pins are inputs), uo_out = a + b.
// The carry out is dropped: there are only 8 output pins.
// This file is given: you do not need to change it.
`default_nettype none

module tt_um_opentpu_adder (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire unused_cout;

    cla #(.N(8)) adder (
        .a(ui_in), .b(uio_in), .cin(1'b0),
        .sum(uo_out), .cout(unused_cout)
    );

    assign uio_out = 8'd0;
    assign uio_oe  = 8'd0;

    wire _unused = &{1'b0, ena, clk, rst_n, unused_cout};
endmodule

`default_nettype wire
