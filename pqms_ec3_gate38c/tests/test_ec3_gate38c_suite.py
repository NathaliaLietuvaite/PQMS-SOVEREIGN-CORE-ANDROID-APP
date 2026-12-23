"""
pqms_ec3_gate38c/tests/test_ec3_gate38c_suite.py

Pytest suite for Gate 38C (`Chip EC3` + `MED-RELAY-38C` Cross-Domain Project +
`APP Gemini` / `Colab` `88-Byte` `PCP_V2_FRAME` Handover API).

OP02-AST-clean: 0 tabs, 0 semicolons, flat functions (max McCabe CC <= 4).
"""

from __future__ import annotations

import hashlib
import json

from pqms_ec3_gate38c.check_ec3_gate38c_receipts import (
    SEALED_EC3_GATE38C_RELS,
    verify_ec3_immutable_guards,
    verify_ec3_op02,
)
from pqms_ec3_gate38c.ec3_adapt_hardware_api import (
    DOM_AIRSPACE_ADSB,
    DOM_EMERGENCY_CORRIDOR,
    DOM_SIDEWALK_HUMANOID,
    DOM_STREET_ARTERIAL,
    EMERG_AUTH_MAGIC,
    Ec3AdaptGateTwin,
    quantize_falcon_q30_to_ec3_q15,
)
from pqms_ec3_gate38c.med_relay_crossdomain_project import run_med_relay_38c_project
from pqms_worm_v3.worm_v3_sil_bridge import repo_root


def test_ec3_adapt_gate_monotonic_and_spoof_interlocks() -> None:
    """Verify 4-domain hardware morphing, mid-motion SLVERR, and coherence demotion."""
    rcf_q15, de_q15 = quantize_falcon_q30_to_ec3_q15(0x3FBF0900, 0x0020)
    assert rcf_q15 == 0x7F7E
    twin = Ec3AdaptGateTwin()
    assert twin.active_domain == DOM_SIDEWALK_HUMANOID
    assert twin.write_act_port01(2400, 0x0500, rcf_q15, de_q15)["slverr_sigbus"] is True
    twin.settle_quiescent_ss1()
    assert twin.request_domain_morph(DOM_STREET_ARTERIAL, rcf_q15, de_q15)["admitted"] is True
    assert twin.write_act_port01(2400, 0x0500, rcf_q15, de_q15)["admitted"] is True
    assert twin.request_domain_morph(DOM_AIRSPACE_ADSB, rcf_q15, de_q15)["slverr_sigbus"] is True
    twin.settle_quiescent_ss1()
    assert twin.request_domain_morph(DOM_EMERGENCY_CORRIDOR, rcf_q15, de_q15, 0xBAD0)["slverr_sigbus"] is True
    assert twin.request_domain_morph(DOM_EMERGENCY_CORRIDOR, rcf_q15, de_q15, EMERG_AUTH_MAGIC)["admitted"] is True
    assert twin.check_coherence_demotion(0x7B00, de_q15) is True
    assert twin.active_domain == DOM_SIDEWALK_HUMANOID


def test_med_relay_38c_multimodal_real_datasets() -> None:
    """Verify 0 collisions across OpenSky, NGSIM, and ETH BIWI Regime 3A (0.0m human delta)."""
    rep = run_med_relay_38c_project(repo_root())
    assert rep["passed"] is True
    assert rep["legs"]["leg3_sidewalk_eth_regime3a"]["real_human_trajectory_perturbation_m"] == 0.0
    assert len(rep["pcp_v2_handovers_88b"]) == 2
    assert rep["pcp_v2_handovers_88b"][0]["frame_size_bytes"] == 88


def test_ec3_gate38c_receipt_and_sha256_seals() -> None:
    """Verify OP02 hygiene, frozen baseline EMPTY_DIFF, and sealed SHA256SUMS."""
    root = repo_root()
    assert verify_ec3_immutable_guards(root)["passed"] is True
    assert verify_ec3_op02(root)["passed"] is True
    rec_p = root / "pqms_ec3_gate38c/receipts/EC3_GATE38C_CITYBRAIN_RECEIPT.json"
    assert rec_p.stat().st_size < 20480
    rec = json.loads(rec_p.read_text(encoding="utf-8"))
    assert rec["passed"] is True
    sums_txt = (root / "pqms_ec3_gate38c/SHA256SUMS.txt").read_text(encoding="utf-8").strip().splitlines()
    assert len(sums_txt) == len(SEALED_EC3_GATE38C_RELS)
    for line in sums_txt:
        digest, rel = line.split("  ", 1)
        assert hashlib.sha256((root / rel).read_bytes()).hexdigest() == digest
