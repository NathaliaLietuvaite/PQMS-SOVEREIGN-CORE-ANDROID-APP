// =============================================================================
// pqms_citybrain_pfad_b/rtl/ec2_falcon_coproc_bridge.sv
//
// PQMS Pfad B (Step B1 & B3) — 100.0 MHz Synthesizable Dual-SoC Co-Processor
// Bridge & 0-Cycle Fail-Closed Safety Voter (`Chip EC2` <-> `FALCON V7.0.2`)
//
// Architecture:
//   1. Polls `FALCON V7.0.2` (`vmax_v6_jedi_top` QFN-64) over its 4-pin 40-bit
//      MSB-first `DBG_SPI` (`7'h10` STATUS0 & `7'h11` RCF_QUAD_Q30 @ 25.0 MHz).
//   2. Applies Conservative Fail-Closed `Q2.30 -> UQ1.15` Quantization:
//      - Floor truncation on `RCF` (`rcf_q30 >> 15`, clamped to `0` on any fault)
//      - Ceiling rounding on `DeltaE` (`(de_q30 >> 15) + |de_q30[14:0]`)
//   3. Streams two 20-bit MSB-first `Sensor-SPI` frames (`{3'd0, par, rcf_q15}`
//      and `{3'd1, par, de_q15}` @ 12.5 MHz, honoring EC2's 2-FF SCK edge sampler)
//      into `Chip EC2` (`qmk_evol_soc_v2_mpw_padframe` `spi_regs_q[0..1]`) while
//      capturing `EC2`'s 16-bit `active_evol_gen_id` (`0x0002` Gen-2) on `MISO`.
//   4. Enforces 0-Cycle Hardware Dual-Die Fail-Closed Actuator Clamp:
//      `ACT_SAFE_P = (EC2.act_en == 2'b10) && EC2.sto_rel_n && FALCON.act_en_p
//                    && !FALCON.act_en_n && ROBOT_STO_N && !faults`
//      `ACT_SAFE_N = ~ACT_SAFE_P` (complementary differential safety rail).
//
// License: 100 % MIT Open Source License (Universal Heritage Commons)
// =============================================================================

`default_nettype none
`timescale 1ns / 1ps

