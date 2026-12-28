`default_nettype none
`timescale 1ns / 1ps

module tb_ur_v4_safety_gate_parity;
    reg               clk_100m = 1'b0;
    reg               rst_n = 1'b0;
    reg               step_valid_i = 1'b0;
    reg               maint_clear_i = 1'b0;
    reg signed [31:0] torque_cmd_q16_i = 32'sd0;
    reg signed [31:0] axial_force_cmd_q16_i = 32'sd0;
    reg signed [31:0] shear_force_obs_q16_i = 32'sd0;
    reg        [31:0] galling_prob_q16_i = 32'd0;
    reg        [31:0] twin_drift_q16_i = 32'd0;
    reg signed [31:0] step_energy_delta_q16_i = 32'sd0;
    reg               pressure_200bar_req_i = 1'b0;
    reg        [31:0] seal_tensile_mpa_q16_i = 32'd0;
    reg        [31:0] seal_extrusion_idx_q16_i = 32'd0;
    reg        [31:0] seal_stiffness_q16_i = 32'd0;
    reg        [31:0] measured_preload_q16_i = 32'd0;
    reg        [15:0] bayesian_leak_d99_um_i = 16'd0;

    wire        [1:0]  act_en_o;
    wire signed [31:0] torque_safe_q16_o;
    wire signed [31:0] axial_force_safe_q16_o;
    wire               pressure_valve_200bar_en_o;
    wire               fault_latched_o;
    wire        [7:0]  active_fault_mask_o;
    wire signed [31:0] passivity_tank_q16_o;
    wire               dolphin_bank_sel_o;
    wire        [7:0]  dolphin_snap_fault_o;
    wire signed [31:0] dolphin_snap_torque_o;
    wire        [31:0] dolphin_snap_drift_o;
    wire        [31:0] dolphin_snap_cycle_o;

    always #5 clk_100m = ~clk_100m;

    ur_v4_safety_gate_l3 dut (
        .clk_100m(clk_100m),
        .rst_n(rst_n),
        .step_valid_i(step_valid_i),
        .maint_clear_i(maint_clear_i),
        .torque_cmd_q16_i(torque_cmd_q16_i),
        .axial_force_cmd_q16_i(axial_force_cmd_q16_i),
        .shear_force_obs_q16_i(shear_force_obs_q16_i),
        .galling_prob_q16_i(galling_prob_q16_i),
        .twin_drift_q16_i(twin_drift_q16_i),
        .step_energy_delta_q16_i(step_energy_delta_q16_i),
        .pressure_200bar_req_i(pressure_200bar_req_i),
        .seal_tensile_mpa_q16_i(seal_tensile_mpa_q16_i),
        .seal_extrusion_idx_q16_i(seal_extrusion_idx_q16_i),
        .seal_stiffness_q16_i(seal_stiffness_q16_i),
        .measured_preload_q16_i(measured_preload_q16_i),
        .bayesian_leak_d99_um_i(bayesian_leak_d99_um_i),
        .act_en_o(act_en_o),
        .torque_safe_q16_o(torque_safe_q16_o),
        .axial_force_safe_q16_o(axial_force_safe_q16_o),
        .pressure_valve_200bar_en_o(pressure_valve_200bar_en_o),
        .fault_latched_o(fault_latched_o),
        .active_fault_mask_o(active_fault_mask_o),
        .passivity_tank_q16_o(passivity_tank_q16_o),
        .dolphin_bank_sel_o(dolphin_bank_sel_o),
        .dolphin_snap_fault_o(dolphin_snap_fault_o),
        .dolphin_snap_torque_o(dolphin_snap_torque_o),
        .dolphin_snap_drift_o(dolphin_snap_drift_o),
        .dolphin_snap_cycle_o(dolphin_snap_cycle_o)
    );

    integer fd_in, fd_out, code;
    integer v_rst_n, v_valid, v_clear, v_preq, v_leak;
    integer v_trq, v_ax, v_sh, v_gal, v_drf, v_dE, v_ten, v_ext, v_stf, v_pre;
    reg [1023:0] stim_path;
    reg [1023:0] out_path;

    initial begin
        if (!$value$plusargs("STIM=%s", stim_path)) stim_path = "/tmp/ur_v4_build/icarus_stim.txt";
        if (!$value$plusargs("OUT=%s", out_path))   out_path  = "/tmp/ur_v4_build/icarus_out.txt";
        fd_in  = $fopen(stim_path, "r");
        fd_out = $fopen(out_path, "w");
        if (fd_in == 0 || fd_out == 0) begin
            $display("ERROR opening stimulus or output file");
            $finish(1);
        end

        while (!$feof(fd_in)) begin
            code = $fscanf(
                fd_in,
                "%d %d %d %d %d %d %d %d %d %d %d %d %d %d %d\n",
                v_rst_n, v_valid, v_clear, v_trq, v_ax, v_sh, v_gal, v_drf, v_dE,
                v_preq, v_ten, v_ext, v_stf, v_pre, v_leak
            );
            if (code == 15) begin
                @(negedge clk_100m);
                rst_n                    = v_rst_n[0];
                step_valid_i             = v_valid[0];
                maint_clear_i            = v_clear[0];
                torque_cmd_q16_i         = v_trq;
                axial_force_cmd_q16_i    = v_ax;
                shear_force_obs_q16_i    = v_sh;
                galling_prob_q16_i       = v_gal;
                twin_drift_q16_i         = v_drf;
                step_energy_delta_q16_i  = v_dE;
                pressure_200bar_req_i    = v_preq[0];
                seal_tensile_mpa_q16_i   = v_ten;
                seal_extrusion_idx_q16_i = v_ext;
                seal_stiffness_q16_i     = v_stf;
                measured_preload_q16_i   = v_pre;
                bayesian_leak_d99_um_i   = v_leak[15:0];
                @(posedge clk_100m);
                #1;
                $fwrite(
                    fd_out,
                    "%0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d\n",
                    act_en_o,
                    torque_safe_q16_o,
                    axial_force_safe_q16_o,
                    pressure_valve_200bar_en_o,
                    fault_latched_o,
                    active_fault_mask_o,
                    passivity_tank_q16_o,
                    dolphin_bank_sel_o,
                    dolphin_snap_fault_o,
                    dolphin_snap_torque_o,
                    dolphin_snap_drift_o,
                    dolphin_snap_cycle_o
                );
            end
        end
        $fclose(fd_in);
        $fclose(fd_out);
        $finish(0);
    end
endmodule
`default_nettype wire
