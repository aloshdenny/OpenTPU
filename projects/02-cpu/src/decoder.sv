// SPDX-License-Identifier: Apache-2.0
// Module 02: the decoder. Turns one instruction word into the control signals
// that steer the datapath. It is pure combinational logic.
//
//   op  mnemonic          encoding
//   0   add rd, rs, rt    000 rd[12:10] rs[9:7] rt[6:4] 0000
//   1   sub rd, rs, rt    001 rd        rs      rt      0000
//   2   mul rd, rs, rt    010 rd        rs      rt      0000
//   3   ldi rd, imm       011 rd        imm[9:0]
//   4   ld  rd, off(rs)   100 rd        rs      off[6:0]
//   5   st  rt, off(rs)   101 rt        rs      off[6:0]
//   6   bnz rs, off       110 rs        off[9:0]
//   7   halt              111 0...
`default_nettype none

module decoder (
    input  wire [15:0] instr,
    output wire [2:0]  rd,         // register to write
    output reg  [2:0]  ra1,        // first register to read
    output reg  [2:0]  ra2,        // second register to read
    output reg  [15:0] imm,        // immediate or offset, sign-extended to 16 bits
    output reg  [1:0]  alu_op,     // 0 add, 1 sub, 2 mul
    output reg  [1:0]  wb_sel,     // what to write back: 0 the ALU, 1 imm, 2 memory
    output reg         reg_write,
    output reg         mem_read,
    output reg         mem_write,
    output reg         branch,
    output reg         halt
);
    wire [2:0] op = instr[15:13];
    assign rd = instr[12:10];

    always_comb begin
        ra1       = instr[9:7];
        ra2       = instr[6:4];
        imm       = 16'd0;
        alu_op    = 2'd0;
        wb_sel    = 2'd0;
        reg_write = 1'b0;
        mem_read  = 1'b0;
        mem_write = 1'b0;
        branch    = 1'b0;
        halt      = 1'b0;
        case (op)
            3'd0, 3'd1, 3'd2: begin
                alu_op    = op[1:0];
                reg_write = 1'b1;
            end
            // TODO: ldi (3), ld (4), st (5), bnz (6) and halt (7). For each,
            // set the signals it needs; everything else keeps the default
            // above. Hints:
            //   - imm is the immediate sign-extended to 16 bits: copy the top
            //     bit of the field into the spare bits, e.g. {{6{instr[9]}}, instr[9:0]}.
            //   - ldi writes imm back (wb_sel 1); ld writes the memory word (wb_sel 2).
            //   - st stores the register in bits [12:10]: read it on port 2.
            //   - bnz tests the register in bits [12:10]: read it on port 1.
            default: ;
        endcase
    end
endmodule

`default_nettype wire
