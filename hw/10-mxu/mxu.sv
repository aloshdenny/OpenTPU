// SPDX-License-Identifier: Apache-2.0
// mxu: the matrix unit. An N x N double-buffered systolic array (array_db),
// three buffers, two issue units and a requantisation pipeline, driven by
// four instructions with fixed, documented timing.
//
// Buffers (flip-flops here; SRAM macros in a real chip). Each row is N lanes:
//   W  WD rows of N INT8   the weights, written by the host
//   A  AD rows of N INT8   activations: written by the host and by POP
//   C  CD rows of N INT32  sums: written by MATMUL and ACC
//
// Instructions (64 bits, tests/golden.py encodes them):
//   [3:0] op  [15:8] a1  [23:16] a2  [31:24] m
//   POP only: [36:32] shift  [39:38] activation  [55:40] scale
//
//   LOAD_W a1        load W[a1 .. a1+N-1] into the shadow weights (W[a1+k]
//                    is row k of the matrix)
//   MATMUL a1 a2 m   C[a2+i] = A[a1+i] x weights, for i < m; the first row
//                    switches to the shadow weights
//   ACC    a1 a2 m   the same, but C[a2+i] += instead of =
//   POP    a1 a2 m   A[a2+j] = act(requant(C[a1+j], scale, shift)), j < m
//
// Timing, for an instruction that issues on edge p (instr_valid = 1 then):
//   LOAD_W  reads W on edges p+1 .. p+N, shifts weights in on p+2 .. p+N+1;
//           the weight unit is free again for an instruction on edge p+N
//   MATMUL  reads A[a1+i] on edge p+1+i, writes C[a2+i] on edge p+2N+1+i;
//           the stream unit is free again on edge p+m
//   ACC     also reads C[a2+i] on edge p+2N+i
//   POP     reads C[a1+j] on edge p+1+j, writes A[a2+j] on edge p+4+j;
//           the stream unit is free again on edge p+m
// LOAD_W uses the weight unit, the other three the stream unit, so a LOAD_W
// can run while a MATMUL streams. Nothing else is checked by the hardware:
// keeping a program's reads after the writes they need is the compiler's
// job (golden.schedule). err goes to 1, and stays there until reset, if an
// instruction arrives while its unit is busy, or with an unknown op.
// busy is 1 while anything at all is still to happen.
//
// The host may write W and A, and read A and C (rd_data on the next edge),
// only while busy is 0.
`default_nettype none

module mxu #(
    parameter int N  = 8,
    parameter int WD = 128,
    parameter int AD = 128,
    parameter int CD = 128
) (
    input  wire                 clk,
    input  wire                 rst,
    // the host
    input  wire                 wr_en,
    input  wire                 wr_sel,     // 0: W, 1: A
    input  wire  [7:0]          wr_addr,
    input  wire  [N-1:0][7:0]   wr_data,
    input  wire                 rd_en,
    input  wire                 rd_sel,     // 0: A (sign-extended), 1: C
    input  wire  [7:0]          rd_addr,
    output logic [N-1:0][31:0]  rd_data,
    // instructions
    input  wire                 instr_valid,
    input  wire  [63:0]         instr,
    output logic                busy,
    output logic                err
);
    localparam logic [3:0] OP_LOAD_W = 4'd1, OP_MATMUL = 4'd2, OP_ACC = 4'd3, OP_POP = 4'd4;
    localparam int WB = $clog2(WD), AB = $clog2(AD), CB = $clog2(CD);
    localparam int T = 2 * N;  // how deep the MATMUL tags go

    logic [N-1:0][7:0]  wmem [WD];
    logic [N-1:0][7:0]  amem [AD];
    logic [N-1:0][31:0] cmem [CD];

    // --- decode ---------------------------------------------------------------
    wire [3:0]  op    = instr[3:0];
    wire [7:0]  a1    = instr[15:8];
    wire [7:0]  a2    = instr[23:16];
    wire [7:0]  m     = instr[31:24];
    wire [4:0]  shift = instr[36:32];
    wire [1:0]  kind  = instr[39:38];
    wire [15:0] scale = instr[55:40];

    // --- the weight unit: LOAD_W -------------------------------------------------
    logic       w_on;
    logic [7:0] w_base, w_cnt;
    wire        w_last = w_cnt == 8'(N - 1);
    wire        w_free = !w_on || w_last;
    wire        w_take = instr_valid && op == OP_LOAD_W && w_free;

    logic              w_rd_v;
    logic [N-1:0][7:0] w_rd;

    // --- the stream unit: MATMUL, ACC, POP ---------------------------------------
    logic       s_on;
    logic [3:0] s_op;
    logic [7:0] s_a1, s_a2, s_m, s_cnt;
    logic [4:0] s_shift;
    logic [1:0] s_kind;
    logic [15:0] s_scale;
    wire        s_last = s_cnt == s_m - 8'd1;
    wire        s_free = !s_on || s_last;
    wire        is_s   = op == OP_MATMUL || op == OP_ACC || op == OP_POP;
    wire        s_take = instr_valid && is_s && s_free;
    wire        s_mm   = s_on && (s_op == OP_MATMUL || s_op == OP_ACC);
    wire        s_pop  = s_on && s_op == OP_POP;

    always_ff @(posedge clk) begin
        if (rst) begin
            w_on <= 1'b0;
            s_on <= 1'b0;
            err  <= 1'b0;
        end else begin
            if (w_on) begin
                w_cnt <= w_cnt + 8'd1;
                if (w_last) w_on <= 1'b0;
            end
            if (w_take) begin
                w_on   <= 1'b1;
                w_base <= a1;
                w_cnt  <= '0;
            end
            if (s_on) begin
                s_cnt <= s_cnt + 8'd1;
                if (s_last) s_on <= 1'b0;
            end
            if (s_take) begin
                s_on    <= m != 0;
                s_op    <= op;
                s_a1    <= a1;
                s_a2    <= a2;
                s_m     <= m;
                s_cnt   <= '0;
                s_shift <= shift;
                s_kind  <= kind;
                s_scale <= scale;
            end
            if (instr_valid && op != 4'd0 && !w_take && !s_take) err <= 1'b1;
        end
    end

    // --- reads that feed the array -------------------------------------------------
    logic              x_v, x_sw;
    logic [N-1:0][7:0] x_rd;
    // A MATMUL row's tag: valid, accumulate, and the C row it goes to.
    logic       t_v   [T];
    logic       t_acc [T];
    logic [7:0] t_row [T];

    always_ff @(posedge clk) begin
        w_rd <= wmem[WB'(w_base + 8'(N - 1) - w_cnt)];
        x_rd <= amem[AB'(s_a1 + s_cnt)];
        x_sw <= s_cnt == 8'd0;
        t_acc[0] <= s_op == OP_ACC;
        t_row[0] <= s_a2 + s_cnt;
        for (int i = 1; i < T; i++) begin
            t_acc[i] <= t_acc[i-1];
            t_row[i] <= t_row[i-1];
        end
        if (rst) begin
            w_rd_v <= 1'b0;
            x_v    <= 1'b0;
            for (int i = 0; i < T; i++) t_v[i] <= 1'b0;
        end else begin
            w_rd_v <= w_on;
            x_v    <= s_mm;
            t_v[0] <= s_mm;
            for (int i = 1; i < T; i++) t_v[i] <= t_v[i-1];
        end
    end

    wire               y_valid;
    wire [N-1:0][31:0] y;
    array_db #(.N(N)) u_array (
        .clk(clk), .rst(rst), .w_load(w_rd_v), .w_row(w_rd),
        .x_valid(x_v), .x_swap(x_sw), .x(x_rd), .y_valid(y_valid), .y(y)
    );

    // ACC reads the old sum one edge before y arrives.
    logic [N-1:0][31:0] c_old;
    always_ff @(posedge clk) c_old <= cmem[CB'(t_row[T-2])];

    // --- POP: read, requantise (2 edges), activate, write -----------------------
    logic [N-1:0][31:0] c_rd;
    logic        p_v   [3];
    logic [7:0]  p_row [3];
    logic [1:0]  p_kind [3];
    logic [15:0] p_scale;
    logic [4:0]  p_shift;
    always_ff @(posedge clk) begin
        c_rd       <= cmem[CB'(s_a1 + s_cnt)];
        p_row[0]   <= s_a2 + s_cnt;
        p_kind[0]  <= s_kind;
        p_scale    <= s_scale;
        p_shift    <= s_shift;
        for (int i = 1; i < 3; i++) begin
            p_row[i]  <= p_row[i-1];
            p_kind[i] <= p_kind[i-1];
        end
        if (rst) for (int i = 0; i < 3; i++) p_v[i] <= 1'b0;
        else begin
            p_v[0] <= s_pop;
            for (int i = 1; i < 3; i++) p_v[i] <= p_v[i-1];
        end
    end

    wire [N-1:0][7:0] q, out;
    genvar n;
    generate
        for (n = 0; n < N; n++) begin : g_lane
            requant u_rq (.clk(clk), .acc(c_rd[n]), .scale(p_scale), .shift(p_shift), .q(q[n]));
            act_lut u_act (.kind(p_kind[2]), .q(q[n]), .y(out[n]));
        end
    endgenerate

    // --- the buffers' writes, and the host's reads ------------------------------
    wire [N-1:0][7:0]  a_row = amem[AB'(rd_addr)];
    wire [N-1:0][31:0] a_ext;
    generate
        for (n = 0; n < N; n++) begin : g_ext
            assign a_ext[n] = {{24{a_row[n][7]}}, a_row[n]};
        end
    endgenerate
    always_ff @(posedge clk) begin
        if (wr_en && !wr_sel) wmem[WB'(wr_addr)] <= wr_data;
        if (wr_en && wr_sel)  amem[AB'(wr_addr)] <= wr_data;
        if (p_v[2])           amem[AB'(p_row[2])] <= out;
        if (t_v[T-1]) begin
            for (int i = 0; i < N; i++)
                cmem[CB'(t_row[T-1])][i] <= t_acc[T-1] ? y[i] + c_old[i] : y[i];
        end
        if (rd_en) rd_data <= rd_sel ? cmem[CB'(rd_addr)] : a_ext;
    end

    always_comb begin
        busy = w_on || s_on || w_rd_v || x_v;
        for (int i = 0; i < T; i++) busy = busy || t_v[i];
        for (int i = 0; i < 3; i++) busy = busy || p_v[i];
    end
endmodule

`default_nettype wire
