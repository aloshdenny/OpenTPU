// SPDX-License-Identifier: Apache-2.0
// Module 06: a synchronous FIFO, first word fall-through.
//
// rdata always shows the oldest word (when not empty), so the reader can look
// before it pops. On a rising edge:
//   push   stores wdata, unless the FIFO is full (then push is ignored)
//   pop    drops the oldest word, unless the FIFO is empty (then pop is ignored)
// A push and a pop in the same cycle both happen, as far as each is allowed:
// on a full FIFO, the pop makes room but the push is still refused, because
// full was set at the start of the cycle.
`default_nettype none

module fifo #(
    parameter int WIDTH = 8,
    parameter int DEPTH = 4    // a power of two, at least 2
) (
    input  wire                         clk,
    input  wire                         rst,      // synchronous, active high
    input  wire                         push,
    input  wire [WIDTH-1:0]             wdata,
    input  wire                         pop,
    output wire [WIDTH-1:0]             rdata,
    output wire                         full,
    output wire                         empty,
    output reg  [$clog2(DEPTH):0]       count     // 0 to DEPTH needs one more bit
);
    localparam int AW = $clog2(DEPTH);
    localparam [AW:0] FULL = DEPTH[AW:0];

    reg [WIDTH-1:0] mem [0:DEPTH-1];
    reg [AW-1:0]    wptr, rptr;   // wrap around by themselves: DEPTH is a power of two

    reg do_push;
    always_comb begin
        if (push && !full) do_push = 1'b1;
    end
    wire do_pop  = pop && !empty;

    assign full  = count == FULL;
    assign empty = count == 0;
    assign rdata = mem[rptr];

    always_ff @(posedge clk) begin
        if (rst) begin
            wptr  <= '0;
            rptr  <= '0;
            count <= '0;
        end else begin
            if (do_push) begin
                mem[wptr] <= wdata;
                wptr      <= wptr + 1'b1;
            end
            if (do_pop) rptr <= rptr + 1'b1;
            if (do_push && !do_pop) count <= count + 1'b1;
            if (do_pop && !do_push) count <= count - 1'b1;
        end
    end
endmodule

`default_nettype wire
