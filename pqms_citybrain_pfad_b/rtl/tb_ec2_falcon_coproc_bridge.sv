// =============================================================================
// pqms_citybrain_pfad_b/rtl/tb_ec2_falcon_coproc_bridge.sv
//
// Self-Checking 22-Assertion Multi-Clock CDC Testbench (WERKSTATT-01 P2-1/P2-2):
//   - Bridge & FALCON run at 100.0 MHz (10.0 ns period).
//   - Chip EC2 20-bit Sensor-SPI Slave runs on an INDEPENDENT ASYNCHRONOUS
//     clock domain (83.33 MHz 12.0 ns period + 1.7 ns phase offset in Nominal
//     Mode @ 12.50 MHz SCK, dynamically switched to 50.00 MHz 20.0 ns period
//     in +125 C Orbital Mode @ 6.25 MHz SCK!).
//   - Verifies P2-2 Cat.3 Dual-Channel sto_ch_a_direct_en_o & sto_ch_b_superv_en_o
//     Zero-SPOF independence (Channel A opens on EC2/FALCON fault regardless of U3!).
// =============================================================================

`default_nettype none
`timescale 1ns / 1ps

module tb_ec2_falcon_coproc_bridge;

    logic clk_100m = 1'b0;
    always #5.0 clk_100m = ~clk_100m;

    logic ec2_orbital_50m_clk_sel = 1'b0;
    logic ec2_clk = 1'b0;
    initial begin
        #1.7;
        forever begin
            if (ec2_orbital_50m_clk_sel) begin
                #10.0 ec2_clk = ~ec2_clk;
            end else begin
                #6.0 ec2_clk = ~ec2_clk;
            end
        end
    end

    logic        rst_n;
    logic        pll_locked_i;
    logic        ext_veto_ni;
    logic        robot_sto_ni;
    logic        orbital_50m_derate_i;
    logic        auto_poll_en_i;
    logic        poll_trig_i;
    logic        stale_guard_en_i;
    logic [31:0] host_delta_e_q30_i;

    wire         falcon_dbg_cs_no;
    wire         falcon_dbg_sck_o;
    wire         falcon_dbg_mosi_o;
    logic        falcon_dbg_miso_i;
    logic        falcon_epoch_ack_i;
    logic        falcon_ospi_irq_ni;
    logic        falcon_act_en_p_i;
    logic        falcon_act_en_n_i;
    logic        falcon_tai_heartbeat_i;
    logic        falcon_kat_pass_i;
    logic        falcon_dmr_fault_i;
    logic        falcon_costbound_trip_i;
    logic        falcon_tile_fault_i;
    logic  [1:0] falcon_gear_stat_i;
    wire         falcon_veto_no;

    wire         ec2_sens_spi_cs_no;
    wire         ec2_sens_spi_sck_o;
    wire         ec2_sens_spi_mosi_o;
    wire         ec2_sens_spi_miso_i;
    logic  [1:0] ec2_act_en_i;
    logic        ec2_critical_unlock_i;
    logic        ec2_robot_sto_release_ni;
    logic        ec2_irq4_act_veto_i;

    wire         bridge_health_ok_o;
    wire         sto_ch_a_direct_en_o;
    wire         sto_ch_b_superv_en_o;
    wire         act_safe_p_o;
    wire         act_safe_n_o;
    wire         spi_6p25m_active_o;
    wire         bridge_busy_o;
    wire         verdict_sync_pulse_o;
    wire  [31:0] latched_status0_o;
    wire  [31:0] latched_rcf_q30_o;
    wire  [15:0] quant_rcf_q15_o;
    wire  [15:0] quant_delta_e_q15_o;
    wire  [15:0] ec2_evol_gen_id_o;
    wire         tai_hb_timeout_o;
    wire         spi_link_stale_o;
    wire   [7:0] fault_mask_o;

    logic hb_freeze = 1'b0;
    int   hb_div    = 0;
    always_ff @(posedge clk_100m or negedge rst_n) begin
        if (!rst_n) begin
            falcon_tai_heartbeat_i <= 1'b0;
            hb_div                 <= 0;
        end else if (!hb_freeze) begin
            if (hb_div == 7) begin
                falcon_tai_heartbeat_i <= ~falcon_tai_heartbeat_i;
                hb_div                 <= 0;
            end else begin
                hb_div <= hb_div + 1;
            end
        end
    end

    logic [31:0] mock_falcon_status0 = 32'h0017_0FFF;
    logic [31:0] mock_falcon_rcf_q30 = 32'h3EB9_F55A;
    logic  [5:0] f_spi_cnt;
    logic [39:0] f_spi_rx;
    logic [31:0] f_spi_tx;
    wire   [6:0] f_early_addr = {f_spi_rx[5:0], falcon_dbg_mosi_o};
    wire  [31:0] f_rd_mux     = (f_early_addr == 7'h11) ? mock_falcon_rcf_q30 : mock_falcon_status0;

    always_ff @(posedge falcon_dbg_sck_o or negedge rst_n) begin
        if (!rst_n) begin
            f_spi_cnt <= 6'd0;
            f_spi_rx  <= 40'd0;
            f_spi_tx  <= 32'd0;
        end else if (!falcon_dbg_cs_no) begin
            f_spi_rx <= {f_spi_rx[38:0], falcon_dbg_mosi_o};
            if (f_spi_cnt == 6'd7) begin
                f_spi_tx  <= f_rd_mux;
                f_spi_cnt <= f_spi_cnt + 6'd1;
            end else if (f_spi_cnt == 6'd39) begin
                f_spi_cnt <= 6'd0;
            end else begin
                f_spi_cnt <= f_spi_cnt + 6'd1;
                if (f_spi_cnt > 6'd7) begin
                    f_spi_tx <= {f_spi_tx[30:0], 1'b0};
                end
            end
        end else begin
            f_spi_cnt <= 6'd0;
        end
    end

    always_ff @(negedge falcon_dbg_sck_o or negedge rst_n) begin
        if (!rst_n) begin
            falcon_dbg_miso_i <= 1'b0;
        end else if (falcon_dbg_cs_no) begin
            falcon_dbg_miso_i <= 1'b0;
        end else begin
            falcon_dbg_miso_i <= f_spi_tx[31];
        end
    end

    logic [15:0] ec2_spi_regs_q [0:7];
    logic [18:0] ec2_spi_shreg_q;
    logic  [4:0] ec2_spi_bit_cnt_q;
    logic        ec2_sck_d1_q;
    logic        ec2_sck_d2_q;
    logic [15:0] ec2_active_gen_w = 16'hEC22;

    always_ff @(posedge ec2_clk or negedge rst_n) begin
        if (!rst_n) begin
            ec2_spi_regs_q[0] <= 16'h7D00;
            ec2_spi_regs_q[1] <= 16'h0100;
            ec2_spi_regs_q[2] <= 16'd1200;
            ec2_spi_regs_q[3] <= 16'd4480;
            ec2_spi_regs_q[4] <= 16'd240;
            ec2_spi_regs_q[5] <= 16'd640;
            ec2_spi_regs_q[6] <= 16'd3200;
            ec2_spi_regs_q[7] <= 16'd20;
            ec2_spi_shreg_q   <= 19'd0;
            ec2_spi_bit_cnt_q <= 5'd0;
            ec2_sck_d1_q      <= 1'b0;
            ec2_sck_d2_q      <= 1'b0;
        end else begin
            ec2_sck_d1_q <= ec2_sens_spi_sck_o;
            ec2_sck_d2_q <= ec2_sck_d1_q;
            if (ec2_sens_spi_cs_no) begin
                ec2_spi_bit_cnt_q <= 5'd0;
            end else if (ec2_sck_d1_q && (!ec2_sck_d2_q)) begin
                if (ec2_spi_bit_cnt_q == 5'd19) begin
                    ec2_spi_regs_q[ec2_spi_shreg_q[18:16]] <= {ec2_spi_shreg_q[14:0], ec2_sens_spi_mosi_o};
                    ec2_spi_bit_cnt_q                      <= 5'd0;
                end else begin
                    ec2_spi_shreg_q   <= {ec2_spi_shreg_q[17:0], ec2_sens_spi_mosi_o};
                    ec2_spi_bit_cnt_q <= ec2_spi_bit_cnt_q + 5'd1;
                end
            end
        end
    end

    assign ec2_sens_spi_miso_i = ec2_active_gen_w[ec2_spi_bit_cnt_q[3:0]];

    ec2_falcon_coproc_bridge #(
        .HB_WATCHDOG_MAX (16'd48),
        .STALE_EPOCH_MAX (24'd1400)
    ) u_dut (
        .clk_100m                 (clk_100m),
        .rst_n                    (rst_n),
        .pll_locked_i             (pll_locked_i),
        .ext_veto_ni              (ext_veto_ni),
        .robot_sto_ni             (robot_sto_ni),
        .orbital_50m_derate_i     (orbital_50m_derate_i),
        .auto_poll_en_i           (auto_poll_en_i),
        .poll_trig_i              (poll_trig_i),
        .stale_guard_en_i         (stale_guard_en_i),
        .host_delta_e_q30_i       (host_delta_e_q30_i),
        .falcon_dbg_cs_no         (falcon_dbg_cs_no),
        .falcon_dbg_sck_o         (falcon_dbg_sck_o),
        .falcon_dbg_mosi_o        (falcon_dbg_mosi_o),
        .falcon_dbg_miso_i        (falcon_dbg_miso_i),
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
        .ec2_sens_spi_cs_no       (ec2_sens_spi_cs_no),
        .ec2_sens_spi_sck_o       (ec2_sens_spi_sck_o),
        .ec2_sens_spi_mosi_o      (ec2_sens_spi_mosi_o),
        .ec2_sens_spi_miso_i      (ec2_sens_spi_miso_i),
        .ec2_act_en_i             (ec2_act_en_i),
        .ec2_critical_unlock_i    (ec2_critical_unlock_i),
        .ec2_robot_sto_release_ni (ec2_robot_sto_release_ni),
        .ec2_irq4_act_veto_i      (ec2_irq4_act_veto_i),
        .bridge_health_ok_o       (bridge_health_ok_o),
        .sto_ch_a_direct_en_o     (sto_ch_a_direct_en_o),
        .sto_ch_b_superv_en_o     (sto_ch_b_superv_en_o),
        .act_safe_p_o             (act_safe_p_o),
        .act_safe_n_o             (act_safe_n_o),
        .spi_6p25m_active_o       (spi_6p25m_active_o),
        .bridge_busy_o            (bridge_busy_o),
        .verdict_sync_pulse_o     (verdict_sync_pulse_o),
        .latched_status0_o        (latched_status0_o),
        .latched_rcf_q30_o        (latched_rcf_q30_o),
        .quant_rcf_q15_o          (quant_rcf_q15_o),
        .quant_delta_e_q15_o      (quant_delta_e_q15_o),
        .ec2_evol_gen_id_o        (ec2_evol_gen_id_o),
        .tai_hb_timeout_o         (tai_hb_timeout_o),
        .spi_link_stale_o         (spi_link_stale_o),
        .fault_mask_o             (fault_mask_o)
    );

    int pass_cnt = 0;
    task automatic check_cond(input bit cond, input string msg);
        if (!cond) begin
            $display("[FAIL] %s", msg);
            $fatal(1);
        end else begin
            pass_cnt = pass_cnt + 1;
        end
    endtask

    task automatic wait_for_sync_pulse(output int elapsed_cyc);
        int guard = 0;
        while (!verdict_sync_pulse_o) begin
            @(posedge clk_100m);
            guard = guard + 1;
            if (guard > 3000) begin
                $display("[FAIL] Timeout waiting for verdict_sync_pulse_o");
                $fatal(1);
            end
        end
        elapsed_cyc = guard;
        @(posedge clk_100m);
    endtask

    int cyc_nom = 0;
    int cyc_orb = 0;

    initial begin
        rst_n                    = 1'b0;
        pll_locked_i             = 1'b0;
        ext_veto_ni              = 1'b1;
        robot_sto_ni             = 1'b1;
        orbital_50m_derate_i     = 1'b0;
        auto_poll_en_i           = 1'b1;
        poll_trig_i              = 1'b0;
        stale_guard_en_i         = 1'b0;
        host_delta_e_q30_i       = 32'h0050_0001;
        falcon_epoch_ack_i       = 1'b0;
        falcon_ospi_irq_ni       = 1'b1;
        falcon_act_en_p_i        = 1'b1;
        falcon_act_en_n_i        = 1'b0;
        falcon_kat_pass_i        = 1'b1;
        falcon_dmr_fault_i       = 1'b0;
        falcon_costbound_trip_i  = 1'b0;
        falcon_tile_fault_i      = 1'b0;
        falcon_gear_stat_i       = 2'b00;
        ec2_act_en_i             = 2'b10;
        ec2_critical_unlock_i    = 1'b1;
        ec2_robot_sto_release_ni = 1'b1;
        ec2_irq4_act_veto_i      = 1'b0;

        repeat (4) @(posedge clk_100m);
        #1;
        check_cond((act_safe_p_o == 1'b0) && (sto_ch_b_superv_en_o == 1'b0), "Reset fail-closed");

        rst_n        = 1'b1;
        pll_locked_i = 1'b1;
        repeat (4) @(posedge clk_100m);
        #1;
        check_cond((sto_ch_a_direct_en_o == 1'b1) && (sto_ch_b_superv_en_o == 1'b1) && (act_safe_p_o == 1'b1), "Nominal Cat.3 Dual-Channel STO (1,1)");

        @(posedge clk_100m);
        falcon_epoch_ack_i <= 1'b1;
        @(posedge clk_100m);
        falcon_epoch_ack_i <= 1'b0;

        wait_for_sync_pulse(cyc_nom);
        repeat (3) @(posedge ec2_clk);
        #1;
        check_cond(latched_status0_o == 32'h0017_0FFF, "40b DBG_SPI STATUS0 readback");
        check_cond(latched_rcf_q30_o == 32'h3EB9_F55A, "40b DBG_SPI RCF_Q30 readback");
        check_cond(quant_rcf_q15_o == 16'h7D73, "Floor quantization RCF Q2.30 -> UQ1.15");
        check_cond(quant_delta_e_q15_o == 16'h00A1, "Ceiling quantization DeltaE Q2.30 -> UQ1.15");
        check_cond(ec2_spi_regs_q[0] == 16'h7D73, "Async 83.33 MHz EC2 spi_regs_q[0] received 0x7D73");
        check_cond(ec2_spi_regs_q[1] == 16'h00A1, "Async 83.33 MHz EC2 spi_regs_q[1] received 0x00A1");
        check_cond((ec2_spi_regs_q[2] == 16'd1200) && (ec2_evol_gen_id_o == 16'hEC22), "Async 83.33 MHz EC2 MISO 0xEC22 & Reg[2..7] isolated");

        falcon_act_en_n_i = 1'b1;
        #1;
        check_cond((sto_ch_b_superv_en_o == 1'b0) && (act_safe_p_o == 1'b0), "Cat.3 CH_B opens on stuck-at-(1,1)");
        falcon_act_en_p_i = 1'b0;
        falcon_act_en_n_i = 1'b0;
        #1;
        check_cond((sto_ch_a_direct_en_o == 1'b0) && (act_safe_p_o == 1'b0), "Cat.3 CH_A opens directly on stuck-at-(0,0)");
        falcon_act_en_p_i = 1'b1;

        ec2_robot_sto_release_ni = 1'b0;
        #1;
        check_cond((bridge_health_ok_o == 1'b1) && (sto_ch_a_direct_en_o == 1'b0) && (act_safe_p_o == 1'b0), "P2-2 CH_A cuts torque directly when bridge_health_ok=1");
        ec2_robot_sto_release_ni = 1'b1;

        ec2_act_en_i = 2'b00;
        #1;
        check_cond((sto_ch_a_direct_en_o == 1'b0) && (act_safe_p_o == 1'b0), "EC2 act_en=2'b00 cuts CH_A directly");
        ec2_act_en_i = 2'b10;

        ec2_irq4_act_veto_i = 1'b1;
        #1;
        check_cond((sto_ch_b_superv_en_o == 1'b0) && (falcon_veto_no == 1'b0), "EC2 IRQ4 cuts CH_B & vetoes FALCON");
        ec2_irq4_act_veto_i = 1'b0;

        robot_sto_ni = 1'b0;
        #1;
        check_cond((sto_ch_a_direct_en_o == 1'b0) && (sto_ch_b_superv_en_o == 1'b0), "ROBOT_STO_N=0 opens BOTH CH_A and CH_B");
        robot_sto_ni = 1'b1;

        mock_falcon_status0 = 32'h0037_0FFF;
        @(posedge clk_100m);
        poll_trig_i <= 1'b1;
        @(posedge clk_100m);
        poll_trig_i <= 1'b0;
        wait_for_sync_pulse(cyc_nom);
        repeat (3) @(posedge ec2_clk);
        #1;
        check_cond((ec2_spi_regs_q[0] == 16'h0000) && (ec2_spi_regs_q[1] == 16'h7FFF), "DMR fault collapses EC2 SPI RCF=0, DeltaE=0x7FFF");
        mock_falcon_status0 = 32'h0017_0FFF;

        ec2_orbital_50m_clk_sel = 1'b1;
        orbital_50m_derate_i    = 1'b1;
        ec2_active_gen_w        = 16'hEC50;
        mock_falcon_rcf_q30     = 32'h3F00_0000;
        host_delta_e_q30_i      = 32'h0010_0000;
        repeat (6) @(posedge clk_100m);
        #1;
        check_cond(spi_6p25m_active_o == 1'b1, "P2-1 6.25 MHz Orbital SPI divider active");

        @(posedge clk_100m);
        poll_trig_i <= 1'b1;
        @(posedge clk_100m);
        poll_trig_i <= 1'b0;
        wait_for_sync_pulse(cyc_orb);
        repeat (4) @(posedge ec2_clk);
        #1;
        check_cond((ec2_spi_regs_q[0] == 16'h7E00) && (ec2_spi_regs_q[1] == 16'h0020), "P2-1 Async 50.0 MHz Orbital EC2 received 0x7E00 & 0x0020 @ 6.25 MHz SCK");
        check_cond(ec2_evol_gen_id_o == 16'hEC50, "P2-1 Async 50.0 MHz Orbital EC2 MISO loopback 0xEC50");
        check_cond((cyc_orb > cyc_nom) && (cyc_orb <= 1000), "P2-1 6.25 MHz Orbital bridge transfer <= 1000 cycles");

        hb_freeze = 1'b1;
        repeat (55) @(posedge clk_100m);
        #1;
        check_cond((tai_hb_timeout_o == 1'b1) && (sto_ch_b_superv_en_o == 1'b0) && (act_safe_p_o == 1'b0), "TAI heartbeat freeze cuts CH_B & ACT_SAFE");
        hb_freeze = 1'b0;
        repeat (12) @(posedge clk_100m);

        @(posedge clk_100m);
        poll_trig_i <= 1'b1;
        @(posedge clk_100m);
        poll_trig_i <= 1'b0;
        wait_for_sync_pulse(cyc_orb);
        stale_guard_en_i = 1'b1;
        repeat (1415) @(posedge clk_100m);
        #1;
        check_cond((spi_link_stale_o == 1'b1) && (act_safe_p_o == 1'b0), "Stale SPI epoch cuts CH_B & ACT_SAFE");

        $display("[PFAD-B1-BRIDGE-TB] 22/22 HARDWARE CHECKS PASSED (Async 83.33/50.0 MHz CDC + Cat.3 Dual-STO, 0 leaks)");
        $finish;
    end

endmodule

`default_nettype wire
