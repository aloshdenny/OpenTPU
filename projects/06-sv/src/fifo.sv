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

    // TODO: do_push and do_pop: a push or pop that is allowed to happen.
    // TODO: full, empty and rdata.
    // TODO: one always_ff block: reset; on a push, write mem[wptr] and move
    // wptr on; on a pop, move rptr on; keep count right, including when a
    // push and a pop happen in the same cycle.

endmodule

`default_nettype wire
