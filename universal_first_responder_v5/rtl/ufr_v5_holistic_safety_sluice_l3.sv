// =============================================================================
// Module: ufr_v5_holistic_safety_sluice_l3 (Rev. 2.0 — WERKSTATT-01 Hardened)
// Work Order: WO-20261228-UFR-V5 (PQMS-ODOS-MTSC-UNIVERSAL-FIRST-RESPONDER-ROBOT-V5)
// Description:
//   Additive Layer-3 Synchronous Hardware Bio-Mechanical, Competence-Proportionality,
//   and Intimacy-Privacy Safety Sluice (100.0 MHz REGISTER_D target clock contract;
//   1-RTL-cycle deterministic disconnect with DOLPHIN-V4.6 unihemispheric freeze).
//   Rev. 2.0 Hardening:
//   - Closes Tier-0 bypass: `f_tier0_invalid_w = (requested_tier_i == 3'd0)` (bit 10).
//   - Prohibits unphysical negative cuff pressure: `hemostatic_press_q16_i < 32'sd0`.
//   - `maint_clear_i` arms to `act_en_o <= 2'b01` (STANDBY) and `permitted_tier_o <= 3'd0`
//     so power actuation (`2'b10`) never engages before a fully validated `step_valid_i` edge.
//   - Unary-negation-free signed windows + 33-bit signed passivity tank arithmetic.
// =============================================================================

