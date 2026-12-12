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

    assign rd1 = r[ra1];
    assign rd2 = r[ra2];

    integer i;
    always_ff @(posedge clk) begin
        if (rst) begin
            for (i = 0; i < 8; i = i + 1) r[i] <= 16'd0;
        end else if (we) begin
            r[wa] <= wd;
        end
    end
endmodule

`default_nettype wire
