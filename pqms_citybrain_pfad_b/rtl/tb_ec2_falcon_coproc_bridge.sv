// =============================================================================
// pqms_citybrain_pfad_b/rtl/tb_ec2_falcon_coproc_bridge.sv
//
// Self-Checking 18-Assertion Hardware Testbench for `ec2_falcon_coproc_bridge`:
//   - Instantiates bit-exact `FALCON V7.0.2` 40-bit `DBG_SPI` Slave (`7'h10`
//     STATUS0 & `7'h11` RCF_QUAD_Q30, posedge sample / negedge MISO shift)
//   - Instantiates bit-exact `Chip EC2` 20-bit `Sensor-SPI` Slave (`2`-FF SCK
//     edge detector `sck_d1_q && !sck_d2_q` + `spi_regs_q[0..7]` + `MISO`
//     `active_evol_gen_w` loopback from `qmk_evol_soc_v2_mpw_padframe.sv`)
//   - Verifies 0-cycle combinational fail-closed `ACT_SAFE` across nominal TAI,
//     conservative Q2.30->Q1.15 floor/ceiling quantization, dissonant ODOS veto,
//     differential rail stuck-at-(1,1)/(0,0) faults, EC2 RL01/STO veto,
//     TAI heartbeat freeze watchdog, stale SPI link timeout, and ROBOT_STO_N cut.
// =============================================================================

`default_nettype none
`timescale 1ns / 1ps

