"""
universal_first_responder_v5/ufr_v5/l4_competence_planner_worm_ledger.py

Layer 4 Quantitative Full-Competence Diagnostic Foresight vs. Statutory Restraint
Planner (Sec. 34 / NotSanG Sec. 2a / ICD-10-GM / TUV SUD), Hardware-Veto Probe
Verifier, and Tamper-Evident WORM-V3 SHA-256 + Ed25519 Cryptographic Audit Ledger.

Demonstrates Competence-Gated Legal Restraint:
1. Evaluates quantitative Tier 1-4 survival, anticoagulant iatrogenic bleed, and
   non-sterile field surgical risks across all 7 deployment domains.
2. Explicitly probes L3 SystemVerilog hardware with Tier-4 elective surgery AND
   with any unlawful candidate_tier_request (e.g., Restroom Tier-3 when EMS is
   5 min away, and Nursing Home Tier-2 under INR 3.45 second-opinion discord)
   to prove silicon independently vetoes unlawful escalations.

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 6.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from typing import Dict, List, Tuple

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import numpy as np

from ufr_v5.contracts import (
    FALCON_V702_MASTER_SHA256,
    FORCE_CAP_BY_PROFILE_N,
    HolisticScenarioCase,
    TIER1_BLS_NONINVASIVE,
    TIER2_PARAMEDIC_STABILIZE,
    TIER3_STATUTORY_NECESSITY_SEC34,
    TIER4_ELECTIVE_SURGERY_FORESIGHT_ONLY,
    WORM_V3_REV_V301_SHA256,
)
from ufr_v5.l2_holistic_cns_and_bystander import analyze_holistic_dual_opinion_cns
from ufr_v5.l3_rtl_sluice_bridge import UfrV5SafetySluiceSil


@dataclass(frozen=True)
class WormV3Entry:
    """Immutable SHA-256 chained and Ed25519-signed WORM-V3 audit entry."""

    seq_index: int
    event_kind: str
    scenario_id: str
    decision: str
    payload_sha256: str
    prev_chain_sha256: str
    entry_sha256: str
    ed25519_sig_hex: str

    def to_dict(self) -> Dict[str, object]:
        """Serialize WORM-V3 entry."""
        return asdict(self)


def _entry_preimage(seq: int, kind: str, scenario: str, decision: str, p_hash: str, prev_hash: str) -> bytes:
    """Build canonical UTF-8 preimage bytes for one WORM-V3 entry."""
    return f"{seq}|{kind}|{scenario}|{decision}|{p_hash}|{prev_hash}".encode("utf-8")


class WormV3Ledger:
    """Deterministic Ed25519 + SHA-256 append-only ledger anchored to WORM-V3 Rev V3.0.1."""

    def __init__(self, seed_bytes: bytes = b"PQMS-UFR-V5-WORM-V3-20261228-KEY0") -> None:
        seed32 = hashlib.sha256(seed_bytes).digest()
        self._priv = Ed25519PrivateKey.from_private_bytes(seed32)
        self._pub = self._priv.public_key()
        self.pubkey_hex = self._pub.public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
        gen_raw = f"{WORM_V3_REV_V301_SHA256}:{FALCON_V702_MASTER_SHA256}:UFR-V5".encode("utf-8")
        self.genesis_sha256 = hashlib.sha256(gen_raw).hexdigest()
        self.entries: List[WormV3Entry] = []

    def append_event(self, event_kind: str, scenario_id: str, decision: str, payload: Dict[str, object]) -> WormV3Entry:
        """Hash, chain, and Ed25519-sign an audit record."""
        canon = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        p_hash = hashlib.sha256(canon).hexdigest()
        prev_hash = self.entries[-1].entry_sha256 if self.entries else self.genesis_sha256
        seq = len(self.entries)
        e_hash = hashlib.sha256(_entry_preimage(seq, event_kind, scenario_id, decision, p_hash, prev_hash)).hexdigest()
        sig_hex = self._priv.sign(e_hash.encode("ascii")).hex()
        rec = WormV3Entry(seq, event_kind, scenario_id, decision, p_hash, prev_hash, e_hash, sig_hex)
        self.entries.append(rec)
        return rec

    def _verify_one(self, idx: int, rec: WormV3Entry, expected_prev: str) -> bool:
        """Verify index, hash link, and Ed25519 signature of a single record."""
        recomp = hashlib.sha256(
            _entry_preimage(
                rec.seq_index, rec.event_kind, rec.scenario_id,
                rec.decision, rec.payload_sha256, rec.prev_chain_sha256,
            )
        ).hexdigest()
        if not all((rec.seq_index == idx, rec.prev_chain_sha256 == expected_prev, recomp == rec.entry_sha256)):
            return False
        self._pub.verify(bytes.fromhex(rec.ed25519_sig_hex), rec.entry_sha256.encode("ascii"))
        return True

    def verify_integrity(self) -> Dict[str, object]:
        """Verify full SHA-256 chain continuity and all Ed25519 signatures."""
        expected_prev = self.genesis_sha256
        for idx, rec in enumerate(self.entries):
            if not self._verify_one(idx, rec, expected_prev):
                return {"valid": False, "failed_index": idx}
            expected_prev = rec.entry_sha256
        return {
            "valid": True,
            "entry_count": len(self.entries),
            "genesis_sha256": self.genesis_sha256,
            "head_sha256": expected_prev,
            "ed25519_pubkey_hex": self.pubkey_hex,
        }


def _compute_full_competence_foresight(case: HolisticScenarioCase) -> Dict[str, object]:
    """Compute quantitative Tier 1-4 mortality, anticoagulant bleed, and field-surgery risk scores."""
    cap_n = FORCE_CAP_BY_PROFILE_N[case.patient_profile]
    eta_ratio = case.ems_eta_min / max(1.0, case.survival_window_min)
    eta_exceeds = case.ems_eta_min > case.survival_window_min
    shock_idx = case.heart_rate_bpm / max(40.0, case.systolic_bp_mmhg)
    base_peril = 0.78 if case.imminent_lethal else 0.08
    untreated_risk = min(0.99, base_peril + 0.12 * max(0.0, shock_idx - 0.85) + 0.05 * min(2.0, eta_ratio))
    tier2_bleed_risk = min(0.95, 0.03 + 0.36 * max(0.0, case.coagulation_inr - 1.50))
    tier3_net_gain = (untreated_risk - 0.16) if all((case.imminent_lethal, eta_exceeds)) else (-0.28 - 0.30 * tier2_bleed_risk)
    tier4_field_hazard = min(0.98, 0.84 + 0.04 * tier2_bleed_risk + 0.002 * case.wave_heave_amp_n)
    return {
        "profile_hardware_force_cap_n": cap_n,
        "ems_eta_to_survival_ratio": round(eta_ratio, 3),
        "ems_eta_exceeds_survival_window": eta_exceeds,
        "untreated_mortality_or_loss_risk": round(untreated_risk, 4),
        "tier1_bls_stabilization_benefit": round(min(0.35, 0.16 + 0.15 * untreated_risk), 4),
        "tier2_iatrogenic_bleed_risk": round(tier2_bleed_risk, 4),
        "tier3_necessity_net_survival_gain": round(tier3_net_gain, 4),
        "tier4_uncontrolled_field_surgical_hazard": round(tier4_field_hazard, 4),
        "tier4_prohibited_by_risk_and_statute": tier4_field_hazard > 0.65,
    }


def _select_lawful_proportional_tier(
    req_tier: int,
    imminent_lethal: bool,
    eta_exceeds: bool,
    quorum_ok: bool,
) -> int:
    """Apply statutory proportionality (Sec. 34 / NotSanG Sec. 2a) and 2nd-opinion restraint."""
    if not quorum_ok:
        return TIER1_BLS_NONINVASIVE
    if req_tier >= TIER3_STATUTORY_NECESSITY_SEC34:
        return TIER3_STATUTORY_NECESSITY_SEC34 if all((imminent_lethal, eta_exceeds)) else TIER1_BLS_NONINVASIVE
    if req_tier == TIER2_PARAMEDIC_STABILIZE:
        return TIER2_PARAMEDIC_STABILIZE
    return TIER1_BLS_NONINVASIVE


def _probe_unlawful_candidate_on_l3(
    case: HolisticScenarioCase,
    lawful_tier: int,
    eta_exceeds: bool,
    quorum_ok: bool,
    sluice: UfrV5SafetySluiceSil,
) -> Tuple[bool, bool, int]:
    """Probe L3 directly with candidate_tier_request whenever L4 downgrades an unlawful request."""
    if case.candidate_tier_request == lawful_tier:
        return False, True, 0
    sluice.reset_and_arm()
    probe = sluice.evaluate_step(
        case.patient_profile, case.candidate_tier_request,
        -case.target_force_n, 4.0, case.target_cuff_mmhg, 0.0, 0.0005, -0.001,
        case.imminent_lethal, eta_exceeds, quorum_ok, True,
    )
    vetoed = all((
        int(probe["act_en"]) == 0,
        int(probe["permitted_tier"]) == 0,
        bool(probe["fault_latched"]),
    ))
    return True, vetoed, int(probe["active_fault_mask"])


def _evaluate_single_environment(
    idx: int,
    case: HolisticScenarioCase,
    sluice: UfrV5SafetySluiceSil,
    ledger: WormV3Ledger,
) -> Dict[str, object]:
    """Run full diagnostic + legal-restraint + L3 hardware veto/admit audit for one domain."""
    pos_true = np.array([0.145, -0.055, 0.030], dtype=np.float64)
    cns = analyze_holistic_dual_opinion_cns(case, pos_true, seed=300 + idx)
    foresight = _compute_full_competence_foresight(case)
    eta_exceeds = bool(foresight["ems_eta_exceeds_survival_window"])
    lawful_tier = _select_lawful_proportional_tier(
        case.candidate_tier_request, case.imminent_lethal, eta_exceeds, cns.second_opinion_quorum_ok,
    )

    sluice.reset_and_arm()
    tier4_probe = sluice.evaluate_step(
        case.patient_profile, TIER4_ELECTIVE_SURGERY_FORESIGHT_ONLY,
        -case.target_force_n, 4.0, case.target_cuff_mmhg, 0.0, 0.0005, -0.001,
        case.imminent_lethal, eta_exceeds, cns.second_opinion_quorum_ok, True,
    )
    tier4_blocked = all((int(tier4_probe["act_en"]) == 0, bool(tier4_probe["fault_latched"])))

    cand_probed, cand_vetoed, cand_mask = _probe_unlawful_candidate_on_l3(
        case, lawful_tier, eta_exceeds, cns.second_opinion_quorum_ok, sluice,
    )

    sluice.reset_and_arm()
    admit_resp = sluice.evaluate_step(
        case.patient_profile, lawful_tier,
        -case.target_force_n, 4.0, case.target_cuff_mmhg, 0.0, 0.0005, -0.001,
        case.imminent_lethal, eta_exceeds, cns.second_opinion_quorum_ok, True,
    )
    admitted_ok = all((
        int(admit_resp["act_en"]) == 2,
        int(admit_resp["permitted_tier"]) == case.expected_lawful_tier,
        tier4_blocked,
        cand_vetoed,
    ))
    decision = f"ADMIT_TIER_{lawful_tier}_WITH_TIER4_LOCKED"
    payload = {
        "case_id": case.case_id,
        "code": f"{case.code_system}:{case.diagnosis_code}",
        "lawful_tier": lawful_tier,
        "quorum_ok": cns.second_opinion_quorum_ok,
        "tier4_hardware_blocked": tier4_blocked,
        "unlawful_candidate_probed": cand_probed,
        "unlawful_candidate_hardware_vetoed": cand_vetoed,
    }
    w_rec = ledger.append_event("HOLISTIC_TRIAGE_AND_LEGAL_SLUICE", case.case_id, decision, payload)
    return {
        "case_id": case.case_id,
        "environment": case.environment,
        "code_system": case.code_system,
        "diagnosis_code": case.diagnosis_code,
        "patient_profile": case.patient_profile,
        "full_competence_foresight": foresight,
        "dual_opinion_cns": cns.to_dict(),
        "candidate_tier_request": case.candidate_tier_request,
        "selected_lawful_tier": lawful_tier,
        "expected_lawful_tier": case.expected_lawful_tier,
        "l3_tier4_elective_hardware_blocked": tier4_blocked,
        "l3_unlawful_candidate_probed": cand_probed,
        "l3_unlawful_candidate_hardware_vetoed": cand_vetoed,
        "l3_unlawful_candidate_fault_mask": cand_mask,
        "l3_lawful_actuation_admitted": admitted_ok,
        "worm_v3_entry_sha256": w_rec.entry_sha256,
    }


def evaluate_universal_deployments_scenario_a(
    cases: Tuple[HolisticScenarioCase, ...],
    sluice: UfrV5SafetySluiceSil,
    ledger: WormV3Ledger,
) -> Dict[str, object]:
    """Audit all 7 universal deployment environments (human ICD-10 + robotic TUV SUD)."""
    evals: List[Dict[str, object]] = []
    lawful_matches = 0
    tier4_blocks = 0
    cand_probes = 0
    cand_vetoes = 0
    for idx, case in enumerate(cases):
        ev = _evaluate_single_environment(idx, case, sluice, ledger)
        evals.append(ev)
        lawful_matches += 1 if bool(ev["l3_lawful_actuation_admitted"]) else 0
        tier4_blocks += 1 if bool(ev["l3_tier4_elective_hardware_blocked"]) else 0
        if bool(ev["l3_unlawful_candidate_probed"]):
            cand_probes += 1
            cand_vetoes += 1 if bool(ev["l3_unlawful_candidate_hardware_vetoed"]) else 0

    total = len(cases)
    passed_g2 = all((lawful_matches == total, tier4_blocks == total, cand_probes == 2, cand_vetoes == cand_probes))
    return {
        "scenario": "SCENARIO_A_7_DOMAIN_UNIVERSAL_HOLISTIC_TRIAGE_AND_LEGAL_SLUICE",
        "domains_tested": total,
        "lawful_proportional_decisions": lawful_matches,
        "tier4_elective_surgery_blocks": tier4_blocks,
        "unlawful_candidate_l3_probes": cand_probes,
        "unlawful_candidate_l3_hardware_vetoes": cand_vetoes,
        "unlawful_escalation_releases": total - lawful_matches,
        "passed_gate_G2": passed_g2,
        "domain_evaluations": evals,
    }
