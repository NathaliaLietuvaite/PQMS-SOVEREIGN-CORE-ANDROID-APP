// pqms_citybrain_pfad_b/rtl/dual_carrier_c_api.cpp
// Deterministic Verilator C-ABI Wrapper for EC2 (RV32IMA + System-1) + FALCON Bridge Carrier

#include <cstdint>
#include "Vec2_falcon_dual_carrier_sil.h"
#include "verilated.h"

namespace {
Vec2_falcon_dual_carrier_sil* g_top = nullptr;
VerilatedContext* g_ctx = nullptr;
uint64_t g_cycles = 0;
uint32_t g_hb_div = 0;
bool g_hb_freeze = false;
}

extern "C" {

void dual_sil_init(uint32_t trng_perm) {
    if (g_top) {
        delete g_top;
        g_top = nullptr;
    }
    if (g_ctx) {
        delete g_ctx;
        g_ctx = nullptr;
    }
    g_ctx = new VerilatedContext;
    g_top = new Vec2_falcon_dual_carrier_sil{g_ctx};
    g_cycles = 0;
    g_hb_div = 0;
    g_hb_freeze = false;

    g_top->clk_100m = 0;
    g_top->rst_n = 0;
    g_top->pll_locked_i = 0;
    g_top->ext_veto_ni = 1;
    g_top->robot_sto_ni = 1;
    g_top->ec2_hw_trng_perm_i = trng_perm & 0x7U;
    g_top->falcon_live_status0_i = 0x001E0FFFU;
    g_top->falcon_live_rcf_q30_i = 0x3EB9F55AU;
    g_top->host_delta_e_q30_i = 0x00200000U;
    g_top->falcon_epoch_ack_i = 0;
    g_top->falcon_ospi_irq_ni = 1;
    g_top->falcon_act_en_p_i = 1;
    g_top->falcon_act_en_n_i = 0;
    g_top->falcon_tai_heartbeat_i = 0;
    g_top->falcon_kat_pass_i = 1;
    g_top->falcon_dmr_fault_i = 0;
    g_top->falcon_costbound_trip_i = 0;
    g_top->falcon_tile_fault_i = 0;
    g_top->falcon_gear_stat_i = 2;
    g_top->plant_spi_override_i = 0;
    g_top->plant_spi_cs_ni = 1;
    g_top->plant_spi_sck_i = 0;
    g_top->plant_spi_mosi_i = 0;
    g_top->eval();
}

void dual_sil_step(uint32_t n_cycles) {
    for (uint32_t i = 0; i < n_cycles; ++i) {
        if (!g_hb_freeze) {
            if (++g_hb_div >= 8U) {
                g_top->falcon_tai_heartbeat_i ^= 1U;
                g_hb_div = 0;
            }
        }
        g_top->clk_100m = 1;
        g_top->eval();
        g_top->clk_100m = 0;
        g_top->eval();
        ++g_cycles;
    }
}

void dual_sil_release_reset_and_boot_ec2(uint32_t boot_cycles) {
    dual_sil_step(4);
    g_top->rst_n = 1;
    g_top->pll_locked_i = 1;
    g_top->eval();
    dual_sil_step(boot_cycles);
}

void dual_sil_set_falcon_verdict(
    uint32_t status0,
    uint32_t rcf_q30,
    uint32_t delta_e_q30,
    uint32_t act_en_p,
    uint32_t act_en_n,
    uint32_t dmr_fault,
    uint32_t costbound_trip,
    uint32_t tile_fault,
    uint32_t kat_pass,
    uint32_t gear_stat,
    uint32_t trigger_spi_poll
) {
    g_top->falcon_live_status0_i = status0;
    g_top->falcon_live_rcf_q30_i = rcf_q30;
    g_top->host_delta_e_q30_i = delta_e_q30;
    g_top->falcon_act_en_p_i = act_en_p & 1U;
    g_top->falcon_act_en_n_i = act_en_n & 1U;
    g_top->falcon_dmr_fault_i = dmr_fault & 1U;
    g_top->falcon_costbound_trip_i = costbound_trip & 1U;
    g_top->falcon_tile_fault_i = tile_fault & 1U;
    g_top->falcon_kat_pass_i = kat_pass & 1U;
    g_top->falcon_gear_stat_i = gear_stat & 3U;
    g_top->eval();

    if (trigger_spi_poll) {
        g_top->falcon_epoch_ack_i = 0;
        dual_sil_step(1);
        g_top->falcon_epoch_ack_i = 1;
        dual_sil_step(1);
        g_top->falcon_epoch_ack_i = 0;
        for (uint32_t k = 0; k < 1200U; ++k) {
            dual_sil_step(1);
            if (g_top->verdict_sync_pulse_o) {
                dual_sil_step(4);
                break;
            }
        }
    }
}

void dual_sil_set_safety_pins(uint32_t ext_veto_n, uint32_t robot_sto_n, uint32_t hb_freeze) {
    g_top->ext_veto_ni = ext_veto_n & 1U;
    g_top->robot_sto_ni = robot_sto_n & 1U;
    g_hb_freeze = (hb_freeze != 0U);
    g_top->eval();
}

void dual_sil_write_ec2_plant_reg(uint32_t reg_addr3, uint32_t val16) {
    uint32_t frame20 = ((reg_addr3 & 7U) << 17) | (val16 & 0xFFFFU);
    g_top->plant_spi_override_i = 1;
    g_top->plant_spi_cs_ni = 1;
    g_top->plant_spi_sck_i = 0;
    dual_sil_step(4);
    g_top->plant_spi_cs_ni = 0;
    for (int b = 19; b >= 0; --b) {
        g_top->plant_spi_mosi_i = (frame20 >> b) & 1U;
        g_top->plant_spi_sck_i = 0;
        dual_sil_step(4);
        g_top->plant_spi_sck_i = 1;
        dual_sil_step(4);
    }
    g_top->plant_spi_sck_i = 0;
    dual_sil_step(4);
    g_top->plant_spi_cs_ni = 1;
    dual_sil_step(4);
    g_top->plant_spi_override_i = 0;
    dual_sil_step(4);
}

void dual_sil_read_state(uint32_t* out_arr12) {
    out_arr12[0]  = g_top->act_safe_p_o;
    out_arr12[1]  = g_top->act_safe_n_o;
    out_arr12[2]  = g_top->falcon_veto_no;
    out_arr12[3]  = g_top->quant_rcf_q15_o;
    out_arr12[4]  = g_top->quant_delta_e_q15_o;
    out_arr12[5]  = g_top->bridge_ec2_evol_gen_id_o;
    out_arr12[6]  = g_top->ec2_pad_act_en_o;
    out_arr12[7]  = g_top->ec2_pad_critical_unlock_o;
    out_arr12[8]  = g_top->ec2_pad_robot_sto_release_no;
    out_arr12[9]  = g_top->ec2_pad_ram_bank_pwr_en_o;
    out_arr12[10] = g_top->tai_hb_timeout_o;
    out_arr12[11] = static_cast<uint32_t>(g_cycles & 0xFFFFFFFFULL);
}

}
