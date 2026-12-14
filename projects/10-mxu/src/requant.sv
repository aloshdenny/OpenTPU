// SPDX-License-Identifier: Apache-2.0
// requant: a 32-bit sum back to INT8, in two pipeline stages.
//
//   q = saturate_to_int8( round(acc * scale / 2^shift) )
//
// scale is an unsigned 16-bit multiplier and shift a right shift of 0 to 31,
// so together they make any scale factor scale / 2^shift. Rounding is half
// up: add 2^(shift-1) before an arithmetic shift right (no rounding when
// shift = 0). Saturation clamps to -128 .. 127.
//
// Edge 1 registers the 49-bit product and the shift; edge 2 registers q.
// So q is valid 2 edges after its inputs. No valid bit: it is a pipeline.
`default_nettype none

module requant (
    input  wire               clk,
    input  wire signed [31:0] acc,
    input  wire        [15:0] scale,
    input  wire        [4:0]  shift,
    output logic signed [7:0] q
);
    // TODO: edge 1: register the product acc * scale (49 bits, signed; scale
    //       is unsigned, so give it a 0 sign bit) and the shift.
    // TODO: edge 2: round half up, shift right (arithmetically), saturate to
    //       -128 .. 127, and register q. The obvious way adds 2^(shift-1) to
    //       the 49-bit product first. That works, but the wide add is slow:
    //       the chapter shows a way to round with an 8-bit +1 instead.
endmodule

`default_nettype wire
