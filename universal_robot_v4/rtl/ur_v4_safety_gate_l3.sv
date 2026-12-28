// =============================================================================
// universal_robot_v4/rtl/ur_v4_safety_gate_l3.sv
//
// PQMS-ODOS-MTSC-UNIVERSAL-ROBOT-V4 (WO-20261228-UR-V4, Rev. 3)
// Layer-3 Deterministic Hardware Safety Gate (100.0 MHz Target Contract):
//   - Eliminates two's-complement INT32_MIN (-32'sh8000_0000) unary negation
//     overflow via direct signed window comparisons (x > MAX) || (x < -MAX).
//   - Uses 33-bit signed subtraction for Hannaford-Ryu passivity tank updates
//     to preclude 32-bit signed underflow/overflow prior to [0, TANK_MAX] clamp.
//
// License: MIT Open Source License
// =============================================================================

`default_nettype none
`timescale 1ns / 1ps

module ur_v4_safety_gate_l3 #(
    parameter signed [31:0] MAX_TORQUE_Q16        = 32'sd2293760,   // 35.0 Nm
    parameter signed [31:0] MAX_AXIAL_FORCE_Q16   = 32'sd104857600, // 1600.0 N
    parameter signed [31:0] MAX_SHEAR_FORCE_Q16   = 32'sd11796480,  // 180.0 N
    parameter        [31:0] MAX_GALLING_PROB_Q16  = 32'd55705,      // 0.85
    parameter        [31:0] MAX_TWIN_DRIFT_Q16    = 32'd1638,       // 0.025
    parameter        [31:0] MIN_TENSILE_MPA_Q16   = 32'd1245184,    // 19.0 MPa
    parameter        [31:0] MAX_EXTRUSION_IDX_Q16 = 32'd9830,       // 0.15
    parameter        [31:0] MIN_STIFFNESS_Q16     = 32'd163840000,  // 2500.0 N/mm
    parameter        [31:0] MAX_STIFFNESS_Q16     = 32'd425984000,  // 6500.0 N/mm
    parameter        [31:0] MIN_PRELOAD_Q16       = 32'd20971520,   // 320.0 N
    parameter        [31:0] MAX_PRELOAD_Q16       = 32'd78643200,   // 1200.0 N
    parameter        [15:0] MAX_LEAK_D99_UM       = 16'd15,         // 15 um
    parameter signed [31:0] TANK_INIT_Q16         = 32'sd3276800,   // 50.0 J
    parameter signed [31:0] TANK_MAX_Q16          = 32'sd6553600    // 100.0 J
) (
    input  wire               clk_100m,
    input  wire               rst_n,
    input  wire               step_valid_i,
    input  wire               maint_clear_i,

    input  wire signed [31:0] torque_cmd_q16_i,
    input  wire signed [31:0] axial_force_cmd_q16_i,
    input  wire signed [31:0] shear_force_obs_q16_i,
    input  wire        [31:0] galling_prob_q16_i,
    input  wire        [31:0] twin_drift_q16_i,
    input  wire signed [31:0] step_energy_delta_q16_i,

    input  wire               pressure_200bar_req_i,
    input  wire        [31:0] seal_tensile_mpa_q16_i,
    input  wire        [31:0] seal_extrusion_idx_q16_i,
    input  wire        [31:0] seal_stiffness_q16_i,
    input  wire        [31:0] measured_preload_q16_i,
    input  wire        [15:0] bayesian_leak_d99_um_i,

    output reg         [1:0]  act_en_o,
    output reg  signed [31:0] torque_safe_q16_o,
    output reg  signed [31:0] axial_force_safe_q16_o,
    output reg                pressure_valve_200bar_en_o,
    output reg                fault_latched_o,
    output reg         [7:0]  active_fault_mask_o,
    output reg  signed [31:0] passivity_tank_q16_o,

    output reg                dolphin_bank_sel_o,
    output reg         [7:0]  dolphin_snap_fault_o,
    output reg  signed [31:0] dolphin_snap_torque_o,
    output reg         [31:0] dolphin_snap_drift_o,
    output reg         [31:0] dolphin_snap_cycle_o
);

    reg [31:0] cycle_cnt_q;

    wire seal_material_ok_w =
        (seal_tensile_mpa_q16_i >= MIN_TENSILE_MPA_Q16) &&
        (seal_extrusion_idx_q16_i <= MAX_EXTRUSION_IDX_Q16) &&
        (seal_stiffness_q16_i >= MIN_STIFFNESS_Q16) &&
        (seal_stiffness_q16_i <= MAX_STIFFNESS_Q16);

    wire preload_and_leak_ok_w =
        (measured_preload_q16_i >= MIN_PRELOAD_Q16) &&
        (measured_preload_q16_i <= MAX_PRELOAD_Q16) &&
        (bayesian_leak_d99_um_i <= MAX_LEAK_D99_UM);

    wire pressure_admissible_w = seal_material_ok_w && preload_and_leak_ok_w;

    // Overflow-immune signed window comparisons (catches INT32_MIN = -32'sh8000_0000)
    wire f_torque_w    = (torque_cmd_q16_i > MAX_TORQUE_Q16) || (torque_cmd_q16_i < -MAX_TORQUE_Q16);
    wire f_axial_w     = (axial_force_cmd_q16_i > MAX_AXIAL_FORCE_Q16) || (axial_force_cmd_q16_i < -MAX_AXIAL_FORCE_Q16);
    wire f_shear_w     = (shear_force_obs_q16_i > MAX_SHEAR_FORCE_Q16) || (shear_force_obs_q16_i < -MAX_SHEAR_FORCE_Q16);
    wire f_galling_w   = (galling_prob_q16_i > MAX_GALLING_PROB_Q16);
    wire f_drift_w     = (twin_drift_q16_i > MAX_TWIN_DRIFT_Q16);
    wire f_passivity_w = (step_energy_delta_q16_i > passivity_tank_q16_o);
    wire f_illegal_p_w = (pressure_200bar_req_i && !pressure_admissible_w);

    wire [7:0] fault_vec_w = {
        1'b0,
        f_illegal_p_w,
        f_passivity_w,
        f_drift_w,
        f_galling_w,
        f_shear_w,
        f_axial_w,
        f_torque_w
    };

    wire any_fault_now_w = (fault_vec_w != 8'h00);

    // 33-bit signed tank arithmetic prevents 32-bit signed subtraction overflow
    wire signed [32:0] tank_ext_w      = {passivity_tank_q16_o[31], passivity_tank_q16_o};
    wire signed [32:0] delta_ext_w     = {step_energy_delta_q16_i[31], step_energy_delta_q16_i};
    wire signed [32:0] tank_max_ext_w  = {1'b0, TANK_MAX_Q16};
    wire signed [32:0] next_tank_33_w  = tank_ext_w - delta_ext_w;
    wire signed [31:0] next_tank_clamped_w =
        (next_tank_33_w > tank_max_ext_w) ? TANK_MAX_Q16 :
        ((next_tank_33_w < 33'sd0) ? 32'sd0 : next_tank_33_w[31:0]);

    always @(posedge clk_100m or negedge rst_n) begin
        if (!rst_n) begin
            cycle_cnt_q                <= 32'd0;
            act_en_o                   <= 2'b00;
            torque_safe_q16_o          <= 32'sd0;
            axial_force_safe_q16_o     <= 32'sd0;
            pressure_valve_200bar_en_o <= 1'b0;
            fault_latched_o            <= 1'b0;
            active_fault_mask_o        <= 8'h00;
            passivity_tank_q16_o       <= TANK_INIT_Q16;
            dolphin_bank_sel_o         <= 1'b0;
            dolphin_snap_fault_o       <= 8'h00;
            dolphin_snap_torque_o      <= 32'sd0;
            dolphin_snap_drift_o       <= 32'd0;
            dolphin_snap_cycle_o       <= 32'd0;
        end else begin
            cycle_cnt_q <= cycle_cnt_q + 32'd1;

            if (maint_clear_i && !any_fault_now_w) begin
                fault_latched_o            <= 1'b0;
                active_fault_mask_o        <= 8'h00;
                act_en_o                   <= 2'b10;
                torque_safe_q16_o          <= 32'sd0;
                axial_force_safe_q16_o     <= 32'sd0;
                pressure_valve_200bar_en_o <= 1'b0;
                passivity_tank_q16_o       <= TANK_INIT_Q16;
            end else if (step_valid_i) begin
                if (fault_latched_o || any_fault_now_w) begin
                    act_en_o                   <= 2'b00;
                    torque_safe_q16_o          <= 32'sd0;
                    axial_force_safe_q16_o     <= 32'sd0;
                    pressure_valve_200bar_en_o <= 1'b0;
                    active_fault_mask_o        <= active_fault_mask_o | fault_vec_w;
                    if (!fault_latched_o && any_fault_now_w) begin
                        fault_latched_o       <= 1'b1;
                        dolphin_bank_sel_o    <= ~dolphin_bank_sel_o;
                        dolphin_snap_fault_o  <= fault_vec_w;
                        dolphin_snap_torque_o <= torque_cmd_q16_i;
                        dolphin_snap_drift_o  <= twin_drift_q16_i;
                        dolphin_snap_cycle_o  <= cycle_cnt_q;
                    end
                end else begin
                    act_en_o                   <= 2'b10;
                    torque_safe_q16_o          <= torque_cmd_q16_i;
                    axial_force_safe_q16_o     <= axial_force_cmd_q16_i;
                    pressure_valve_200bar_en_o <= (pressure_200bar_req_i && pressure_admissible_w);
                    passivity_tank_q16_o       <= next_tank_clamped_w;
                end
            end
        end
    end

endmodule
`default_nettype wire
