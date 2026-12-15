// SPDX-License-Identifier: Apache-2.0
// tpu_bench: the TPU core with its program memory and main memory, for the
// tests. Given: you do not need to change it.
//
// A pulse on load reads imem.hex and main.hex (from the directory the
// simulator runs in) and starts main_log.txt, where every main-memory
// access is written as "edge row 0" (a read asked for) or "edge row 1" (a
// write). A pulse on dump writes main rows dump_lo .. dump_hi to
// main_out.hex. edges counts the rising edges since reset was released.
`default_nettype none

module tpu_bench #(
    parameter int N         = 8,
    parameter int M         = 4,
    parameter int WD        = 32,
    parameter int AD        = 256,
    parameter int CD        = 256,
    parameter int VD        = 65536,
    parameter int LAT       = 1,
    parameter int PB        = 20,
    parameter int MAB       = 24,
    parameter int MAIN_ROWS = 1 << 20
) (
    input  wire         clk,
    input  wire         rst,
    input  wire         load,
    input  wire         dump,
    input  wire  [31:0] dump_lo,
    input  wire  [31:0] dump_hi,
    output wire         halted,
    output wire         err,
    output logic [31:0] edges
);
    logic [127:0]   rom  [1 << PB];
    logic [N*8-1:0] mem  [MAIN_ROWS];
    logic [N*8-1:0] pipe [LAT];
    localparam int RB = $clog2(MAIN_ROWS);

    wire [PB-1:0]     imem_addr;
    wire              mem_rd, mem_wr;
    wire [MAB-1:0]    mem_addr;
    wire [N-1:0][7:0] mem_wdata;

    tpu #(.N(N), .M(M), .WD(WD), .AD(AD), .CD(CD), .VD(VD), .LAT(LAT), .PB(PB), .MAB(MAB)) dut (
        .clk(clk), .rst(rst),
        .imem_addr(imem_addr), .imem_data(rom[imem_addr]),
        .mem_rd(mem_rd), .mem_wr(mem_wr), .mem_addr(mem_addr), .mem_wdata(mem_wdata),
        .mem_rdata(pipe[LAT-1]),
        .halted(halted), .err(err)
    );

    integer fd = 0;
    always @(posedge load) begin
        $readmemh("imem.hex", rom);
        $readmemh("main.hex", mem);
        fd = $fopen("main_log.txt", "w");
    end
    always @(posedge dump) begin
        $writememh("main_out.hex", mem, dump_lo, dump_hi);
        if (fd != 0) $fflush(fd);
    end

    always @(posedge clk) begin
        edges <= rst ? 32'd0 : edges + 32'd1;
        if (!rst && mem_rd) begin
            pipe[0] <= mem[RB'(mem_addr)];
            if (fd != 0) $fwrite(fd, "%0d %0d 0\n", edges + 32'd1, mem_addr);
        end
        for (int i = 1; i < LAT; i++) pipe[i] <= pipe[i-1];
        if (!rst && mem_wr) begin
            mem[RB'(mem_addr)] <= mem_wdata;
            if (fd != 0) $fwrite(fd, "%0d %0d 1\n", edges + 32'd1, mem_addr);
        end
    end
endmodule

`default_nettype wire
