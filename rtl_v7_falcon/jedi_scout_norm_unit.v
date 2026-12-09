// =============================================================================
// rtl_v7_falcon/jedi_scout_norm_unit.v
// FALCON V7.0.1 / SYNC-38 Gate 38A (Mode B — 100.0 MHz Full-Rate Canary Closure):
// - +1 Pipeline Register Stage splitting the 32x32 X/W Squarers into:
//   * Stage 1 (s1): 16x16 partial products (H_s*H_s, H_s*L_u, L_u*L_u; 0 pre-negate)
//   * Stage 2 (s2): 48-bit upper partial-product sum + 16-bit pass-through -> sq_x_q / sq_w_q
// - 36+36-bit carry-pipelined 72-bit accumulators (nx0 & nw0) cutting the 9.69 ns
//   72-bit ripple chain in half (~3.4 ns per half) with 1-cycle carry fold + 2-cycle
//   Cauchy-Schwarz settle handshake (scout_valid_o).
// - 100% bit-exact to V6.0 Cauchy-Schwarz Early Reject: CEIL(LHS) < FLOOR(RHS) in Q4.60.
// =============================================================================
`timescale 1ns/1ps
`default_nettype none

module jedi_scout_norm_unit (
    input  wire               clk_i,
    input  wire               rst_n_i,
    input  wire               start_i,
    input  wire               vec_valid_i,
    input  wire               nw0_use_cache_i,
    input  wire               q214_mode_i,
    input  wire               scout_bypass_i,
    input  wire signed [31:0] x0_word_i,
    input  wire signed [31:0] w0_word_i,
    input  wire signed [74:0] dot0_q60_i,
    output wire               scout_valid_o,
    output wire               scout_reject_npu_o,
    output wire               scout_reject_tai_o,
    output wire        [31:0] rem_x_hi_o,
    output wire        [31:0] rem_w_hi_o
);

    localparam [31:0] U_Q30_PREC  = 32'h4000_0040;
    localparam [31:0] U_Q30_Q214  = 32'h401C_0000;
    localparam signed [45:0] TAU_CS_TAI = 46'sd1063004405; // 32'h3F5C_28F5
    localparam signed [45:0] TAU_CS_NPU = 46'sd730144439;  // 32'h2B85_1EB7
    localparam signed [45:0] MAX_U32    = 46'sd4294967295; // 32'hFFFF_FFFF

    // -------------------------------------------------------------------------
    // Stage 1: 16x16 Partial-Product Decomposition (x = 2^16 * H_s + L_u)
    // Exact for all 2^32 two's-complement values [-2^31, +2^31 - 1].
    // -------------------------------------------------------------------------
    wire signed [15:0] x_hi_s_w = x0_word_i[31:16];
    wire signed [16:0] x_lo_s_w = {1'b0, x0_word_i[15:0]};
    wire        [15:0] x_lo_u_w = x0_word_i[15:0];

    wire signed [15:0] w_hi_s_w = w0_word_i[31:16];
    wire signed [16:0] w_lo_s_w = {1'b0, w0_word_i[15:0]};
    wire        [15:0] w_lo_u_w = w0_word_i[15:0];

    wire signed [31:0] px_hh_comb_w = x_hi_s_w * x_hi_s_w;
    wire signed [32:0] px_hl_comb_w = x_hi_s_w * x_lo_s_w;
    wire        [31:0] px_ll_comb_w = x_lo_u_w * x_lo_u_w;

    wire signed [31:0] pw_hh_comb_w = w_hi_s_w * w_hi_s_w;
    wire signed [32:0] pw_hl_comb_w = w_hi_s_w * w_lo_s_w;
    wire        [31:0] pw_ll_comb_w = w_lo_u_w * w_lo_u_w;

    reg               s1_vld_q;
    reg        [31:0] px_hh_q;
    reg signed [32:0] px_hl_q;
    reg        [31:0] px_ll_q;
    reg        [31:0] pw_hh_q;
    reg signed [32:0] pw_hl_q;
    reg        [31:0] pw_ll_q;

    // -------------------------------------------------------------------------
    // Stage 2: 48-Bit Upper Partial-Product Combine (bits [15:0] pass directly)
    // -------------------------------------------------------------------------
    wire [47:0] sq_x_up48_w = {px_hh_q, px_ll_q[31:16]} + {{14{px_hl_q[32]}}, px_hl_q, 1'b0};
    wire [47:0] sq_w_up48_w = {pw_hh_q, pw_ll_q[31:16]} + {{14{pw_hl_q[32]}}, pw_hl_q, 1'b0};

    reg        prod_vld_q;
    reg        use_cache_lat_q;
    reg [63:0] sq_x_q;
    reg [63:0] sq_w_q;

    // -------------------------------------------------------------------------
    // Stage 3: 36+36-Bit Carry-Pipelined 72-Bit Accumulators + 2-Cycle Settle
    // -------------------------------------------------------------------------
    reg [35:0] nx0_lo_q;
    reg [35:0] nx0_hi_q;
    reg        nx0_cy_q;

    reg [35:0] nw0_lo_q;
    reg [35:0] nw0_hi_q;
    reg        nw0_cy_q;

    reg [71:0] nw0_cache_q;
    reg        nw0_cache_vld_q;

    reg [6:0]  word_cnt_q;
    reg        carry_drain_q;
    reg        settle_vld_q;
    reg        scout_valid_q;

    wire [36:0] nx0_lo_sum_w = {1'b0, nx0_lo_q} + {1'b0, sq_x_q[35:0]};
    wire [35:0] nx0_hi_sum_w = nx0_hi_q + {8'd0, sq_x_q[63:36]} + {35'd0, nx0_cy_q};
    wire [35:0] nx0_hi_drn_w = nx0_hi_q + {35'd0, nx0_cy_q};

    wire [36:0] nw0_lo_sum_w = {1'b0, nw0_lo_q} + {1'b0, sq_w_q[35:0]};
    wire [35:0] nw0_hi_sum_w = nw0_hi_q + {8'd0, sq_w_q[63:36]} + {35'd0, nw0_cy_q};
    wire [35:0] nw0_hi_drn_w = nw0_hi_q + {35'd0, nw0_cy_q};

    always @(posedge clk_i or negedge rst_n_i) begin
        if (!rst_n_i) begin
            s1_vld_q        <= 1'b0;
            px_hh_q         <= 32'd0;
            px_hl_q         <= 33'sd0;
            px_ll_q         <= 32'd0;
            pw_hh_q         <= 32'd0;
            pw_hl_q         <= 33'sd0;
            pw_ll_q         <= 32'd0;
            prod_vld_q      <= 1'b0;
            use_cache_lat_q <= 1'b0;
            sq_x_q          <= 64'd0;
            sq_w_q          <= 64'd0;
            nx0_lo_q        <= 36'd0;
            nx0_hi_q        <= 36'd0;
            nx0_cy_q        <= 1'b0;
            nw0_lo_q        <= 36'd0;
            nw0_hi_q        <= 36'd0;
            nw0_cy_q        <= 1'b0;
            nw0_cache_q     <= 72'd0;
            nw0_cache_vld_q <= 1'b0;
            word_cnt_q      <= 7'd0;
            carry_drain_q   <= 1'b0;
            settle_vld_q    <= 1'b0;
            scout_valid_q   <= 1'b0;
        end else begin
            if (start_i) begin
                s1_vld_q        <= 1'b0;
                prod_vld_q      <= 1'b0;
                nx0_lo_q        <= 36'd0;
                nx0_hi_q        <= 36'd0;
                nx0_cy_q        <= 1'b0;
                word_cnt_q      <= 7'd0;
                carry_drain_q   <= 1'b0;
                settle_vld_q    <= 1'b0;
                scout_valid_q   <= 1'b0;
                use_cache_lat_q <= nw0_use_cache_i & nw0_cache_vld_q;
                if (!(nw0_use_cache_i & nw0_cache_vld_q)) begin
                    nw0_lo_q <= 36'd0;
                    nw0_hi_q <= 36'd0;
                    nw0_cy_q <= 1'b0;
                end
            end else begin
                // Stage 1: 16x16 partial products
                if (vec_valid_i) begin
                    px_hh_q  <= px_hh_comb_w[31:0];
                    px_hl_q  <= px_hl_comb_w;
                    px_ll_q  <= px_ll_comb_w;
                    pw_hh_q  <= pw_hh_comb_w[31:0];
                    pw_hl_q  <= pw_hl_comb_w;
                    pw_ll_q  <= pw_ll_comb_w;
                    s1_vld_q <= 1'b1;
                end else begin
                    s1_vld_q <= 1'b0;
                end

                // Stage 2: 48-bit upper partial-product combine
                if (s1_vld_q) begin
                    sq_x_q     <= {sq_x_up48_w, px_ll_q[15:0]};
                    sq_w_q     <= {sq_w_up48_w, pw_ll_q[15:0]};
                    prod_vld_q <= 1'b1;
                end else begin
                    prod_vld_q <= 1'b0;
                end

                // Stage 3: 36+36-bit carry-pipelined accumulation & carry fold
                if (prod_vld_q) begin
                    nx0_lo_q      <= nx0_lo_sum_w[35:0];
                    nx0_cy_q      <= nx0_lo_sum_w[36];
                    nx0_hi_q      <= nx0_hi_sum_w;
                    word_cnt_q    <= word_cnt_q + 7'd1;
                    carry_drain_q <= (word_cnt_q == 7'd63);
                    if (!use_cache_lat_q) begin
                        nw0_lo_q <= nw0_lo_sum_w[35:0];
                        nw0_cy_q <= nw0_lo_sum_w[36];
                        nw0_hi_q <= nw0_hi_sum_w;
                    end
                end else begin
                    carry_drain_q <= 1'b0;
                    nx0_cy_q      <= 1'b0;
                    if (nx0_cy_q) begin
                        nx0_hi_q <= nx0_hi_drn_w;
                    end
                    if (!use_cache_lat_q) begin
                        nw0_cy_q <= 1'b0;
                        if (nw0_cy_q) begin
                            nw0_hi_q <= nw0_hi_drn_w;
                        end
                    end
                    if (carry_drain_q && !use_cache_lat_q) begin
                        nw0_cache_q     <= {nw0_hi_drn_w, nw0_lo_q};
                        nw0_cache_vld_q <= 1'b1;
                    end
                end

                // Hardware 2-cycle Cauchy-Schwarz settle after carry_drain_q freezes nx0/nw0
                if (carry_drain_q) begin
                    settle_vld_q <= 1'b1;
                end else begin
                    settle_vld_q <= 1'b0;
                end

                if (settle_vld_q) begin
                    scout_valid_q <= 1'b1;
                end
            end
        end
    end

    wire [71:0] nx0_acc_w   = {nx0_hi_q, nx0_lo_q};
    wire [71:0] nw0_acc_w   = {nw0_hi_q, nw0_lo_q};
    wire [71:0] nw0_eff_w   = use_cache_lat_q ? nw0_cache_q : nw0_acc_w;
    wire [31:0] u_q30_w     = q214_mode_i ? U_Q30_Q214 : U_Q30_PREC;

    wire [31:0] nx0_q30_w   = (|nx0_acc_w[71:62]) ? 32'hFFFF_FFFF : nx0_acc_w[61:30];
    wire [31:0] nw0_q30_w   = (|nw0_eff_w[71:62]) ? 32'hFFFF_FFFF : nw0_eff_w[61:30];

    wire [31:0] rem_x_hi_w  = (nx0_q30_w >= u_q30_w) ? 32'd0 : (u_q30_w - nx0_q30_w);
    wire [31:0] rem_w_hi_w  = (nw0_q30_w >= u_q30_w) ? 32'd0 : (u_q30_w - nw0_q30_w);

    // dot0_ceil = (D_0 >>> 30) + 1 in signed 46-bit precision
    wire signed [44:0] d0_shr30_w  = dot0_q60_i[74:30];
    wire signed [45:0] dot0_ceil_w = {d0_shr30_w[44], d0_shr30_w} + 46'sd1;

    wire signed [45:0] diff_npu_w  = TAU_CS_NPU - dot0_ceil_w;
    wire signed [45:0] diff_tai_w  = TAU_CS_TAI - dot0_ceil_w;

    wire [31:0] gap_npu_w = (dot0_ceil_w >= TAU_CS_NPU) ? 32'd0 :
                            ((diff_npu_w > MAX_U32) ? 32'hFFFF_FFFF : diff_npu_w[31:0]);
    wire [31:0] gap_tai_w = (dot0_ceil_w >= TAU_CS_TAI) ? 32'd0 :
                            ((diff_tai_w > MAX_U32) ? 32'hFFFF_FFFF : diff_tai_w[31:0]);

    wire [63:0] lhs64_w     = {32'd0, rem_x_hi_w} * {32'd0, rem_w_hi_w};
    wire [63:0] rhs_npu64_w = {32'd0, gap_npu_w}  * {32'd0, gap_npu_w};
    wire [63:0] rhs_tai64_w = {32'd0, gap_tai_w}  * {32'd0, gap_tai_w};

    assign scout_valid_o      = scout_valid_q;
    assign rem_x_hi_o         = rem_x_hi_w;
    assign rem_w_hi_o         = rem_w_hi_w;
    assign scout_reject_npu_o = (~scout_bypass_i) & (dot0_ceil_w < TAU_CS_NPU) & (lhs64_w < rhs_npu64_w);
    assign scout_reject_tai_o = (~scout_bypass_i) & (dot0_ceil_w < TAU_CS_TAI) & (lhs64_w < rhs_tai64_w);

    wire _unused_ok = &{1'b0, nx0_acc_w[29:0], nw0_eff_w[29:0], dot0_q60_i[29:0], diff_npu_w[45:32], diff_tai_w[45:32]};
endmodule
`default_nettype wire
