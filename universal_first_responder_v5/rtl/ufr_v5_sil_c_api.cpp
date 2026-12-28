#include <cstdint>
#include "Vufr_v5_holistic_safety_sluice_l3.h"
#include "verilated.h"

extern "C" {

struct CGateV5In {
    int32_t  rst_n;
    int32_t  step_valid;
    int32_t  maint_clear;
    uint32_t patient_profile_sel;
    uint32_t requested_tier;
    int32_t  normal_force_cmd_q16;
    int32_t  tissue_shear_obs_q16;
    int32_t  hemostatic_press_q16;
    int32_t  torque_cmd_q16;
    uint32_t twin_drift_q16;
    int32_t  step_energy_delta_q16;
    int32_t  imminent_lethal_peril;
    int32_t  ems_eta_exceeds_window;
    int32_t  second_opinion_quorum_ok;
    int32_t  privacy_intimacy_redacted;
};

struct CGateV5Out {
    uint32_t act_en;
    uint32_t permitted_tier;
    int32_t  normal_force_safe_q16;
    int32_t  torque_safe_q16;
    uint32_t tier3_invasive_sluice_open;
    uint32_t fault_latched;
    uint32_t active_fault_mask;
    int32_t  passivity_tank_q16;
    uint32_t dolphin_bank_sel;
    uint32_t dolphin_snap_fault;
    int32_t  dolphin_snap_force;
    uint32_t dolphin_snap_cycle;
};

struct GateV5Ctx {
    VerilatedContext* ctx;
    Vufr_v5_holistic_safety_sluice_l3* dut;
};

void* ufr_v5_gate_create() {
    GateV5Ctx* h = new GateV5Ctx();
    h->ctx = new VerilatedContext();
    h->dut = new Vufr_v5_holistic_safety_sluice_l3(h->ctx);
    h->dut->clk = 0;
    h->dut->rst_n = 0;
    h->dut->eval();
    return static_cast<void*>(h);
}

void ufr_v5_gate_destroy(void* raw) {
    if (!raw) return;
    GateV5Ctx* h = static_cast<GateV5Ctx*>(raw);
    delete h->dut;
    delete h->ctx;
    delete h;
}

void ufr_v5_gate_step(void* raw, const CGateV5In* in, CGateV5Out* out) {
    GateV5Ctx* h = static_cast<GateV5Ctx*>(raw);
    auto* d = h->dut;

    d->rst_n                       = in->rst_n ? 1 : 0;
    d->step_valid_i                = in->step_valid ? 1 : 0;
    d->maint_clear_i               = in->maint_clear ? 1 : 0;
    d->patient_profile_sel_i       = static_cast<uint8_t>(in->patient_profile_sel & 0x3U);
    d->requested_tier_i            = static_cast<uint8_t>(in->requested_tier & 0x7U);
    d->normal_force_cmd_q16_i      = in->normal_force_cmd_q16;
    d->tissue_shear_obs_q16_i      = in->tissue_shear_obs_q16;
    d->hemostatic_press_q16_i      = in->hemostatic_press_q16;
    d->torque_cmd_q16_i            = in->torque_cmd_q16;
    d->twin_drift_q16_i            = in->twin_drift_q16;
    d->step_energy_delta_q16_i     = in->step_energy_delta_q16;
    d->imminent_lethal_peril_i     = in->imminent_lethal_peril ? 1 : 0;
    d->ems_eta_exceeds_window_i    = in->ems_eta_exceeds_window ? 1 : 0;
    d->second_opinion_quorum_ok_i  = in->second_opinion_quorum_ok ? 1 : 0;
    d->privacy_intimacy_redacted_i = in->privacy_intimacy_redacted ? 1 : 0;

    d->clk = 0;
    d->eval();
    d->clk = 1;
    d->eval();

    out->act_en                     = d->act_en_o;
    out->permitted_tier             = d->permitted_tier_o;
    out->normal_force_safe_q16      = static_cast<int32_t>(d->normal_force_safe_q16_o);
    out->torque_safe_q16            = static_cast<int32_t>(d->torque_safe_q16_o);
    out->tier3_invasive_sluice_open = d->tier3_invasive_sluice_open_o;
    out->fault_latched              = d->fault_latched_o;
    out->active_fault_mask          = d->active_fault_mask_o;
    out->passivity_tank_q16         = static_cast<int32_t>(d->passivity_tank_q16_o);
    out->dolphin_bank_sel           = d->dolphin_bank_sel_o;
    out->dolphin_snap_fault         = d->dolphin_snap_fault_o;
    out->dolphin_snap_force         = static_cast<int32_t>(d->dolphin_snap_force_o);
    out->dolphin_snap_cycle         = d->dolphin_snap_cycle_o;
}

}
