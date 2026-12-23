// =============================================================================
// pqms_citybrain_pfad_b/rtl/ec2_falcon_coproc_bridge.sv
//
// PQMS Pfad B (REV-1.1, WERKSTATT-01 P2-1 & P2-2 Hardened) — 100.0 MHz
// Synthesizable Dual-SoC Co-Processor Bridge (`Chip EC2` <-> `FALCON V7.0.2`)
//
// Physical Carrier Host (`P2-2`):
//   - Resides on Carrier Supervisor CPLD `U3_BRIDGE_CPLD` (`Gate-38B` Dual-QFN64
//     Carrier PCB; monolithic SiP target `Gate-38C` `Chip EC3`).
//   - Eliminates Single-Point-of-Failure (`IEC 61800-5-2` / `ISO 13849-1 Cat.3`):
//     * `sto_ch_a_direct_en_o`: Direct PCB Wired-AND High-Side GaN rail
//       (`FALCON.ACT_EN_P && EC2.sto_rel_n && EC2.act_en[1] && ROBOT_STO_N`),
//       containing ZERO `U3_BRIDGE_CPLD` internal state!
//     * `sto_ch_b_superv_en_o`: Independent Low-Side GaN rail
//       (`!FALCON.ACT_EN_N && !EC2.act_en[0] && EC2.crit_unlock && bridge_health_ok_o
//         && ROBOT_STO_N`), so `U3` can ONLY veto (open `CH_B`), never authorize!
//
// Multi-Clock CDC & Orbital Derating (`P2-1`):
//   - `orbital_50m_derate_i = 0` (`EC2 @ 83.33 MHz` Typ): Sensor-SPI runs at
//     `/8 = 12.50 MHz` (`6.67x` EC2 clocks/bit; `656` bridge cycles = `6.56 us`).
//   - `orbital_50m_derate_i = 1` (`EC2 @ 50.00 MHz` `+125 C / 1.08 V` Orbital
//     Slow-Corner, or auto-selected on `FALCON` thermal gear derate `!= 2'b00`):
//     Sensor-SPI switches to `/16 = 6.25 MHz` (`8.00x` EC2 clocks/bit = `4.0`
//     EC2 clocks per `80 ns` SCK half-period, `2x` above 2-FF Nyquist; `984`
//     bridge cycles = `9.84 us`).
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

    input  wire         ext_veto_ni,
    input  wire         robot_sto_ni,
    input  wire         orbital_50m_derate_i,
    input  wire         auto_poll_en_i,
    input  wire         poll_trig_i,
    input  wire         stale_guard_en_i,
    input  wire  [31:0] host_delta_e_q30_i,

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

    output logic        ec2_sens_spi_cs_no,
    output logic        ec2_sens_spi_sck_o,
    output logic        ec2_sens_spi_mosi_o,
    input  wire         ec2_sens_spi_miso_i,
    input  wire   [1:0] ec2_act_en_i,
    input  wire         ec2_critical_unlock_i,
    input  wire         ec2_robot_sto_release_ni,
    input  wire         ec2_irq4_act_veto_i,

    output wire         bridge_health_ok_o,
    output wire         sto_ch_a_direct_en_o,
    output wire         sto_ch_b_superv_en_o,
    output wire         act_safe_p_o,
    output wire         act_safe_n_o,
    output wire         spi_6p25m_active_o,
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

    logic        slow_spi_lat_q;
    logic  [3:0] esub_q;
    logic  [4:0] ebit_q;
    logic [18:0] etx_sh_q;
    logic [15:0] erx_gen_sh_q;
    logic  [3:0] gap_cnt_q;
    logic        de_done_gap_q;

    wire use_slow_spi_req_w = orbital_50m_derate_i || (falcon_gear_stat_i != 2'b00);
    assign spi_6p25m_active_o = (state_q == ST_IDLE && !de_done_gap_q)
        ? use_slow_spi_req_w
        : slow_spi_lat_q;

    wire [3:0] esub_rise_w = slow_spi_lat_q ? 4'd7  : 4'd3;
    wire [3:0] esub_fall_w = slow_spi_lat_q ? 4'd15 : 4'd7;
    wire [3:0] egap_cs_w   = slow_spi_lat_q ? 4'd8  : 4'd4;
    wire [3:0] egap_end_w  = slow_spi_lat_q ? 4'd15 : 4'd7;

    logic epoch_ack_d_q;
    logic ospi_irq_n_d_q;
    wire  auto_trig_w = auto_poll_en_i && (
        (falcon_epoch_ack_i && (!epoch_ack_d_q)) ||
        ((!falcon_ospi_irq_ni) && ospi_irq_n_d_q)
    );

    logic        hb_prev_q;
    logic [15:0] hb_age_q;
    assign tai_hb_timeout_o = (hb_age_q >= HB_WATCHDOG_MAX);

    logic [23:0] stale_age_q;
    logic        ever_synced_q;
    assign spi_link_stale_o = stale_guard_en_i && (
        (!ever_synced_q) || (stale_age_q >= STALE_EPOCH_MAX)
    );

    assign falcon_veto_no = ext_veto_ni && robot_sto_ni && (!ec2_irq4_act_veto_i);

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

    wire [15:0] raw_rcf_floor_q15_w = (|latched_rcf_q30_o[31:30])
        ? 16'h7FFF
        : {1'b0, latched_rcf_q30_o[29:15]};

    wire [15:0] next_rcf_q15_w = (falcon_hw_fault_w || (!status0_clean_w))
        ? 16'h0000
        : raw_rcf_floor_q15_w;

    wire        de_has_frac_w     = |host_delta_e_q30_i[14:0];
    wire [16:0] de_ceil_wide_w    = {1'b0, host_delta_e_q30_i[29:15]} + {16'd0, de_has_frac_w};
    wire        de_overflow_w     = (|host_delta_e_q30_i[31:30]) || de_ceil_wide_w[16] || de_ceil_wide_w[15];
    wire [15:0] raw_de_ceil_q15_w = de_overflow_w ? 16'h7FFF : {1'b0, de_ceil_wide_w[14:0]};
    wire [15:0] next_de_q15_w     = (falcon_hw_fault_w || (!status0_clean_w))
        ? 16'h7FFF
        : raw_de_ceil_q15_w;

    assign bridge_health_ok_o = rst_n
                             && pll_locked_i
                             && (!falcon_hw_fault_w)
                             && (!ec2_irq4_act_veto_i)
                             && (!spi_link_stale_o);

    assign sto_ch_a_direct_en_o = falcon_act_en_p_i
                               && ec2_robot_sto_release_ni
                               && ec2_act_en_i[1]
                               && robot_sto_ni
                               && ext_veto_ni;

    assign sto_ch_b_superv_en_o = (!falcon_act_en_n_i)
                               && (!ec2_act_en_i[0])
                               && ec2_critical_unlock_i
                               && bridge_health_ok_o
                               && robot_sto_ni
                               && ext_veto_ni;

    wire dual_act_safe_w = sto_ch_a_direct_en_o && sto_ch_b_superv_en_o;

    assign act_safe_p_o  = dual_act_safe_w;
    assign act_safe_n_o  = ~sto_ch_b_superv_en_o;
    assign bridge_busy_o = (state_q != ST_IDLE) || de_done_gap_q;

    wire falcon_diff_rail_ok_w = falcon_act_en_p_i && (!falcon_act_en_n_i);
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

    always_ff @(posedge clk_100m or negedge rst_n) begin
        if (!rst_n) begin
            hb_prev_q      <= 1'b0;
            hb_age_q       <= 16'd0;
            stale_age_q    <= 24'd0;
            ever_synced_q  <= 1'b0;
            epoch_ack_d_q  <= 1'b0;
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

    always_ff @(posedge clk_100m or negedge rst_n) begin
        if (!rst_n) begin
            state_q              <= ST_IDLE;
            fsub_q               <= 2'd0;
            fbit_q               <= 6'd0;
            ftx_sh_q             <= 39'd0;
            frx_sh_q             <= 32'd0;
            slow_spi_lat_q       <= 1'b0;
            esub_q               <= 4'd0;
            ebit_q               <= 5'd0;
            etx_sh_q             <= 19'd0;
            erx_gen_sh_q         <= 16'd0;
            gap_cnt_q            <= 4'd0;
            de_done_gap_q        <= 1'b0;
            falcon_dbg_cs_no     <= 1'b1;
            falcon_dbg_sck_o     <= 1'b0;
            falcon_dbg_mosi_o    <= 1'b0;
            ec2_sens_spi_cs_no   <= 1'b1;
            ec2_sens_spi_sck_o   <= 1'b0;
            ec2_sens_spi_mosi_o  <= 1'b0;
            verdict_sync_pulse_o <= 1'b0;
            latched_status0_o    <= 32'h0016_0000;
            latched_rcf_q30_o    <= 32'h3EB9_F55A;
            quant_rcf_q15_o      <= 16'h7D73;
            quant_delta_e_q15_o  <= 16'h0100;
            ec2_evol_gen_id_o    <= 16'h0002;
        end else begin
            verdict_sync_pulse_o <= 1'b0;

            if (de_done_gap_q) begin
                if (gap_cnt_q == egap_cs_w) begin
                    ec2_sens_spi_cs_no   <= 1'b1;
                    de_done_gap_q        <= 1'b0;
                    verdict_sync_pulse_o <= 1'b1;
                end else begin
                    gap_cnt_q <= gap_cnt_q + 4'd1;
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
                            slow_spi_lat_q    <= use_slow_spi_req_w;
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
                                gap_cnt_q        <= 4'd0;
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
                        if (gap_cnt_q == 4'd3) begin
                            state_q           <= ST_F_RCF;
                            fsub_q            <= 2'd0;
                            fbit_q            <= 6'd0;
                            ftx_sh_q          <= {7'h11, 32'd0};
                            frx_sh_q          <= 32'd0;
                            falcon_dbg_cs_no  <= 1'b0;
                            falcon_dbg_mosi_o <= 1'b0;
                        end else begin
                            gap_cnt_q <= gap_cnt_q + 4'd1;
                        end
                    end

                    ST_F_GAP2: begin
                        if (gap_cnt_q == 4'd3) begin
                            quant_rcf_q15_o     <= next_rcf_q15_w;
                            quant_delta_e_q15_o <= next_de_q15_w;
                            state_q             <= ST_E_RCF;
                            esub_q              <= 4'd0;
                            ebit_q              <= 5'd0;
                            etx_sh_q            <= {2'd0, ^next_rcf_q15_w, next_rcf_q15_w};
                            erx_gen_sh_q        <= 16'd0;
                            ec2_sens_spi_cs_no  <= 1'b0;
                            ec2_sens_spi_sck_o  <= 1'b0;
                            ec2_sens_spi_mosi_o <= 1'b0;
                        end else begin
                            gap_cnt_q <= gap_cnt_q + 4'd1;
                        end
                    end

                    ST_E_RCF, ST_E_DE: begin
                        if (esub_q == esub_rise_w) begin
                            esub_q             <= esub_q + 4'd1;
                            ec2_sens_spi_sck_o <= 1'b1;
                            if (ebit_q < 5'd16) begin
                                erx_gen_sh_q[ebit_q[3:0]] <= ec2_sens_spi_miso_i;
                            end
                        end else if (esub_q == esub_fall_w) begin
                            esub_q             <= 4'd0;
                            ec2_sens_spi_sck_o <= 1'b0;
                            if (ebit_q == 5'd19) begin
                                gap_cnt_q <= 4'd0;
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
                        end else begin
                            esub_q <= esub_q + 4'd1;
                        end
                    end

                    ST_E_GAP1: begin
                        if (gap_cnt_q == egap_cs_w) begin
                            ec2_sens_spi_cs_no <= 1'b1;
                            gap_cnt_q          <= gap_cnt_q + 4'd1;
                        end else if (gap_cnt_q == egap_end_w) begin
                            state_q             <= ST_E_DE;
                            esub_q              <= 4'd0;
                            ebit_q              <= 5'd0;
                            etx_sh_q            <= {2'd1, ^quant_delta_e_q15_o, quant_delta_e_q15_o};
                            ec2_sens_spi_cs_no  <= 1'b0;
                            ec2_sens_spi_sck_o  <= 1'b0;
                            ec2_sens_spi_mosi_o <= 1'b0;
                        end else begin
                            gap_cnt_q <= gap_cnt_q + 4'd1;
                        end
                    end

                    default: state_q <= ST_IDLE;
                endcase
            end
        end
    end

endmodule

`default_nettype wire
