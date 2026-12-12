// SPDX-License-Identifier: Apache-2.0
// Module 00: an 8-bit counter on the Tiny Tapeout pins.
// Fill in the TODO. The tests in ../tests describe exactly what it must do.
`default_nettype none

module tt_um_opentpu_bench (
    input  wire [7:0] ui_in,    // ui_in[0]: count enable, ui_in[1]: count down
    output wire [7:0] uo_out,   // the count
    input  wire [7:0] uio_in,   // unused
    output wire [7:0] uio_out,  // unused
    output wire [7:0] uio_oe,   // 0 = all bidirectional pins are inputs
    input  wire       ena,      // high when this design is selected
    input  wire       clk,
    input  wire       rst_n     // active-low reset
);
    logic [7:0] count;

    always_ff @(posedge clk) begin
        // TODO: on every rising clock edge,
        //   - if rst_n is low, set count to 0
        //   - else if ui_in[0] is high, add 1 to count (or subtract 1 when ui_in[1] is high)
        //   - otherwise keep count as it is
        // 8-bit arithmetic wraps by itself: 255 + 1 = 0.
    end

    assign uo_out  = count;
    assign uio_out = 8'd0;
    assign uio_oe  = 8'd0;

    // Unused inputs, listed so lint does not complain.
    wire _unused = &{1'b0, ena, uio_in, ui_in[7:2]};
endmodule

`default_nettype wire
