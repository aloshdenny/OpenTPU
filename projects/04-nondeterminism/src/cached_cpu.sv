// SPDX-License-Identifier: Apache-2.0
// Module 04: module 02's CPU, with or without a data cache.
//
//   CACHE = 0   the CPU's data port goes straight to memory
//   CACHE = 1   through cache.sv, with LINES lines
//
// The CPU and the cache have separate resets. Resetting only the CPU starts
// the program again with the cache still holding what the last run left in it.
`default_nettype none

module cached_cpu #(
    parameter int CACHE = 1,
    parameter int LINES = 8
) (
    input  wire        clk,
    input  wire        rst,         // the CPU
    input  wire        cache_rst,   // the cache
    // program memory
    output wire        imem_valid,
    output wire [7:0]  imem_addr,
    input  wire        imem_ready,
    input  wire [15:0] imem_data,
    // data memory (behind the cache, if there is one)
    output wire        mem_valid,
    output wire        mem_we,
    output wire [15:0] mem_addr,
    output wire [15:0] mem_wdata,
    input  wire        mem_ready,
    input  wire [15:0] mem_rdata,
    // status
    output wire        halted,
    output wire [7:0]  pc_out,
    output wire [15:0] hits,
    output wire [15:0] misses
);
    wire        d_valid, d_we, d_ready;
    wire [15:0] d_addr, d_wdata, d_rdata;

    cpu #(.PC_BITS(8)) core (
        .clk(clk), .rst(rst),
        .imem_valid(imem_valid), .imem_addr(imem_addr),
        .imem_ready(imem_ready), .imem_data(imem_data),
        .dmem_valid(d_valid), .dmem_we(d_we), .dmem_addr(d_addr),
        .dmem_wdata(d_wdata), .dmem_ready(d_ready), .dmem_rdata(d_rdata),
        .halted(halted), .pc_out(pc_out)
    );

    generate
        if (CACHE) begin : with_cache
            cache #(.LINES(LINES)) dcache (
                .clk(clk), .rst(cache_rst),
                .c_valid(d_valid), .c_we(d_we), .c_addr(d_addr), .c_wdata(d_wdata),
                .c_ready(d_ready), .c_rdata(d_rdata),
                .m_valid(mem_valid), .m_we(mem_we), .m_addr(mem_addr), .m_wdata(mem_wdata),
                .m_ready(mem_ready), .m_rdata(mem_rdata),
                .hits(hits), .misses(misses)
            );
        end else begin : no_cache
            assign mem_valid = d_valid;
            assign mem_we    = d_we;
            assign mem_addr  = d_addr;
            assign mem_wdata = d_wdata;
            assign d_ready   = mem_ready;
            assign d_rdata   = mem_rdata;
            assign hits      = 16'd0;
            assign misses    = 16'd0;
        end
    endgenerate
endmodule

`default_nettype wire
