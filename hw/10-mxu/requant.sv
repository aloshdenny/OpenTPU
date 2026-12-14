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
    logic signed [48:0] prod;
    logic        [4:0]  sh;
    always_ff @(posedge clk) begin
        prod <= acc * $signed({1'b0, scale});
        sh   <= shift;
    end

    // Round half up without a wide add. Shifting right by sh and then adding
    // the last bit shifted out, prod[sh-1], gives the same answer as adding
    // 2^(sh-1) first: floor((x + 2^(sh-1)) / 2^sh) = floor(x / 2^sh) + x[sh-1].
    // So the only wide logic is the shifter; the +1 happens after
    // saturation, on 8 bits.
    wire signed [48:0] shifted = prod >>> sh;
    wire               rbit    = (sh == 0) ? 1'b0 : prod[{1'b0, sh} - 6'd1];
    // shifted + rbit lies in shifted .. shifted+1, so:
    //   shifted >= 127  ->  127
    //   shifted <= -129 -> -128
    //   otherwise shifted + rbit fits in 8 bits.
    wire signed [7:0]  sat = (shifted > 49'sd126)  ?  8'sd127 :
                             (shifted < -49'sd128) ? -8'sd128 : shifted[7:0] + {7'd0, rbit};
    always_ff @(posedge clk) q <= sat;
endmodule

`default_nettype wire