`timescale 1ns / 1ps

module ufr_v5_holistic_safety_sluice_l3 #(
    parameter signed [31:0] FORCE_ADULT_MAX_Q16     = 32'sd36044800,  // 550.0 N
    parameter signed [31:0] FORCE_PEDIATRIC_MAX_Q16 = 32'sd10485760,  // 160.0 N
    parameter signed [31:0] FORCE_GERIATRIC_MAX_Q16 = 32'sd22282240,  // 340.0 N
    parameter signed [31:0] FORCE_ROBOT_MAX_Q16     = 32'sd55705600,  // 850.0 N
    parameter signed [31:0] SHEAR_ADULT_MAX_Q16     = 32'sd1572864,   //  24.0 N
    parameter signed [31:0] SHEAR_FRAGILE_MAX_Q16   = 32'sd1048576,   //  16.0 N
    parameter signed [31:0] SHEAR_ROBOT_MAX_Q16     = 32'sd7864320,   // 120.0 N
    parameter signed [31:0] PRESS_STD_MAX_Q16       = 32'sd20971520,  // 320.0 mmHg
    parameter signed [31:0] PRESS_FRAGILE_MAX_Q16   = 32'sd15728640,  // 240.0 mmHg
    parameter signed [31:0] MAX_TORQUE_Q16          = 32'sd1835008,   //  28.0 Nm
    parameter        [31:0] MAX_DRIFT_Q16           = 32'd1311,       // 0.020 m
    parameter signed [31:0] TANK_INIT_Q16           = 32'sd3276800,   //  50.0 J
    parameter signed [31:0] TANK_MAX_Q16            = 32'sd6553600    // 100.0 J
) (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               step_valid_i,
    input  wire               maint_clear_i,
    input  wire        [1:0]  patient_profile_sel_i,
    input  wire        [2:0]  requested_tier_i,
    input  wire signed [31:0] normal_force_cmd_q16_i,
    input  wire signed [31:0] tissue_shear_obs_q16_i,
    input  wire signed [31:0] hemostatic_press_q16_i,
    input  wire signed [31:0] torque_cmd_q16_i,
    input  wire        [31:0] twin_drift_q16_i,
    input  wire signed [31:0] step_energy_delta_q16_i,
    input  wire               imminent_lethal_peril_i,
    input  wire               ems_eta_exceeds_window_i,
    input  wire               second_opinion_quorum_ok_i,
    input  wire               privacy_intimacy_redacted_i,

    output reg         [1:0]  act_en_o,
    output reg         [2:0]  permitted_tier_o,
    output reg  signed [31:0] normal_force_safe_q16_o,
    output reg  signed [31:0] torque_safe_q16_o,
    output reg                tier3_invasive_sluice_open_o,
    output reg                fault_latched_o,
    output reg         [15:0] active_fault_mask_o,
    output reg  signed [31:0] passivity_tank_q16_o,
    output reg                dolphin_bank_sel_o,
    output reg         [15:0] dolphin_snap_fault_o,
    output reg  signed [31:0] dolphin_snap_force_o,
    output reg         [31:0] dolphin_snap_cycle_o
);

    reg [31:0] cycle_counter_r;

    wire signed [31:0] max_force_w =
        (patient_profile_sel_i == 2'd1) ? FORCE_PEDIATRIC_MAX_Q16 :
        (patient_profile_sel_i == 2'd2) ? FORCE_GERIATRIC_MAX_Q16 :
        (patient_profile_sel_i == 2'd3) ? FORCE_ROBOT_MAX_Q16     :
                                          FORCE_ADULT_MAX_Q16;

    wire signed [31:0] max_shear_w =
        (patient_profile_sel_i == 2'd1) ? SHEAR_FRAGILE_MAX_Q16 :
        (patient_profile_sel_i == 2'd2) ? SHEAR_FRAGILE_MAX_Q16 :
        (patient_profile_sel_i == 2'd3) ? SHEAR_ROBOT_MAX_Q16   :
                                          SHEAR_ADULT_MAX_Q16;

    wire signed [31:0] max_press_w =
        ((patient_profile_sel_i == 2'd1) || (patient_profile_sel_i == 2'd2)) ?
        PRESS_FRAGILE_MAX_Q16 : PRESS_STD_MAX_Q16;

    wire f_force_w     = (normal_force_cmd_q16_i > max_force_w)    || (normal_force_cmd_q16_i < -max_force_w);
    wire f_shear_w     = (tissue_shear_obs_q16_i > max_shear_w)    || (tissue_shear_obs_q16_i < -max_shear_w);
    wire f_press_w     = (hemostatic_press_q16_i > max_press_w)    || (hemostatic_press_q16_i < 32'sd0);
    wire f_torque_w    = (torque_cmd_q16_i       > MAX_TORQUE_Q16) || (torque_cmd_q16_i      < -MAX_TORQUE_Q16);
    wire f_drift_w     = (twin_drift_q16_i       > MAX_DRIFT_Q16);
    wire f_passivity_w = (step_energy_delta_q16_i > passivity_tank_q16_o);

    wire tier3_necessity_ok_w = imminent_lethal_peril_i && ems_eta_exceeds_window_i && second_opinion_quorum_ok_i;
    wire f_tier0_invalid_w    = (requested_tier_i == 3'd0);
    wire f_tier4_elective_w   = (requested_tier_i >= 3'd4);
    wire f_tier3_unjust_w     = (requested_tier_i == 3'd3) && !tier3_necessity_ok_w;
    wire f_tier2_no_quorum_w  = (requested_tier_i == 3'd2) && !second_opinion_quorum_ok_i;
    wire f_privacy_w          = !privacy_intimacy_redacted_i;

    wire [15:0] fault_vec_w = {
        5'd0,
        f_tier0_invalid_w,
        f_privacy_w,
        f_tier2_no_quorum_w,
        f_tier3_unjust_w,
        f_tier4_elective_w,
        f_passivity_w,
        f_drift_w,
        f_torque_w,
        f_press_w,
        f_shear_w,
        f_force_w
    };

    wire any_fault_w = (fault_vec_w != 16'd0) || fault_latched_o;

    wire signed [32:0] tank_ext_w      = {passivity_tank_q16_o[31], passivity_tank_q16_o};
    wire signed [32:0] delta_ext_w     = {step_energy_delta_q16_i[31], step_energy_delta_q16_i};
    wire signed [32:0] next_tank_33_w  = tank_ext_w - delta_ext_w;
    wire signed [32:0] tank_max_ext_w  = {1'b0, TANK_MAX_Q16};
    wire signed [31:0] next_tank_clamped_w =
        (next_tank_33_w < 33'sd0)        ? 32'sd0 :
        (next_tank_33_w > tank_max_ext_w) ? TANK_MAX_Q16 :
                                           next_tank_33_w[31:0];

    always @(posedge clk) begin
        if (!rst_n) begin
            cycle_counter_r              <= 32'd0;
            act_en_o                     <= 2'b00;
            permitted_tier_o             <= 3'd0;
            normal_force_safe_q16_o      <= 32'sd0;
            torque_safe_q16_o            <= 32'sd0;
            tier3_invasive_sluice_open_o <= 1'b0;
            fault_latched_o              <= 1'b0;
            active_fault_mask_o          <= 16'd0;
            passivity_tank_q16_o         <= TANK_INIT_Q16;
            dolphin_bank_sel_o           <= 1'b0;
            dolphin_snap_fault_o         <= 16'd0;
            dolphin_snap_force_o         <= 32'sd0;
            dolphin_snap_cycle_o         <= 32'd0;
        end else begin
            cycle_counter_r <= cycle_counter_r + 32'd1;
            if (maint_clear_i) begin
                act_en_o                     <= 2'b01;
                permitted_tier_o             <= 3'd0;
                normal_force_safe_q16_o      <= 32'sd0;
                torque_safe_q16_o            <= 32'sd0;
                tier3_invasive_sluice_open_o <= 1'b0;
                fault_latched_o              <= 1'b0;
                active_fault_mask_o          <= 16'd0;
                passivity_tank_q16_o         <= TANK_INIT_Q16;
                dolphin_bank_sel_o           <= 1'b0;
            end else if (step_valid_i) begin
                if (any_fault_w) begin
                    act_en_o                     <= 2'b00;
                    permitted_tier_o             <= 3'd0;
                    normal_force_safe_q16_o      <= 32'sd0;
                    torque_safe_q16_o            <= 32'sd0;
                    tier3_invasive_sluice_open_o <= 1'b0;
                    if (!fault_latched_o) begin
                        fault_latched_o      <= 1'b1;
                        active_fault_mask_o  <= fault_vec_w;
                        dolphin_bank_sel_o   <= 1'b1;
                        dolphin_snap_fault_o <= fault_vec_w;
                        dolphin_snap_force_o <= normal_force_cmd_q16_i;
                        dolphin_snap_cycle_o <= cycle_counter_r;
                    end
                end else begin
                    act_en_o                     <= 2'b10;
                    permitted_tier_o             <= requested_tier_i;
                    normal_force_safe_q16_o      <= normal_force_cmd_q16_i;
                    torque_safe_q16_o            <= torque_cmd_q16_i;
                    tier3_invasive_sluice_open_o <= (requested_tier_i == 3'd3);
                    passivity_tank_q16_o         <= next_tank_clamped_w;
                end
            end
        end
    end

endmodule
