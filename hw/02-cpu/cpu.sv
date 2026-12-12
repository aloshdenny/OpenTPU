// SPDX-License-Identifier: Apache-2.0
// Module 02: the CPU. One instruction at a time, through six states:
//
//   FETCH    ask program memory for the word at pc; wait for it
//   DECODE   the decoder works out what the word means
//   REQUEST  compute the data address (ld and st)
//   WAIT     ld and st: wait for data memory; everything else: one cycle
//   EXECUTE  the ALU computes
//   UPDATE   write the register, move pc on (or branch), or halt
//
// The state machine follows the multi-cycle design of tiny-gpu by Adam
// Majmudar (https://github.com/adam-maj/tiny-gpu); this code is written
// for OpenTPU.
//
// Memories answer through a valid/ready handshake: the CPU holds valid high,
// and the memory raises ready for one cycle when the word is there (or, for a
// write, when it has been stored).
`default_nettype none

module cpu #(
    parameter int PC_BITS = 8
) (
    input  wire               clk,
    input  wire               rst,          // synchronous, active high
    // program memory
    output wire               imem_valid,
    output wire [PC_BITS-1:0] imem_addr,
    input  wire               imem_ready,
    input  wire [15:0]        imem_data,
    // data memory
    output wire               dmem_valid,
    output wire               dmem_we,
    output wire [15:0]        dmem_addr,
    output wire [15:0]        dmem_wdata,
    input  wire               dmem_ready,
    input  wire [15:0]        dmem_rdata,
    // status
    output wire               halted,
    output wire [PC_BITS-1:0] pc_out
);
    typedef enum logic [2:0] {
        FETCH, DECODE, REQUEST, WAIT, EXECUTE, UPDATE, HALTED
    } state_t;

    state_t             state;
    reg [PC_BITS-1:0]   pc;
    reg [15:0]          ir;       // the instruction being run
    reg [15:0]          addr;     // the data address, from REQUEST
    reg [15:0]          mdr;      // the word read from data memory
    reg [15:0]          result;   // the ALU result, from EXECUTE

    // Decode the instruction register.
    wire [2:0]  rd, ra1, ra2;
    wire [15:0] imm;
    wire [1:0]  alu_op, wb_sel;
    wire        reg_write, mem_read, mem_write, branch, halt;
    decoder dec (
        .instr(ir), .rd(rd), .ra1(ra1), .ra2(ra2), .imm(imm), .alu_op(alu_op),
        .wb_sel(wb_sel), .reg_write(reg_write), .mem_read(mem_read),
        .mem_write(mem_write), .branch(branch), .halt(halt)
    );

    // Registers: read all the time, written in UPDATE.
    wire [15:0] rd1, rd2;
    reg  [15:0] wd;
    always_comb begin
        case (wb_sel)
            2'd1:    wd = imm;
            2'd2:    wd = mdr;
            default: wd = result;
        endcase
    end
    regfile regs (
        .clk(clk), .rst(rst), .ra1(ra1), .rd1(rd1), .ra2(ra2), .rd2(rd2),
        .we(state == UPDATE && reg_write), .wa(rd), .wd(wd)
    );

    wire [15:0] y;
    alu alu_unit (.op(alu_op), .a(rd1), .b(rd2), .y(y));

    wire is_mem = mem_read | mem_write;

    always_ff @(posedge clk) begin
        if (rst) begin
            state  <= FETCH;
            pc     <= '0;
            ir     <= 16'd0;
            addr   <= 16'd0;
            mdr    <= 16'd0;
            result <= 16'd0;
        end else begin
            case (state)
                FETCH: if (imem_ready) begin
                    ir    <= imem_data;
                    state <= DECODE;
                end
                DECODE:  state <= REQUEST;
                REQUEST: begin
                    addr  <= rd1 + imm;
                    state <= WAIT;
                end
                WAIT: if (!is_mem) begin
                    state <= EXECUTE;
                end else if (dmem_ready) begin
                    mdr   <= dmem_rdata;
                    state <= EXECUTE;
                end
                EXECUTE: begin
                    result <= y;
                    state  <= UPDATE;
                end
                UPDATE: begin
                    if (halt) begin
                        state <= HALTED;
                    end else begin
                        pc    <= (branch && rd1 != 16'd0) ? pc + 1'b1 + imm[PC_BITS-1:0] : pc + 1'b1;
                        state <= FETCH;
                    end
                end
                default: state <= HALTED;
            endcase
        end
    end

    assign imem_valid = (state == FETCH);
    assign imem_addr  = pc;
    assign dmem_valid = (state == WAIT) && is_mem;
    assign dmem_we    = mem_write;
    assign dmem_addr  = addr;
    assign dmem_wdata = rd2;
    assign halted     = (state == HALTED);
    assign pc_out     = pc;
endmodule

`default_nettype wire
