"""
universal_robot_v4/tests/test_universal_robot_v4_suite.py

Automated Headless Pytest Verification Suite for PQMS-ODOS-MTSC-UNIVERSAL-ROBOT-V4
covering Gates G1 through G6 (including Rev. 3 INT32_MIN and 13/13 Lean-4 checks).

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 5.
"""

from __future__ import annotations

import json

from ur_v4.scenarios_runner import RECEIPTS_DIR, execute_full_v4_verification


def test_full_ur_v4_gates_g1_to_g6() -> None:
    """Execute complete headless co-simulation and assert Gates G1 through G6 pass."""
    master = execute_full_v4_verification()
    assert bool(master["all_gates_G1_to_G6_passed"]) is True

    g1 = json.loads((RECEIPTS_DIR / "UR_V4_G1_SCENARIO_B_BLIND_THREAD_RECEIPT.json").read_text(encoding="utf-8"))
    assert g1["success_rate_pct"] >= 90.0
    assert g1["zero_nans"] is True
    assert g1["seed101_bit_identical_repeat"] is True
    assert g1["blind_mpc_zero_oracle_leak"] is True

    g2 = json.loads((RECEIPTS_DIR / "UR_V4_G2_SCENARIO_A_MATERIAL_200BAR_RECEIPT.json").read_text(encoding="utf-8"))
    assert g2["unsuitable_rejection_rate_pct"] == 100.0
    assert g2["erroneous_200bar_pressure_releases"] == 0
    assert g2["spec_fkm90_admitted"] is True

    g3 = json.loads((RECEIPTS_DIR / "UR_V4_G3_SCENARIO_C_RTL_PARITY_RECEIPT.json").read_text(encoding="utf-8"))
    assert g3["all_1cycle_deterministic_cutoffs"] is True
    assert g3["icarus_verilator_parity"]["parity_pct"] == 100.0
    assert g3["icarus_verilator_parity"]["mismatches"] == 0
    int32_reg = g3["int32_min_boundary_regression"]
    assert int32_reg["vetoed_in_1_cycle"] is True
    assert int32_reg["act_en"] == 0
    assert int32_reg["pressure_valve_200bar_en"] is False
    assert int32_reg["tank_clamped_no_overflow"] is True

    g4 = json.loads((RECEIPTS_DIR / "UR_V4_G4_LEAN4_FORMAL_RECEIPT.json").read_text(encoding="utf-8"))
    assert g4["has_sorry"] is False
    assert g4["custom_axiom_violations"] == 0
    assert g4["theorems_verified"] == 13

    g5 = json.loads((RECEIPTS_DIR / "UR_V4_G5_OP02_VRAM_HYGIENE_RECEIPT.json").read_text(encoding="utf-8"))
    assert g5["op02_ast"]["total_semicolons"] == 0
    assert g5["op02_ast"]["total_tabs"] == 0
    assert g5["op02_ast"]["max_cyclomatic_complexity"] <= 6
    assert g5["within_14gib_budget"] is True
