#include "Vur_v4_safety_gate_l3.h"
#include "verilated.h"
#include <cstdint>

extern "C" {

struct GateStepIn {
    int32_t  rst_n;
    int32_t  step_valid;
    int32_t  maint_clear;
    int32_t  torque_cmd_q16;
    int32_t  axial_force_cmd_q16;
    int32_t  shear_force_obs_q16;
    uint32_t galling_prob_q16;
    uint32_t twin_drift_q16;
    int32_t  step_energy_delta_q16;
    int32_t  pressure_200bar_req;
    uint32_t seal_tensile_mpa_q16;
    uint32_t seal_extrusion_idx_q16;
    uint32_t seal_stiffness_q16;
    uint32_t measured_preload_q16;
    uint32_t bayesian_leak_d99_um;
};

struct GateStepOut {
    uint32_t act_en;
    int32_t  torque_safe_q16;
    int32_t  axial_force_safe_q16;
    uint32_t pressure_valve_200bar_en;
    uint32_t fault_latched;
    uint32_t active_fault_mask;
    int32_t  passivity_tank_q16;
    uint32_t dolphin_bank_sel;
    uint32_t dolphin_snap_fault;
    int32_t  dolphin_snap_torque;
    uint32_t dolphin_snap_drift;
    uint32_t dolphin_snap_cycle;
};

struct GateHandle {
    VerilatedContext* ctx;
    Vur_v4_safety_gate_l3* top;
};

GateHandle* ur_v4_gate_create() {
    GateHandle* h = new GateHandle();
    h->ctx = new VerilatedContext();
    h->top = new Vur_v4_safety_gate_l3(h->ctx);
    h->top->clk_100m = 0;
    h->top->rst_n = 0;
    h->top->eval();
    return h;
}

void ur_v4_gate_destroy(GateHandle* h) {
    if (!h) return;
    delete h->top;
    delete h->ctx;
    delete h;
}

void ur_v4_gate_step(GateHandle* h, const GateStepIn* in_p, GateStepOut* out_p) {
    Vur_v4_safety_gate_l3* t = h->top;
    t->clk_100m = 0;
    t->rst_n = in_p->rst_n ? 1 : 0;
    t->step_valid_i = in_p->step_valid ? 1 : 0;
    t->maint_clear_i = in_p->maint_clear ? 1 : 0;
    t->torque_cmd_q16_i = in_p->torque_cmd_q16;
    t->axial_force_cmd_q16_i = in_p->axial_force_cmd_q16;
    t->shear_force_obs_q16_i = in_p->shear_force_obs_q16;
    t->galling_prob_q16_i = in_p->galling_prob_q16;
    t->twin_drift_q16_i = in_p->twin_drift_q16;
    t->step_energy_delta_q16_i = in_p->step_energy_delta_q16;
    t->pressure_200bar_req_i = in_p->pressure_200bar_req ? 1 : 0;
    t->seal_tensile_mpa_q16_i = in_p->seal_tensile_mpa_q16;
    t->seal_extrusion_idx_q16_i = in_p->seal_extrusion_idx_q16;
    t->seal_stiffness_q16_i = in_p->seal_stiffness_q16;
    t->measured_preload_q16_i = in_p->measured_preload_q16;
    t->bayesian_leak_d99_um_i = static_cast<uint16_t>(in_p->bayesian_leak_d99_um & 0xFFFFu);
    t->eval();

    t->clk_100m = 1;
    t->eval();

    out_p->act_en = t->act_en_o;
    out_p->torque_safe_q16 = t->torque_safe_q16_o;
    out_p->axial_force_safe_q16 = t->axial_force_safe_q16_o;
    out_p->pressure_valve_200bar_en = t->pressure_valve_200bar_en_o;
    out_p->fault_latched = t->fault_latched_o;
    out_p->active_fault_mask = t->active_fault_mask_o;
    out_p->passivity_tank_q16 = t->passivity_tank_q16_o;
    out_p->dolphin_bank_sel = t->dolphin_bank_sel_o;
    out_p->dolphin_snap_fault = t->dolphin_snap_fault_o;
    out_p->dolphin_snap_torque = t->dolphin_snap_torque_o;
    out_p->dolphin_snap_drift = t->dolphin_snap_drift_o;
    out_p->dolphin_snap_cycle = t->dolphin_snap_cycle_o;
}

}
