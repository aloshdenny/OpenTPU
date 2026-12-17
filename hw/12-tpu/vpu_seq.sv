// SPDX-License-Identifier: Apache-2.0
// The vector unit's two sequential helpers. Each works out one bit of its
// answer an edge, for a fixed number of edges, so the vector unit knows
// exactly when the answer is ready without being told.

`default_nettype none

// isqrt40: root = floor(sqrt(v)) for v < 2^40. Loaded on the edge start is
// 1 before; root is final after 20 more edges.
module isqrt40 (
    input  wire         clk,
    input  wire         start,
    input  wire  [39:0] v,
    output logic [19:0] root
);
    logic [39:0] rad;
    logic [23:0] rem;
    logic [4:0]  i;
    wire  [23:0] rem2  = {rem[21:0], rad[39:38]};
    wire  [23:0] trial = {2'b00, root, 2'b01};

    always_ff @(posedge clk) begin
        if (start) begin
            rad  <= v;
            rem  <= '0;
            root <= '0;
            i    <= 5'd20;
        end else if (i != 5'd0) begin
            if (rem2 >= trial) begin
                rem  <= rem2 - trial;
                root <= {root[18:0], 1'b1};
            end else begin
                rem  <= rem2;
                root <= {root[18:0], 1'b0};
            end
            rad <= {rad[37:0], 2'b00};
            i   <= i - 5'd1;
        end
    end
endmodule

// div31: q = dividend / divisor (0 if divisor is 0), for a dividend below
// 2^31. Loaded on the edge start is 1 before; q is final after 31 more edges.
module div31 (
    input  wire         clk,
    input  wire         start,
    input  wire  [30:0] dividend,
    input  wire  [31:0] divisor,
    output logic [30:0] q
);
    logic [30:0] dd, qq;
    logic [32:0] rem;
    logic [31:0] dv;
    logic [4:0]  i;
    logic        dz;           // the divisor is 0
    wire  [32:0] rem2 = {rem[31:0], dd[30]};

    always_ff @(posedge clk) begin
        if (start) begin
            dd  <= dividend;
            dv  <= divisor;
            dz  <= divisor == 32'd0;
            rem <= '0;
            qq  <= '0;
            i   <= 5'd31;
        end else if (i != 5'd0) begin
            if (rem2 >= {1'b0, dv}) begin
                rem <= rem2 - {1'b0, dv};
                qq  <= {qq[29:0], 1'b1};
            end else begin
                rem <= rem2;
                qq  <= {qq[29:0], 1'b0};
            end
            dd <= {dd[29:0], 1'b0};
            i  <= i - 5'd1;
        end
    end
    assign q = dz ? 31'd0 : qq;
endmodule

`default_nettype wire