module ec2_falcon_coproc_bridge #(
    parameter logic [15:0] HB_WATCHDOG_MAX = 16'd4096,
    parameter logic [23:0] STALE_EPOCH_MAX = 24'd500000
) (
    input  wire         clk_100m,
    input  wire         rst_n,
    input  wire         pll_locked_i,

    // External Safety Loop & Host Epoch Control
    input  wire         ext_veto_ni,
    input  wire         robot_sto_ni,
    input  wire         auto_poll_en_i,
    input  wire         poll_trig_i,
    input  wire         stale_guard_en_i,
    input  wire  [31:0] host_delta_e_q30_i,

    // FALCON V7.0.2 QFN-64 Co-Processor Interface (DBG_SPI + Safety Island)
    output logic        falcon_dbg_cs_no,
    output logic        falcon_dbg_sck_o,
    output logic        falcon_dbg_mosi_o,
    input  wire         falcon_dbg_miso_i,
    input  wire         falcon_epoch_ack_i,
    input  wire         falcon_ospi_irq_ni,
    input  wire         falcon_act_en_p_i,
    input  wire         falcon_act_en_n_i,
    input  wire         falcon_tai_heartbeat_i,
    input  wire         falcon_kat_pass_i,
    input  wire         falcon_dmr_fault_i,
    input  wire         falcon_costbound_trip_i,
    input  wire         falcon_tile_fault_i,
    input  wire   [1:0] falcon_gear_stat_i,
    output wire         falcon_veto_no,

    // Chip EC2 (QMK-EVOL-SOC-V2 QFN-64) Sensor-SPI & Safety Interface
    output logic        ec2_sens_spi_cs_no,
    output logic        ec2_sens_spi_sck_o,
    output logic        ec2_sens_spi_mosi_o,
    input  wire         ec2_sens_spi_miso_i,
    input  wire   [1:0] ec2_act_en_i,
    input  wire         ec2_critical_unlock_i,
    input  wire         ec2_robot_sto_release_ni,
    input  wire         ec2_irq4_act_veto_i,

    // 0-Cycle Dual-Die Complementary Actuator Clamp & Bridge Telemetry
    output wire         act_safe_p_o,
    output wire         act_safe_n_o,
    output wire         bridge_busy_o,
    output logic        verdict_sync_pulse_o,
    output logic [31:0] latched_status0_o,
    output logic [31:0] latched_rcf_q30_o,
    output logic [15:0] quant_rcf_q15_o,
    output logic [15:0] quant_delta_e_q15_o,
    output logic [15:0] ec2_evol_gen_id_o,
    output wire         tai_hb_timeout_o,
    output wire         spi_link_stale_o,
    output wire   [7:0] fault_mask_o
);

    typedef enum logic [2:0] {
        ST_IDLE    = 3'd0,
        ST_F_STAT  = 3'd1,
        ST_F_GAP1  = 3'd2,
        ST_F_RCF   = 3'd3,
        ST_F_GAP2  = 3'd4,
        ST_E_RCF   = 3'd5,
        ST_E_GAP1  = 3'd6,
        ST_E_DE    = 3'd7
    } state_t;

    state_t      state_q;
    logic  [1:0] fsub_q;
    logic  [5:0] fbit_q;
    logic [38:0] ftx_sh_q;
    logic [31:0] frx_sh_q;

    logic  [2:0] esub_q;
    logic  [4:0] ebit_q;
    logic [18:0] etx_sh_q;
    logic [15:0] erx_gen_sh_q;
    logic  [2:0] gap_cnt_q;
    logic        de_done_gap_q;

    // Edge detectors for FALCON epoch_ack (rising) & ospi_irq_n (falling)
    logic epoch_ack_d_q;
    logic ospi_irq_n_d_q;
    wire  auto_trig_w = auto_poll_en_i && (
        (falcon_epoch_ack_i && (!epoch_ack_d_q)) ||
        ((!falcon_ospi_irq_ni) && ospi_irq_n_d_q)
    );

    // TAI Heartbeat toggle watchdog
    logic        hb_prev_q;
    logic [15:0] hb_age_q;
    assign tai_hb_timeout_o = (hb_age_q >= HB_WATCHDOG_MAX);

    // SPI epoch freshness counter
    logic [23:0] stale_age_q;
    logic        ever_synced_q;
    assign spi_link_stale_o = stale_guard_en_i && (
        (!ever_synced_q) || (stale_age_q >= STALE_EPOCH_MAX)
    );

    // Cross-couple external veto, ROBOT_STO_N, and EC2 actuator-veto IRQ back into FALCON
    assign falcon_veto_no = ext_veto_ni && robot_sto_ni && (!ec2_irq4_act_veto_i);

    // Decode FALCON STATUS0 safety bits (from jedi_central_spine.v status0_w)
    // bit 17: npu_tier_ok, bit 18: tai_tier_ok, bit 19: born_valid, bit 20: upper_guard_ok
    // bit 21: dmr_divergence, bit 22: watchdog_trip, bit 23: scout_aborted, bit 25: gear1_lockout
    wire status0_clean_w = latched_status0_o[17]
                        && latched_status0_o[18]
                        && latched_status0_o[20]
                        && (!latched_status0_o[21])
                        && (!latched_status0_o[22])
                        && (!latched_status0_o[23])
                        && (!latched_status0_o[25]);

    wire falcon_hw_fault_w = falcon_dmr_fault_i
                          || falcon_costbound_trip_i
                          || falcon_tile_fault_i
                          || (!falcon_kat_pass_i)
                          || tai_hb_timeout_o
                          || (falcon_gear_stat_i == 2'b11);

    // Conservative Fail-Closed Q2.30 -> UQ1.15 Quantizer
    // RCF: floor shift (>> 15), clamped to 0x7FFF at 1.0, collapsed to 0x0000 on fault
    wire [15:0] raw_rcf_floor_q15_w = (|latched_rcf_q30_o[31:30])
        ? 16'h7FFF
        : {1'b0, latched_rcf_q30_o[29:15]};

    wire [15:0] next_rcf_q15_w = (falcon_hw_fault_w || (!status0_clean_w))
        ? 16'h0000
        : raw_rcf_floor_q15_w;

    // DeltaE: ceiling shift ((>> 15) + |frac[14:0]), clamped to 0x7FFF on overflow/fault
    wire        de_has_frac_w     = |host_delta_e_q30_i[14:0];
    wire [16:0] de_ceil_wide_w    = {1'b0, host_delta_e_q30_i[29:15]} + {16'd0, de_has_frac_w};
    wire        de_overflow_w     = (|host_delta_e_q30_i[31:30]) || de_ceil_wide_w[16] || de_ceil_wide_w[15];
    wire [15:0] raw_de_ceil_q15_w = de_overflow_w ? 16'h7FFF : {1'b0, de_ceil_wide_w[14:0]};
    wire [15:0] next_de_q15_w     = (falcon_hw_fault_w || (!status0_clean_w))
        ? 16'h7FFF
        : raw_de_ceil_q15_w;

    // 0-Cycle Combinational Dual-Die Fail-Closed ACT_SAFE Voter
    wire falcon_diff_rail_ok_w = falcon_act_en_p_i && (!falcon_act_en_n_i);
    wire falcon_safe_vote_w    = falcon_diff_rail_ok_w && (!falcon_hw_fault_w);
    wire ec2_safe_vote_w       = (ec2_act_en_i == 2'b10)
                              && ec2_critical_unlock_i
                              && ec2_robot_sto_release_ni
                              && (!ec2_irq4_act_veto_i);

    wire dual_act_safe_w = rst_n
                        && pll_locked_i
                        && ext_veto_ni
                        && robot_sto_ni
                        && falcon_safe_vote_w
                        && ec2_safe_vote_w
                        && (!spi_link_stale_o);

    assign act_safe_p_o  = dual_act_safe_w;
    assign act_safe_n_o  = ~dual_act_safe_w;
    assign bridge_busy_o = (state_q != ST_IDLE) || de_done_gap_q;

    assign fault_mask_o = {
        spi_link_stale_o,
        tai_hb_timeout_o,
        !robot_sto_ni,
        !ext_veto_ni,
        !ec2_robot_sto_release_ni,
        ec2_act_en_i != 2'b10,
        !falcon_diff_rail_ok_w,
        falcon_hw_fault_w
    };

    // Heartbeat & Stale Epoch Counters
    always_ff @(posedge clk_100m or negedge rst_n) begin
        if (!rst_n) begin
            hb_prev_q     <= 1'b0;
            hb_age_q      <= 16'd0;
            stale_age_q   <= 24'd0;
            ever_synced_q <= 1'b0;
            epoch_ack_d_q <= 1'b0;
            ospi_irq_n_d_q <= 1'b1;
        end else begin
            epoch_ack_d_q  <= falcon_epoch_ack_i;
            ospi_irq_n_d_q <= falcon_ospi_irq_ni;
            hb_prev_q      <= falcon_tai_heartbeat_i;

            if (falcon_tai_heartbeat_i ^ hb_prev_q) begin
                hb_age_q <= 16'd0;
            end else if (hb_age_q < 16'hFFFF) begin
                hb_age_q <= hb_age_q + 16'd1;
            end

            if (verdict_sync_pulse_o) begin
                stale_age_q   <= 24'd0;
                ever_synced_q <= 1'b1;
            end else if (stale_age_q < 24'hFF_FFFF) begin
                stale_age_q <= stale_age_q + 24'd1;
            end
        end
    end

    // Dual-SPI Bridge Master FSM (40-bit FALCON DBG_SPI -> 20-bit EC2 Sensor-SPI)
    always_ff @(posedge clk_100m or negedge rst_n) begin
        if (!rst_n) begin
            state_q              <= ST_IDLE;
            fsub_q               <= 2'd0;
            fbit_q               <= 6'd0;
            ftx_sh_q             <= 39'd0;
            frx_sh_q             <= 32'd0;
            esub_q               <= 3'd0;
            ebit_q               <= 5'd0;
            etx_sh_q             <= 19'd0;
            erx_gen_sh_q         <= 16'd0;
            gap_cnt_q            <= 3'd0;
            de_done_gap_q        <= 1'b0;
            falcon_dbg_cs_no     <= 1'b1;
            falcon_dbg_sck_o     <= 1'b0;
            falcon_dbg_mosi_o    <= 1'b0;
            ec2_sens_spi_cs_no   <= 1'b1;
            ec2_sens_spi_sck_o   <= 1'b0;
            ec2_sens_spi_mosi_o  <= 1'b0;
            verdict_sync_pulse_o <= 1'b0;
            latched_status0_o    <= 32'h001E_0000;
            latched_rcf_q30_o    <= 32'h3EB9_F55A;
            quant_rcf_q15_o      <= 16'h7D73;
            quant_delta_e_q15_o  <= 16'h0100;
            ec2_evol_gen_id_o    <= 16'h0002;
        end else begin
            verdict_sync_pulse_o <= 1'b0;

            if (de_done_gap_q) begin
                if (gap_cnt_q == 3'd4) begin
                    ec2_sens_spi_cs_no <= 1'b1;
                    de_done_gap_q      <= 1'b0;
                    verdict_sync_pulse_o <= 1'b1;
                end else begin
                    gap_cnt_q <= gap_cnt_q + 3'd1;
                end
            end else begin
                case (state_q)
                    ST_IDLE: begin
                        falcon_dbg_cs_no   <= 1'b1;
                        falcon_dbg_sck_o   <= 1'b0;
                        ec2_sens_spi_cs_no <= 1'b1;
                        ec2_sens_spi_sck_o <= 1'b0;
                        if (pll_locked_i && (poll_trig_i || auto_trig_w)) begin
                            state_q           <= ST_F_STAT;
                            fsub_q            <= 2'd0;
                            fbit_q            <= 6'd0;
                            ftx_sh_q          <= {7'h10, 32'd0};
                            frx_sh_q          <= 32'd0;
                            falcon_dbg_cs_no  <= 1'b0;
                            falcon_dbg_mosi_o <= 1'b0;
                        end
                    end

                    ST_F_STAT, ST_F_RCF: begin
                        fsub_q <= fsub_q + 2'd1;
                        if (fsub_q == 2'd1) begin
                            falcon_dbg_sck_o <= 1'b1;
                            if (fbit_q >= 6'd8) begin
                                frx_sh_q <= {frx_sh_q[30:0], falcon_dbg_miso_i};
                            end
                        end else if (fsub_q == 2'd3) begin
                            falcon_dbg_sck_o <= 1'b0;
                            if (fbit_q == 6'd39) begin
                                falcon_dbg_cs_no <= 1'b1;
                                gap_cnt_q        <= 3'd0;
                                if (state_q == ST_F_STAT) begin
                                    latched_status0_o <= frx_sh_q;
                                    state_q           <= ST_F_GAP1;
                                end else begin
                                    latched_rcf_q30_o <= frx_sh_q;
                                    state_q           <= ST_F_GAP2;
                                end
                            end else begin
                                fbit_q            <= fbit_q + 6'd1;
                                ftx_sh_q          <= {ftx_sh_q[37:0], 1'b0};
                                falcon_dbg_mosi_o <= ftx_sh_q[38];
                            end
                        end
                    end

                    ST_F_GAP1: begin
                        if (gap_cnt_q == 3'd3) begin
                            state_q           <= ST_F_RCF;
                            fsub_q            <= 2'd0;
                            fbit_q            <= 6'd0;
                            ftx_sh_q          <= {7'h11, 32'd0};
                            frx_sh_q          <= 32'd0;
                            falcon_dbg_cs_no  <= 1'b0;
                            falcon_dbg_mosi_o <= 1'b0;
                        end else begin
                            gap_cnt_q <= gap_cnt_q + 3'd1;
                        end
                    end

                    ST_F_GAP2: begin
                        if (gap_cnt_q == 3'd3) begin
                            quant_rcf_q15_o     <= next_rcf_q15_w;
                            quant_delta_e_q15_o <= next_de_q15_w;
                            state_q             <= ST_E_RCF;
                            esub_q              <= 3'd0;
                            ebit_q              <= 5'd0;
                            etx_sh_q            <= {2'd0, ^next_rcf_q15_w, next_rcf_q15_w};
                            erx_gen_sh_q        <= 16'd0;
                            ec2_sens_spi_cs_no  <= 1'b0;
                            ec2_sens_spi_sck_o  <= 1'b0;
                            ec2_sens_spi_mosi_o <= 1'b0;
                        end else begin
                            gap_cnt_q <= gap_cnt_q + 3'd1;
                        end
                    end

                    ST_E_RCF, ST_E_DE: begin
                        esub_q <= esub_q + 3'd1;
                        if (esub_q == 3'd3) begin
                            ec2_sens_spi_sck_o <= 1'b1;
                            if (ebit_q < 5'd16) begin
                                erx_gen_sh_q[ebit_q[3:0]] <= ec2_sens_spi_miso_i;
                            end
                        end else if (esub_q == 3'd7) begin
                            ec2_sens_spi_sck_o <= 1'b0;
                            if (ebit_q == 5'd19) begin
                                gap_cnt_q <= 3'd0;
                                if (state_q == ST_E_RCF) begin
                                    ec2_evol_gen_id_o <= erx_gen_sh_q;
                                    state_q           <= ST_E_GAP1;
                                end else begin
                                    state_q       <= ST_IDLE;
                                    de_done_gap_q <= 1'b1;
                                end
                            end else begin
                                ebit_q              <= ebit_q + 5'd1;
                                etx_sh_q            <= {etx_sh_q[17:0], 1'b0};
                                ec2_sens_spi_mosi_o <= etx_sh_q[18];
                            end
                        end
                    end

                    ST_E_GAP1: begin
                        if (gap_cnt_q == 3'd4) begin
                            ec2_sens_spi_cs_no <= 1'b1;
                            gap_cnt_q          <= gap_cnt_q + 3'd1;
                        end else if (gap_cnt_q == 3'd7) begin
                            state_q             <= ST_E_DE;
                            esub_q              <= 3'd0;
                            ebit_q              <= 5'd0;
                            etx_sh_q            <= {2'd1, ^quant_delta_e_q15_o, quant_delta_e_q15_o};
                            ec2_sens_spi_cs_no  <= 1'b0;
                            ec2_sens_spi_sck_o  <= 1'b0;
                            ec2_sens_spi_mosi_o <= 1'b0;
                        end else begin
                            gap_cnt_q <= gap_cnt_q + 3'd1;
                        end
                    end

                    default: state_q <= ST_IDLE;
                endcase
            end
        end
    end

endmodule

`default_nettype wire
