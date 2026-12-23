"""
pqms_citybrain_pfad_b/tests/test_pfad_b_suite.py

Pytest Falsification & Verification Suite for Pfad B (`B1 -> B2 -> B3`):
  1. `F-B0`: Immutable Silicon & WORM-V3 / Node Alpha V2 Guards (`EMPTY_DIFF`)
  2. `F-B1a`: Verilator `-Wall` (`0` warnings), Icarus `18/18` TB, Lean 4 `8/8` (`0 sorry`)
  3. `F-B1b`: Coupled `Chip EC2 + FALCON V7.0.2` Dual-SoC Verilator-SIL (`8/8` scenarios)
  4. `F-B1c`: Conservative Floor-RCF / Ceiling-DeltaE `Q2.30 -> UQ1.15` boundary invariants
  5. `F-B2`: 3-Domain Real-Traffic City Brain Defragmentation & `0`-Collision `Totalsicherheit`
  6. `F-B3`: `FALCON QFN-64` <-> `EC2 QFN-64` `64/64` Pin Contract & `< 8.65 us` timing closure
  7. `F-B4`: `OP02` Hygiene + `< 20 KB` Receipt + `17/17` `SHA256SUMS.txt` Integrity

OP02-AST-clean: 0 tabs, 0 semicolons, flat functions (max McCabe CC <= 5).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from pqms_citybrain_pfad_b.check_pfad_b_receipts import (
    SEALED_PFAD_B_RELS,
    verify_pfad_b_immutable_guards,
    verify_pfad_b_op02,
    verify_pfad_b_rtl_and_lean4,
)
from pqms_citybrain_pfad_b.citybrain_multidomain_benchmark import (
    run_multidomain_citybrain_benchmark,
)
from pqms_citybrain_pfad_b.dual_soc_verilator_sil import (
    quantize_delta_e_ceil_q15,
    quantize_rcf_floor_q15,
    run_dual_soc_sil_verification,
)
from pqms_citybrain_pfad_b.falcon_qfn64_pin_contract import (
    audit_ec2_falcon_qfn64_pin_contract,
)
from pqms_worm_v3.worm_v3_sil_bridge import repo_root


def test_01_immutable_silicon_and_paper_guards() -> None:
    """F-B0: Frozen RTL, WORM-V3, Node Alpha V2, and Class-1 FALCON V7.0.2 are untouched."""
    res = verify_pfad_b_immutable_guards(repo_root())
    assert res["passed"] is True


def test_02_b1_rtl_verilator_icarus_and_lean4_proofs() -> None:
    """F-B1a: Bridge RTL passes Verilator -Wall, 18/18 Icarus TB, and 8/8 Lean 4 theorems."""
    res = verify_pfad_b_rtl_and_lean4(repo_root())
    assert res["passed"] is True


def test_03_b1_coupled_dual_soc_verilator_sil() -> None:
    """F-B1b: Coupled Chip EC2 + FALCON V7.0.2 Dual-SoC SIL passes all 8/8 scenarios."""
    res = run_dual_soc_sil_verification(repo_root())
    assert res["passed"] is True
    assert res["scenarios_passed"] == 8
    assert res["nominal_tai"]["act_safe"] == [1, 0]
    assert res["dissonant_veto_act_safe"] == [0, 1]
    assert res["diff_stuck_at_11_act_safe"] == [0, 1]
    assert res["ec2_thermal_sto_act_safe"] == [0, 1]
    assert res["robot_sto_crowbar_act_safe"] == [0, 1]


def test_04_b1_conservative_quantizer_boundary_soundness() -> None:
    """F-B1c: Floor RCF and ceiling DeltaE never produce false-positive safety promotions."""
    sub_floor_rcf_q30 = (0x799A * 32768) - 1
    assert quantize_rcf_floor_q15(sub_floor_rcf_q30, False) == 0x7999
    over_ceil_de_q30 = (0x0CCD * 32768) + 1
    assert quantize_delta_e_ceil_q15(over_ceil_de_q30, False) == 0x0CCE
    assert quantize_rcf_floor_q15(0x3EB9F55A, True) == 0
    assert quantize_delta_e_ceil_q15(0x00010000, True) == 0x7FFF


def test_05_b2_multidomain_real_traffic_defragmentation_and_totalsicherheit() -> None:
    """F-B2: Street, ADS-B Airspace, and Sidewalk/Humanoids achieve 0 collisions & strong M_defrag."""
    res = run_multidomain_citybrain_benchmark(repo_root())
    assert res["passed"] is True
    summary = res["cross_domain_summary"]
    assert summary["total_4d_safety_tube_collisions"] == 0
    assert summary["near_total_safety_rate"] == 1.0
    assert summary["geometric_mean_defragmentation_magnitude_x"] >= 15.0
    r3a = res["domains"]["sidewalk_humanoid"]["regime_3a_unmodified_humans_reactive_humanoids"]
    assert r3a["human_trajectories_modified"] is False
    assert r3a["humanoid_to_human_collisions_lt_0p52m"] == 0
    assert r3a["humanoid_to_human_encroachments_lt_0p95m"] == 0


def test_06_b3_falcon_qfn64_ec2_pin_contract() -> None:
    """F-B3: 64/64 FALCON QFN-64 <-> EC2 QFN-64 pinout & <8.65us timing closure pass."""
    res = audit_ec2_falcon_qfn64_pin_contract(repo_root())
    assert res["passed"] is True
    assert res["falcon_qfn64"]["total_pins"] == 64
    assert res["ec2_qfn64"]["total_pins"] == 64
    assert res["timing_and_bandwidth_closure_100mhz"]["end_to_end_verdict_refresh_cycles"] == 865
    assert res["timing_and_bandwidth_closure_100mhz"]["ec2_orbital_50mhz_total_refresh_cycles_100m"] == 1193
    assert res["carrier_bridge_host_and_cat3_sto_p2_2"]["u3_cpld_single_point_of_failure_eliminated"] is True


def test_07_op02_and_sha256sums_manifest_seal() -> None:
    """F-B4: All Python files pass OP02 and all 17 sealed artifacts match SHA256SUMS.txt."""
    root = repo_root()
    op = verify_pfad_b_op02(root)
    assert op["passed"] is True
    rec_p = root / "pqms_citybrain_pfad_b/receipts/PFAD_B_CITYBRAIN_DUAL_SOC_RECEIPT.json"
    assert rec_p.is_file() & (rec_p.stat().st_size < 20480)
    manifest = (root / "pqms_citybrain_pfad_b/SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    assert len(manifest) == len(SEALED_PFAD_B_RELS)
    for line in manifest:
        exp_sha, rel = line.split(None, 1)
        act_sha = hashlib.sha256((root / rel.strip()).read_bytes()).hexdigest()
        assert act_sha == exp_sha
