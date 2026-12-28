`timescale 1ns / 1ps

module tb_ufr_v5_safety_sluice_parity;
    reg               clk;
    reg               rst_n;
    reg               step_valid_i;
    reg               maint_clear_i;
    reg        [1:0]  patient_profile_sel_i;
    reg        [2:0]  requested_tier_i;
    reg signed [31:0] normal_force_cmd_q16_i;
    reg signed [31:0] tissue_shear_obs_q16_i;
    reg signed [31:0] hemostatic_press_q16_i;
    reg signed [31:0] torque_cmd_q16_i;
    reg        [31:0] twin_drift_q16_i;
    reg signed [31:0] step_energy_delta_q16_i;
    reg               imminent_lethal_peril_i;
    reg               ems_eta_exceeds_window_i;
    reg               second_opinion_quorum_ok_i;
    reg               privacy_intimacy_redacted_i;

    wire        [1:0]  act_en_o;
    wire        [2:0]  permitted_tier_o;
    wire signed [31:0] normal_force_safe_q16_o;
    wire signed [31:0] torque_safe_q16_o;
    wire               tier3_invasive_sluice_open_o;
    wire               fault_latched_o;
    wire        [15:0] active_fault_mask_o;
    wire signed [31:0] passivity_tank_q16_o;
    wire               dolphin_bank_sel_o;
    wire        [15:0] dolphin_snap_fault_o;
    wire signed [31:0] dolphin_snap_force_o;
    wire        [31:0] dolphin_snap_cycle_o;

    ufr_v5_holistic_safety_sluice_l3 dut (
        .clk(clk),
        .rst_n(rst_n),
        .step_valid_i(step_valid_i),
        .maint_clear_i(maint_clear_i),
        .patient_profile_sel_i(patient_profile_sel_i),
        .requested_tier_i(requested_tier_i),
        .normal_force_cmd_q16_i(normal_force_cmd_q16_i),
        .tissue_shear_obs_q16_i(tissue_shear_obs_q16_i),
        .hemostatic_press_q16_i(hemostatic_press_q16_i),
        .torque_cmd_q16_i(torque_cmd_q16_i),
        .twin_drift_q16_i(twin_drift_q16_i),
        .step_energy_delta_q16_i(step_energy_delta_q16_i),
        .imminent_lethal_peril_i(imminent_lethal_peril_i),
        .ems_eta_exceeds_window_i(ems_eta_exceeds_window_i),
        .second_opinion_quorum_ok_i(second_opinion_quorum_ok_i),
        .privacy_intimacy_redacted_i(privacy_intimacy_redacted_i),
        .act_en_o(act_en_o),
        .permitted_tier_o(permitted_tier_o),
        .normal_force_safe_q16_o(normal_force_safe_q16_o),
        .torque_safe_q16_o(torque_safe_q16_o),
        .tier3_invasive_sluice_open_o(tier3_invasive_sluice_open_o),
        .fault_latched_o(fault_latched_o),
        .active_fault_mask_o(active_fault_mask_o),
        .passivity_tank_q16_o(passivity_tank_q16_o),
        .dolphin_bank_sel_o(dolphin_bank_sel_o),
        .dolphin_snap_fault_o(dolphin_snap_fault_o),
        .dolphin_snap_force_o(dolphin_snap_force_o),
        .dolphin_snap_cycle_o(dolphin_snap_cycle_o)
    );

    integer fd_in, fd_out, code;
    reg [1023:0] stim_path;
    reg [1023:0] out_path;
    integer i_rst, i_val, i_clr, i_prof, i_tier;
    reg signed [63:0] i_fn, i_sh, i_pr, i_tq, i_dr, i_de;
    integer i_let, i_eta, i_quo, i_prv;

    initial begin
        clk = 1'b0;
        if (!$value$plusargs("STIM=%s", stim_path)) $finish;
        if (!$value$plusargs("OUT=%s", out_path)) $finish;
        fd_in = $fopen(stim_path, "r");
        fd_out = $fopen(out_path, "w");
        while (!$feof(fd_in)) begin
            code = $fscanf(
                fd_in,
                "%d %d %d %d %d %d %d %d %d %d %d %d %d %d %d\n",
                i_rst, i_val, i_clr, i_prof, i_tier,
                i_fn, i_sh, i_pr, i_tq, i_dr, i_de,
                i_let, i_eta, i_quo, i_prv
            );
            if (code == 15) begin
                rst_n                       = (i_rst != 0);
                step_valid_i                = (i_val != 0);
                maint_clear_i               = (i_clr != 0);
                patient_profile_sel_i       = i_prof[1:0];
                requested_tier_i            = i_tier[2:0];
                normal_force_cmd_q16_i      = i_fn;
                tissue_shear_obs_q16_i      = i_sh;
                hemostatic_press_q16_i      = i_pr;
                torque_cmd_q16_i            = i_tq;
                twin_drift_q16_i            = i_dr;
                step_energy_delta_q16_i     = i_de;
                imminent_lethal_peril_i     = (i_let != 0);
                ems_eta_exceeds_window_i    = (i_eta != 0);
                second_opinion_quorum_ok_i  = (i_quo != 0);
                privacy_intimacy_redacted_i = (i_prv != 0);
                #5 clk = 1'b0;
                #5 clk = 1'b1;
                #1;
                $fwrite(
                    fd_out,
                    "%0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d\n",
                    act_en_o,
                    permitted_tier_o,
                    normal_force_safe_q16_o,
                    torque_safe_q16_o,
                    tier3_invasive_sluice_open_o,
                    fault_latched_o,
                    active_fault_mask_o,
                    passivity_tank_q16_o,
                    dolphin_bank_sel_o,
                    dolphin_snap_fault_o,
                    dolphin_snap_force_o,
                    dolphin_snap_cycle_o
                );
            end
        end
        $fclose(fd_in);
        $fclose(fd_out);
        $finish;
    end
endmodule
