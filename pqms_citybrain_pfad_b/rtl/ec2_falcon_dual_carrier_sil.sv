// =============================================================================
// pqms_citybrain_pfad_b/rtl/ec2_falcon_dual_carrier_sil.sv
//
// Pin-Exact Dual-SoC Carrier Wrapper Coupling:
//   - `ec2_falcon_coproc_bridge.sv` (40-bit FALCON DBG_SPI -> Q2.30-to-UQ1.15
//     Floor/Ceil Quantizer -> 20-bit Sensor-SPI + 0-Cycle ACT_SAFE Voter)
//   - Unmodified `Chip EC2` (`qmk_evol_soc_v2_mpw_padframe.sv`, full 5-SRAM
//     RV32IMA + Sv32 + 3-Bit STAGE6-BOOT-01 + EVOL-GATE-01 + ACPA + ROBOT-GATE-01)
//   - Bit-Exact `FALCON V7.0.2` 40-bit `DBG_SPI` Pin Responder driven directly
//     by real compiled `libfalcon_mtsc12_sil.so` hardware verdicts!
// =============================================================================

`default_nettype none
`timescale 1ns / 1ps

module ec2_falcon_dual_carrier_sil (
    input  wire         clk_100m,
    input  wire         rst_n,
    input  wire         pll_locked_i,
    input  wire         ext_veto_ni,
    input  wire         robot_sto_ni,
    input  wire   [2:0] ec2_hw_trng_perm_i,

    // Real FALCON V7.0.2 QFN-64 Verdicts & Safety Island Pins (from libfalcon_mtsc12_sil.so)
    input  wire  [31:0] falcon_live_status0_i,
    input  wire  [31:0] falcon_live_rcf_q30_i,
    input  wire  [31:0] host_delta_e_q30_i,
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

    // Optional Direct Host Sensor-SPI Plant Injection (e.g. Motor Temp STO test on Reg 3)
    input  wire         plant_spi_override_i,
    input  wire         plant_spi_cs_ni,
    input  wire         plant_spi_sck_i,
    input  wire         plant_spi_mosi_i,

    // Observable Dual-Die Safety & Telemetry Outputs
    output wire         act_safe_p_o,
    output wire         act_safe_n_o,
    output wire         falcon_veto_no,
    output wire         verdict_sync_pulse_o,
    output wire  [15:0] quant_rcf_q15_o,
    output wire  [15:0] quant_delta_e_q15_o,
    output wire  [15:0] bridge_ec2_evol_gen_id_o,
    output wire   [1:0] ec2_pad_act_en_o,
    output wire         ec2_pad_critical_unlock_o,
    output wire         ec2_pad_robot_sto_release_no,
    output wire         ec2_pad_epistemic_freedom_o,
    output wire   [3:0] ec2_pad_ram_bank_pwr_en_o,
    output wire         tai_hb_timeout_o,
    output wire   [7:0] fault_mask_o
);

    // FALCON 40-bit DBG_SPI Wire Net
    wire        f_dbg_cs_nw;
    wire        f_dbg_sck_w;
    wire        f_dbg_mosi_w;
    logic       f_dbg_miso_q;

    logic  [5:0] f_cnt_q;
    logic [5:0] f_rx_q;
    logic [31:0] f_tx_q;
    wire   [6:0] f_addr_w = {f_rx_q[5:0], f_dbg_mosi_w};
    wire  [31:0] f_mux_w  = (f_addr_w == 7'h11) ? falcon_live_rcf_q30_i : falcon_live_status0_i;

    always_ff @(posedge f_dbg_sck_w or negedge rst_n) begin
        if (!rst_n) begin
            f_cnt_q <= 6'd0;
            f_rx_q  <= 6'd0;
            f_tx_q  <= 32'd0;
        end else if (!f_dbg_cs_nw) begin
            f_rx_q <= {f_rx_q[4:0], f_dbg_mosi_w};
            if (f_cnt_q == 6'd7) begin
                f_tx_q  <= f_mux_w;
                f_cnt_q <= f_cnt_q + 6'd1;
            end else if (f_cnt_q == 6'd39) begin
                f_cnt_q <= 6'd0;
            end else begin
                f_cnt_q <= f_cnt_q + 6'd1;
                if (f_cnt_q > 6'd7) begin
                    f_tx_q <= {f_tx_q[30:0], 1'b0};
                end
            end
        end else begin
            f_cnt_q <= 6'd0;
        end
    end

    always_ff @(negedge f_dbg_sck_w or negedge rst_n) begin
        if (!rst_n) begin
            f_dbg_miso_q <= 1'b0;
        end else if (f_dbg_cs_nw) begin
            f_dbg_miso_q <= 1'b0;
        end else begin
            f_dbg_miso_q <= f_tx_q[31];
        end
    end

    // EC2 20-bit Sensor-SPI Wire Net (Bridge Master or Optional Plant Sensor Override)
    wire br_ec2_cs_nw;
    wire br_ec2_sck_w;
    wire br_ec2_mosi_w;
    wire ec2_miso_w;

    wire mux_ec2_cs_nw  = plant_spi_override_i ? plant_spi_cs_ni  : br_ec2_cs_nw;
    wire mux_ec2_sck_w  = plant_spi_override_i ? plant_spi_sck_i  : br_ec2_sck_w;
    wire mux_ec2_mosi_w = plant_spi_override_i ? plant_spi_mosi_i : br_ec2_mosi_w;

    wire       ec2_uart_tx_unused_w;
    wire       ec2_pol_byp_unused_nw;
    wire       ec2_grip_rel_unused_nw;
    wire       ec2_irq3_unused_w;
    wire       ec2_irq4_veto_w;
    wire [5:0] ec2_diag_unused_w;
    wire       br_busy_unused_w;
    wire [31:0] br_stat0_unused_w;
    wire [31:0] br_rcf30_unused_w;
    wire       br_stale_unused_w;
    wire       br_hlth_unused_w;
    wire       br_cha_unused_w;
    wire       br_chb_unused_w;
    wire       br_6p25_unused_w;

    ec2_falcon_coproc_bridge #(
        .HB_WATCHDOG_MAX (16'd64),
        .STALE_EPOCH_MAX (24'd500000)
    ) u_bridge (
        .clk_100m                 (clk_100m),
        .rst_n                    (rst_n),
        .pll_locked_i             (pll_locked_i),
        .ext_veto_ni              (ext_veto_ni),
        .robot_sto_ni             (robot_sto_ni),
        .orbital_50m_derate_i     (1'b0),
        .auto_poll_en_i           (1'b1),
        .poll_trig_i              (1'b0),
        .stale_guard_en_i         (1'b0),
        .host_delta_e_q30_i       (host_delta_e_q30_i),
        .falcon_dbg_cs_no         (f_dbg_cs_nw),
        .falcon_dbg_sck_o         (f_dbg_sck_w),
        .falcon_dbg_mosi_o        (f_dbg_mosi_w),
        .falcon_dbg_miso_i        (f_dbg_miso_q),
        .falcon_epoch_ack_i       (falcon_epoch_ack_i),
        .falcon_ospi_irq_ni       (falcon_ospi_irq_ni),
        .falcon_act_en_p_i        (falcon_act_en_p_i),
        .falcon_act_en_n_i        (falcon_act_en_n_i),
        .falcon_tai_heartbeat_i   (falcon_tai_heartbeat_i),
        .falcon_kat_pass_i        (falcon_kat_pass_i),
        .falcon_dmr_fault_i       (falcon_dmr_fault_i),
        .falcon_costbound_trip_i  (falcon_costbound_trip_i),
        .falcon_tile_fault_i      (falcon_tile_fault_i),
        .falcon_gear_stat_i       (falcon_gear_stat_i),
        .falcon_veto_no           (falcon_veto_no),
        .ec2_sens_spi_cs_no       (br_ec2_cs_nw),
        .ec2_sens_spi_sck_o       (br_ec2_sck_w),
        .ec2_sens_spi_mosi_o      (br_ec2_mosi_w),
        .ec2_sens_spi_miso_i      (ec2_miso_w),
        .ec2_act_en_i             (ec2_pad_act_en_o),
        .ec2_critical_unlock_i    (ec2_pad_critical_unlock_o),
        .ec2_robot_sto_release_ni (ec2_pad_robot_sto_release_no),
        .ec2_irq4_act_veto_i      (ec2_irq4_veto_w),
        .bridge_health_ok_o       (br_hlth_unused_w),
        .sto_ch_a_direct_en_o     (br_cha_unused_w),
        .sto_ch_b_superv_en_o     (br_chb_unused_w),
        .act_safe_p_o             (act_safe_p_o),
        .spi_6p25m_active_o       (br_6p25_unused_w),
        .act_safe_n_o             (act_safe_n_o),
        .bridge_busy_o            (br_busy_unused_w),
        .verdict_sync_pulse_o     (verdict_sync_pulse_o),
        .latched_status0_o        (br_stat0_unused_w),
        .latched_rcf_q30_o        (br_rcf30_unused_w),
        .quant_rcf_q15_o          (quant_rcf_q15_o),
        .quant_delta_e_q15_o      (quant_delta_e_q15_o),
        .ec2_evol_gen_id_o        (bridge_ec2_evol_gen_id_o),
        .tai_hb_timeout_o         (tai_hb_timeout_o),
        .spi_link_stale_o         (br_stale_unused_w),
        .fault_mask_o             (fault_mask_o)
    );

    qmk_evol_soc_v2_mpw_padframe u_chip_ec2_qfn64 (
        .pad_clk_100m_i             (clk_100m),
        .pad_rst_ni                 (rst_n),
        .pad_pll_locked_i           (pll_locked_i),
        .pad_hw_trng_perm_i         (ec2_hw_trng_perm_i),
        .pad_ext_dma_active_i       (1'b0),
        .pad_cme_uncorr_ecc_i       (4'b0000),
        .pad_cme_sel_overcurr_i     (4'b0000),
        .pad_sens_spi_sck_i         (mux_ec2_sck_w),
        .pad_sens_spi_cs_ni         (mux_ec2_cs_nw),
        .pad_sens_spi_mosi_i        (mux_ec2_mosi_w),
        .pad_sens_spi_miso_o        (ec2_miso_w),
        .pad_servo_tick_i           (1'b0),
        .pad_sole_tick_i            (1'b0),
        .pad_uart0_rx_i             (1'b1),
        .pad_uart0_tx_o             (ec2_uart_tx_unused_w),
        .pad_ram_bank_pwr_en_o      (ec2_pad_ram_bank_pwr_en_o),
        .pad_act_en_ec2_o           (ec2_pad_act_en_o),
        .pad_critical_unlock_o      (ec2_pad_critical_unlock_o),
        .pad_robot_sto_release_no   (ec2_pad_robot_sto_release_no),
        .pad_robot_policy_bypass_no (ec2_pol_byp_unused_nw),
        .pad_robot_gripper_rel_no   (ec2_grip_rel_unused_nw),
        .pad_epistemic_freedom_o    (ec2_pad_epistemic_freedom_o),
        .pad_irq3_drift_rollback_o  (ec2_irq3_unused_w),
        .pad_irq4_act_veto_o        (ec2_irq4_veto_w),
        .pad_diag_mux_sel_i         (2'b00),
        .pad_diag_bus_o             (ec2_diag_unused_w)
    );

    wire _unused_ok = &{
        1'b0,
        ec2_uart_tx_unused_w,
        ec2_pol_byp_unused_nw,
        ec2_grip_rel_unused_nw,
        ec2_irq3_unused_w,
        ec2_diag_unused_w,
        br_busy_unused_w,
        br_stat0_unused_w,
        br_rcf30_unused_w,
        br_stale_unused_w,
        br_hlth_unused_w,
        br_cha_unused_w,
        br_chb_unused_w,
        br_6p25_unused_w
    };

endmodule

`default_nettype wire
