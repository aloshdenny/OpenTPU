// SPDX-License-Identifier: Apache-2.0
// Module 02: the register file. 8 registers of 16 bits, two read ports that
// answer at once (combinational) and one write port that writes at the clock
// edge. Reset clears every register to 0.
`default_nettype none

module regfile (
    input  wire        clk,
    input  wire        rst,
    input  wire [2:0]  ra1,
    output wire [15:0] rd1,
    input  wire [2:0]  ra2,
    output wire [15:0] rd2,
    input  wire        we,
    input  wire [2:0]  wa,
    input  wire [15:0] wd
);
    reg [15:0] r [0:7];

    // TODO: the two read ports: rd1 shows register ra1 and rd2 shows
    // register ra2, straight away (no clock).
    assign rd1 = 16'd0;
    assign rd2 = 16'd0;

    // TODO: at each rising clock edge, clear all 8 registers if rst is high;
    // otherwise, if we is high, write wd into register wa.
    always_ff @(posedge clk) begin
    end
endmodule

`default_nettype wire