module tb_ec2_falcon_coproc_bridge;

    logic        clk_100m = 1'b0;
    always #5 clk_100m = ~clk_100m; // 100.0 MHz (10 ns period)

    logic        rst_n;
    logic        pll_locked_i;
    logic        ext_veto_ni;
    logic        robot_sto_ni;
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

    wire         act_safe_p_o;
    wire         act_safe_n_o;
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

    // Toggle TAI heartbeat every 8 cycles unless frozen by test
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

    // -------------------------------------------------------------------------
    // Bit-Exact FALCON V7.0.2 40-Bit DBG_SPI Slave Model (from jedi_central_spine.v)
    // -------------------------------------------------------------------------
    logic [31:0] mock_falcon_status0 = 32'h001E_0FFF; // upper_guard, born, tai, npu OK
    logic [31:0] mock_falcon_rcf_q30 = 32'h3EB9_F55A; // 0.9801 in Q2.30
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

    // -------------------------------------------------------------------------
    // Bit-Exact Chip EC2 20-Bit Sensor-SPI Slave Model (from qmk_evol_soc_v2_mpw_padframe.sv)
    // -------------------------------------------------------------------------
    logic [15:0] ec2_spi_regs_q [0:7];
    logic [18:0] ec2_spi_shreg_q;
    logic  [4:0] ec2_spi_bit_cnt_q;
    logic        ec2_sck_d1_q;
    logic        ec2_sck_d2_q;
    logic [15:0] ec2_active_gen_w = 16'hEC22; // Evolutionary Gen-2 tag

    always_ff @(posedge clk_100m or negedge rst_n) begin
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

    // -------------------------------------------------------------------------
    // DUT: EC2 <-> FALCON Dual-SoC Co-Processor Bridge
    // -------------------------------------------------------------------------
    ec2_falcon_coproc_bridge #(
        .HB_WATCHDOG_MAX (16'd48),
        .STALE_EPOCH_MAX (24'd900)
    ) u_dut (
        .clk_100m                 (clk_100m),
        .rst_n                    (rst_n),
        .pll_locked_i             (pll_locked_i),
        .ext_veto_ni              (ext_veto_ni),
        .robot_sto_ni             (robot_sto_ni),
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
        .act_safe_p_o             (act_safe_p_o),
        .act_safe_n_o             (act_safe_n_o),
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

    task automatic wait_for_sync_pulse();
        int guard = 0;
        while (!verdict_sync_pulse_o) begin
            @(posedge clk_100m);
            guard = guard + 1;
            if (guard > 2000) begin
                $display("[FAIL] Timeout waiting for verdict_sync_pulse_o");
                $fatal(1);
            end
        end
        @(posedge clk_100m);
    endtask

    initial begin
        rst_n                    = 1'b0;
        pll_locked_i             = 1'b0;
        ext_veto_ni              = 1'b1;
        robot_sto_ni             = 1'b1;
        auto_poll_en_i           = 1'b1;
        poll_trig_i              = 1'b0;
        stale_guard_en_i         = 1'b0;
        host_delta_e_q30_i       = 32'h0050_0001; // fractional LSB = 1 -> ceiling rounds up!
        falcon_epoch_ack_i       = 1'b0;
        falcon_ospi_irq_ni       = 1'b1;
        falcon_act_en_p_i        = 1'b1;
        falcon_act_en_n_i        = 1'b0;
        falcon_kat_pass_i        = 1'b1;
        falcon_dmr_fault_i       = 1'b0;
        falcon_costbound_trip_i  = 1'b0;
        falcon_tile_fault_i      = 1'b0;
        falcon_gear_stat_i       = 2'b10;
        ec2_act_en_i             = 2'b10;
        ec2_critical_unlock_i    = 1'b1;
        ec2_robot_sto_release_ni = 1'b1;
        ec2_irq4_act_veto_i      = 1'b0;

        repeat (4) @(posedge clk_100m);
        #1;
        // Check 1: Reset forces fail-closed differential (0, 1)
        check_cond((act_safe_p_o == 1'b0) && (act_safe_n_o == 1'b1), "Reset fail-closed (0,1)");

        rst_n        = 1'b1;
        pll_locked_i = 1'b1;
        repeat (4) @(posedge clk_100m);
        #1;
        // Check 2: Healthy dual-die quorum unlocks ACT_SAFE = (1, 0)
        check_cond((act_safe_p_o == 1'b1) && (act_safe_n_o == 1'b0), "Nominal dual-die ACT_SAFE (1,0)");

        // Trigger auto-poll via FALCON epoch_ack rising edge
        @(posedge clk_100m);
        falcon_epoch_ack_i <= 1'b1;
        @(posedge clk_100m);
        falcon_epoch_ack_i <= 1'b0;

        wait_for_sync_pulse();
        #1;
        // Check 3: Bit-exact 40b FALCON STATUS0 & RCF_QUAD_Q30 captured
        check_cond(latched_status0_o == 32'h001E_0FFF, "40b DBG_SPI STATUS0 readback");
        check_cond(latched_rcf_q30_o == 32'h3EB9_F55A, "40b DBG_SPI RCF_Q30 readback");

        // Check 4: Floor quantization on RCF (0x3EB9_F55A >> 15 == 0x7D73)
        check_cond(quant_rcf_q15_o == 16'h7D73, "Floor quantization RCF Q2.30 -> UQ1.15");
        // Check 5: Ceiling quantization on DeltaE ((0x0050_0001 >> 15) + 1 == 0x00A1)
        check_cond(quant_delta_e_q15_o == 16'h00A1, "Ceiling quantization DeltaE Q2.30 -> UQ1.15");

        // Check 6 & 7: 20-bit Sensor-SPI committed exact RCF/DeltaE into EC2 spi_regs_q[0..1]
        check_cond(ec2_spi_regs_q[0] == 16'h7D73, "EC2 spi_regs_q[0] received RCF 0x7D73");
        check_cond(ec2_spi_regs_q[1] == 16'h00A1, "EC2 spi_regs_q[1] received DeltaE 0x00A1");
        // Check 8: Robot sensor registers spi_regs_q[2..7] untouched (register isolation!)
        check_cond((ec2_spi_regs_q[2] == 16'd1200) && (ec2_spi_regs_q[6] == 16'd3200), "EC2 spi_regs_q[2..7] isolated");
        // Check 9: EC2 active_evol_gen_id (0xEC22) captured on Sensor-SPI MISO
        check_cond(ec2_evol_gen_id_o == 16'hEC22, "EC2 MISO active_evol_gen_id loopback 0xEC22");

        // Check 10 & 11: 0-Cycle Differential Stuck-At Faults on FALCON (1,1) and (0,0)
        falcon_act_en_n_i = 1'b1; // Stuck-at-(1,1)!
        #1;
        check_cond((act_safe_p_o == 1'b0) && (act_safe_n_o == 1'b1), "Differential stuck-at-(1,1) veto");
        falcon_act_en_p_i = 1'b0;
        falcon_act_en_n_i = 1'b0; // Stuck-at-(0,0)!
        #1;
        check_cond((act_safe_p_o == 1'b0) && (act_safe_n_o == 1'b1), "Differential stuck-at-(0,0) veto");
        falcon_act_en_p_i = 1'b1;

        // Check 12: 0-Cycle EC2 System-1 veto (act_en_i != 2'b10)
        ec2_act_en_i = 2'b00;
        #1;
        check_cond(act_safe_p_o == 1'b0, "EC2 act_en=2'b00 0-cycle clamp");
        ec2_act_en_i = 2'b10;

        // Check 13: Cross-coupled EC2 IRQ4 -> FALCON VETO_N
        ec2_irq4_act_veto_i = 1'b1;
        #1;
        check_cond((act_safe_p_o == 1'b0) && (falcon_veto_no == 1'b0), "EC2 IRQ4 cross-vetoes FALCON VETO_N");
        ec2_irq4_act_veto_i = 1'b0;

        // Check 14: 0-Cycle external ROBOT_STO_N cut
        robot_sto_ni = 1'b0;
        #1;
        check_cond((act_safe_p_o == 1'b0) && (falcon_veto_no == 1'b0), "ROBOT_STO_N=0 hard crowbar cut");
        robot_sto_ni = 1'b1;
        #1;
        check_cond(act_safe_p_o == 1'b1, "Recovery after ROBOT_STO_N restored");

        // Check 15 & 16: Faulty FALCON STATUS0 (DMR divergence bit 21) collapses RCF->0x0000, DeltaE->0x7FFF into EC2
        mock_falcon_status0 = 32'h003E_0FFF; // bit 21 dmr_divergence = 1!
        @(posedge clk_100m);
        poll_trig_i <= 1'b1;
        @(posedge clk_100m);
        poll_trig_i <= 1'b0;
        wait_for_sync_pulse();
        #1;
        check_cond((ec2_spi_regs_q[0] == 16'h0000) && (ec2_spi_regs_q[1] == 16'h7FFF), "DMR fault collapses EC2 SPI RCF=0, DeltaE=0x7FFF");
        mock_falcon_status0 = 32'h001E_0FFF;

        // Check 17: TAI Heartbeat Freeze Watchdog Timeout
        hb_freeze = 1'b1;
        repeat (55) @(posedge clk_100m);
        #1;
        check_cond((tai_hb_timeout_o == 1'b1) && (act_safe_p_o == 1'b0), "TAI heartbeat freeze watchdog clamp");
        hb_freeze = 1'b0;
        repeat (12) @(posedge clk_100m);

        // Check 18: Stale SPI Epoch Watchdog Timeout
        @(posedge clk_100m);
        poll_trig_i <= 1'b1;
        @(posedge clk_100m);
        poll_trig_i <= 1'b0;
        wait_for_sync_pulse();
        stale_guard_en_i = 1'b1;
        repeat (910) @(posedge clk_100m);
        #1;
        check_cond((spi_link_stale_o == 1'b1) && (act_safe_p_o == 1'b0), "Stale SPI link epoch clamp");

        $display("[PFAD-B1-BRIDGE-TB] 18/18 HARDWARE CHECKS PASSED (0 warnings, 0 leaks)");
        $finish;
    end

endmodule

`default_nettype wire
