// SPDX-License-Identifier: Apache-2.0
// Module 06: a UART transmitter, 8 data bits, no parity, 1 stop bit (8N1).
//
// The line idles high. A frame is a start bit (0), the 8 data bits with the
// least significant first, then a stop bit (1). Every bit lasts exactly
// CLKS_PER_BIT clock cycles, so a frame is 10 * CLKS_PER_BIT cycles.
//
// ready is high while idle. The byte on data is taken at a rising edge where
// valid and ready are both high; the start bit begins on the line right after
// that edge. ready rises again right after the stop bit's last cycle, so a
// new byte can follow with no gap.
`default_nettype none

module uart_tx #(
    parameter int CLKS_PER_BIT = 4   // the clock frequency divided by the baud rate, at least 2
) (
    input  wire       clk,
    input  wire       rst,        // synchronous, active high
    input  wire       valid,
    input  wire [7:0] data,
    output wire       ready,
    output reg        tx,
    output wire       busy
);
    localparam int CW = $clog2(CLKS_PER_BIT);

    typedef enum logic [1:0] {IDLE, START, DATA, STOP} state_t;

    state_t          state;
    reg [7:0]        shift;     // the bits still to send, next one in bit 0
    reg [2:0]        bit_idx;   // which data bit is on the line
    reg [CW-1:0]     clks;      // cycles the current bit has been on the line

    localparam int LAST_CLK = CLKS_PER_BIT - 1;
    localparam [CW-1:0] LAST = LAST_CLK[CW-1:0];
    wire last_clk = clks == LAST;

    assign ready = state == IDLE;
    assign busy  = !ready;

    always_ff @(posedge clk) begin
        if (rst) begin
            state <= IDLE;
            tx    <= 1'b1;
            clks  <= '0;
        end else begin
            case (state)
                IDLE: if (valid) begin
                    shift <= data;
                    tx    <= 1'b0;            // the start bit
                    clks  <= '0;
                    state <= START;
                end
                START: if (last_clk) begin
                    tx      <= shift[0];
                    shift   <= shift >> 1;
                    bit_idx <= 3'd0;
                    clks    <= '0;
                    state   <= DATA;
                end else clks <= clks + 1'b1;
                DATA: if (last_clk) begin
                    clks <= '0;
                    if (bit_idx == 3'd7) begin
                        tx    <= 1'b1;        // the stop bit
                        state <= STOP;
                    end else begin
                        tx      <= shift[0];
                        shift   <= shift >> 1;
                        bit_idx <= bit_idx + 1'b1;
                    end
                end else clks <= clks + 1'b1;
                STOP: if (last_clk) begin
                    clks  <= '0;
                    state <= IDLE;
                end else clks <= clks + 1'b1;
                default: state <= IDLE;
            endcase
        end
    end
endmodule

`default_nettype wire
