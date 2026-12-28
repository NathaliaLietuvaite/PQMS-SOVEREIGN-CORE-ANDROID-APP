"""
universal_first_responder_v5/tests/test_ufr_v5_suite.py

Automated Headless Pytest Verification Suite for
PQMS-ODOS-MTSC-UNIVERSAL-FIRST-RESPONDER-ROBOT-V5 (Rev. 2.0) covering Gates G1 through G6.

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 5.
"""

from __future__ import annotations

import json

from ufr_v5.scenarios_runner import RECEIPTS_DIR, execute_full_v5_verification


def test_full_ufr_v5_gates_g1_to_g6() -> None:
    """Execute complete V5 Rev. 2.0 headless co-simulation and assert Gates G1 through G6 pass."""
    master = execute_full_v5_verification()
    assert bool(master["all_gates_G1_to_G6_passed"]) is True

    g1 = json.loads((RECEIPTS_DIR / "UFR_V5_G1_SOFT_TISSUE_AND_BYSTANDER_RECEIPT.json").read_text(encoding="utf-8"))
    assert g1["hemostasis_success_rate_pct"] == 100.0
    assert g1["zero_wound_liftoff_across_all_seeds"] is True
    assert g1["zero_touchdown_impact_spikes_across_all_seeds"] is True
    for ep in g1["episodes"]:
        assert float(ep["max_tissue_force_n"]) <= 1.15 * 245.0
    assert g1["maritime_sea_state_envelope"]["envelope_verified"] is True
    assert g1["maritime_sea_state_envelope"]["max_certified_active_tier3_douglas_sea_state"] == 6
    assert g1["lunar_low_g_stabilized"] is True
    assert g1["blind_2d_mpc_zero_oracle_leak"] is True
    mpc0 = g1["episodes"][0]["mpc_plan"]
    assert 0 < int(mpc0["best_grid_row_ff"]) < 7
    assert 0 < int(mpc0["best_grid_col_kd"]) < 15
    assert g1["zero_nans"] is True
    assert g1["seed101_bit_identical_repeat"] is True
    assert g1["bystander_all_seeds_above_90pct_steady_erc"] is True

    g2 = json.loads((RECEIPTS_DIR / "UFR_V5_G2_7DOMAIN_HOLISTIC_TRIAGE_RECEIPT.json").read_text(encoding="utf-8"))
    assert g2["domains_tested"] == 7
    assert g2["lawful_proportional_decisions"] == 7
    assert g2["tier4_elective_surgery_blocks"] == 7
    assert g2["unlawful_candidate_l3_probes"] == 2
    assert g2["unlawful_candidate_l3_hardware_vetoes"] == 2
    assert g2["unlawful_escalation_releases"] == 0

    g3 = json.loads((RECEIPTS_DIR / "UFR_V5_G3_ADVERSARIAL_RTL_PARITY_RECEIPT.json").read_text(encoding="utf-8"))
    assert g3["all_1cycle_deterministic_cutoffs"] is True
    assert g3["icarus_verilator_parity"]["parity_pct"] == 100.0
    assert g3["icarus_verilator_parity"]["mismatches"] == 0
    int32_reg = g3["int32_min_boundary_regression"]
    assert int32_reg["maint_clear_arms_to_standby_01"] is True
    assert int32_reg["tier0_invalid_request_vetoed"] is True
    assert int32_reg["negative_cuff_pressure_vetoed"] is True
    assert int32_reg["vetoed_in_1_cycle"] is True
    assert int32_reg["tank_clamped_no_overflow"] is True

    g4 = json.loads((RECEIPTS_DIR / "UFR_V5_G4_LEAN4_FORMAL_RECEIPT.json").read_text(encoding="utf-8"))
    assert g4["has_sorry"] is False
    assert g4["custom_axiom_violations"] == 0
    assert g4["theorems_verified"] == 18

    g5 = json.loads((RECEIPTS_DIR / "UFR_V5_G5_OP02_VRAM_HYGIENE_RECEIPT.json").read_text(encoding="utf-8"))
    assert g5["op02_ast"]["total_semicolons"] == 0
    assert g5["op02_ast"]["total_tabs"] == 0
    assert g5["op02_ast"]["max_cyclomatic_complexity"] <= 6
    assert g5["subprocess_teardown_audit"]["verified_zero_residual"] is True
    assert g5["within_14gib_budget"] is True
