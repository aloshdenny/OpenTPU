// SPDX-License-Identifier: Apache-2.0
// pe_db: module 09's PE with double-buffered weights.
//
// It holds two weights: the active one, which multiplies, and a shadow one,
// which loads. With w_load the shadow becomes w_in; w_out is the shadow, so
// a column of shadows is a shift register, as in module 09. Loading never
// disturbs the active weight, so the next matrix can load while the current
// one is in use.
//
// The switch travels with the data. f_in is a flag that comes with an
// activation, and moves right with it (f_out). The activation that carries
// it is the first to use the new weights: on that edge the product uses the
// shadow weight, and the active weight becomes the shadow one. Because the
// flag arrives at each PE exactly when that vector does, every vector uses
// one matrix throughout, even while the array holds vectors of two.
//
// On every rising edge:
//   if w_load:  shadow <= w_in
//   if f_in:    active <= shadow
//   a_out <= a_in, f_out <= f_in
//   p_out <= p_in + a_in * (f_in ? shadow : active)   (wrapping at 32 bits)
// No reset: all of it is data.
`default_nettype none

module pe_db (
    input  wire               clk,
    input  wire               w_load,
    input  wire signed [7:0]  w_in,
    output logic signed [7:0] w_out,
    input  wire signed [7:0]  a_in,
    input  wire               f_in,
    output logic signed [7:0] a_out,
    output logic              f_out,
    input  wire signed [31:0] p_in,
    output logic signed [31:0] p_out
);
    // TODO: the active weight register, and the weight this edge's product
    //       uses (the shadow one when f_in is 1).
    // TODO: the product, as in module 09's PE.
    // TODO: one always_ff block for the shadow (w_out), the active weight,
    //       a_out, f_out and p_out.
endmodule

`default_nettype wire
