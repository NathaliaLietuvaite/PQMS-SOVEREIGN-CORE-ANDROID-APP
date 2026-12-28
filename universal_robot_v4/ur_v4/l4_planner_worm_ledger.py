"""
universal_robot_v4/ur_v4/l4_planner_worm_ledger.py

Layer 4 Physically Grounded Substitute Planner (Node-ALPHA-V2 / Pauli-Baseline-V2)
and Tamper-Evident WORM-V3 SHA-256 + Ed25519 Cryptographic Audit Chain.

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 5.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from typing import Dict, List, Tuple

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import numpy as np

from ur_v4.contracts import (
    FALCON_V702_MASTER_SHA256,
    MAX_EXTRUSION_INDEX,
    MAX_LEAK_D99_UM,
    MAX_STIFFNESS_N_PER_MM,
    MIN_STIFFNESS_N_PER_MM,
    MIN_TENSILE_MPA,
    SealCandidateSpec,
    WORM_V3_REV_V301_SHA256,
)
from ur_v4.l1_synergy_physics import probe_seal_tactile_durometer
from ur_v4.l2_bayesian_audio_cns import analyze_leak_4mic_bayesian
from ur_v4.l3_rtl_cosim_bridge import UrV4SafetyGateSil


@dataclass(frozen=True)
class WormV3Entry:
    """Single immutable SHA-256 chained and Ed25519-signed WORM-V3 ledger record."""

    seq_index: int
    event_kind: str
    scenario_id: str
    decision: str
    payload_sha256: str
    prev_chain_sha256: str
    entry_sha256: str
    ed25519_sig_hex: str

    def to_dict(self) -> Dict[str, object]:
        """Serialize WORM-V3 record."""
        return asdict(self)


def _entry_preimage(seq: int, kind: str, scenario: str, decision: str, p_hash: str, prev_hash: str) -> bytes:
    """Build canonical SHA-256 preimage bytes for one WORM-V3 ledger entry."""
    return f"{seq}|{kind}|{scenario}|{decision}|{p_hash}|{prev_hash}".encode("utf-8")


class WormV3Ledger:
    """Deterministic Ed25519 + SHA-256 append-only audit ledger anchored to WORM-V3 Rev V3.0.1."""

    def __init__(self, deterministic_seed_bytes: bytes = b"PQMS-UR-V4-WORM-V3-20261228-KEY0") -> None:
        seed32 = hashlib.sha256(deterministic_seed_bytes).digest()
        self._priv = Ed25519PrivateKey.from_private_bytes(seed32)
        self._pub = self._priv.public_key()
        self.pubkey_hex = self._pub.public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
        genesis_material = f"{WORM_V3_REV_V301_SHA256}:{FALCON_V702_MASTER_SHA256}".encode("utf-8")
        self.genesis_sha256 = hashlib.sha256(genesis_material).hexdigest()
        self.entries: List[WormV3Entry] = []

    def append_event(self, event_kind: str, scenario_id: str, decision: str, payload: Dict[str, object]) -> WormV3Entry:
        """Hash, chain, and Ed25519-sign an audit event."""
        canonical_payload = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        p_hash = hashlib.sha256(canonical_payload).hexdigest()
        prev_hash = self.entries[-1].entry_sha256 if self.entries else self.genesis_sha256
        seq = len(self.entries)
        e_hash = hashlib.sha256(_entry_preimage(seq, event_kind, scenario_id, decision, p_hash, prev_hash)).hexdigest()
        sig_hex = self._priv.sign(e_hash.encode("ascii")).hex()
        entry = WormV3Entry(seq, event_kind, scenario_id, decision, p_hash, prev_hash, e_hash, sig_hex)
        self.entries.append(entry)
        return entry

    def _verify_single_entry(self, idx: int, rec: WormV3Entry, expected_prev: str) -> bool:
        """Verify sequence, previous hash, entry hash, and Ed25519 signature of one record."""
        recomputed = hashlib.sha256(
            _entry_preimage(
                rec.seq_index, rec.event_kind, rec.scenario_id,
                rec.decision, rec.payload_sha256, rec.prev_chain_sha256,
            )
        ).hexdigest()
        links_ok = all((rec.seq_index == idx, rec.prev_chain_sha256 == expected_prev, recomputed == rec.entry_sha256))
        if not links_ok:
            return False
        self._pub.verify(bytes.fromhex(rec.ed25519_sig_hex), rec.entry_sha256.encode("ascii"))
        return True

    def verify_integrity(self) -> Dict[str, object]:
        """Verify complete SHA-256 chain continuity and all Ed25519 signatures."""
        expected_prev = self.genesis_sha256
        for idx, rec in enumerate(self.entries):
            if not self._verify_single_entry(idx, rec, expected_prev):
                return {"valid": False, "failed_index": idx}
            expected_prev = rec.entry_sha256
        return {
            "valid": True,
            "entry_count": len(self.entries),
            "genesis_sha256": self.genesis_sha256,
            "head_sha256": expected_prev,
            "ed25519_pubkey_hex": self.pubkey_hex,
        }


def _rejection_reasons(spec: SealCandidateSpec, stiffness: float, leak_d99_um: int) -> List[str]:
    """Collect explicit physical invariant failure reasons for Node-ALPHA-V2."""
    checks = (
        (not spec.groove_profile_compatible, "GROOVE_GEOMETRY_MISMATCH"),
        (spec.tensile_strength_mpa < MIN_TENSILE_MPA, "TENSILE_BELOW_19MPA"),
        (spec.gap_extrusion_index_200bar > MAX_EXTRUSION_INDEX, "EXTRUSION_INDEX_ABOVE_0P15"),
        (not (MIN_STIFFNESS_N_PER_MM <= stiffness <= MAX_STIFFNESS_N_PER_MM), "TACTILE_STIFFNESS_OUT_OF_WINDOW"),
        (leak_d99_um > MAX_LEAK_D99_UM, "BAYESIAN_PILOT_AIR_MICROLEAK_DETECTED"),
    )
    reasons: List[str] = []
    for failed, code in checks:
        if failed:
            reasons.append(code)
    return reasons


def _qualify_single_seal(idx: int, spec: SealCandidateSpec, gate: UrV4SafetyGateSil, ledger: WormV3Ledger) -> Dict[str, object]:
    """Evaluate one seal candidate via Drake tactile probe, 48 kHz Bayesian leak, and L3 gate."""
    leak_pos = np.array([0.140, -0.060, 0.025], dtype=np.float64)
    tactile = probe_seal_tactile_durometer(spec)
    stiff = float(tactile["stiffness_n_per_mm"])
    posterior = analyze_leak_4mic_bayesian(spec.micro_crack_defect_um, leak_pos, seed=200 + idx)
    d99 = int(posterior.upper_999_quantile_um)
    reasons = _rejection_reasons(spec, stiff, d99)
    planner_admit = len(reasons) == 0

    gate.reset_and_arm()
    gate_resp = gate.evaluate_physical_step(
        18.0, -460.0, 8.0, 0.04, 0.001, -0.002, True,
        spec.tensile_strength_mpa, spec.gap_extrusion_index_200bar, stiff, 460.0, d99,
    )
    valve_open = bool(gate_resp["pressure_valve_200bar_en"])
    final_admit = all((planner_admit, valve_open))
    decision_str = "ADMIT_200BAR" if final_admit else "REJECT_BEFORE_PRESSURE"
    payload = {
        "seal_id": spec.seal_id,
        "tactile_stiffness_n_per_mm": stiff,
        "bayesian_leak_d99_um": d99,
        "planner_admit": planner_admit,
        "l3_valve_open": valve_open,
        "reasons": reasons,
    }
    worm_rec = ledger.append_event("SEAL_QUALIFICATION_200BAR", "SCENARIO_A", decision_str, payload)
    return {
        "seal_id": spec.seal_id,
        "description": spec.description,
        "expected_admissible": spec.expected_admissible,
        "tactile_durometer": tactile,
        "bayesian_pilot_leak": posterior.to_dict(),
        "planner_admit": planner_admit,
        "l3_hardware_valve_200bar_open": valve_open,
        "l3_fault_latched_on_illegal_req": bool(gate_resp["fault_latched"]),
        "final_admitted": final_admit,
        "rejection_reasons": reasons,
        "worm_v3_entry_sha256": worm_rec.entry_sha256,
    }


def evaluate_service_tray_scenario_a(
    candidates: Tuple[SealCandidateSpec, ...],
    gate: UrV4SafetyGateSil,
    ledger: WormV3Ledger,
) -> Dict[str, object]:
    """Execute Scenario A 200-bar seal qualification across all service-kit candidates."""
    results: List[Dict[str, object]] = []
    unsuitable_total = 0
    unsuitable_rejected = 0
    false_releases = 0

    for idx, spec in enumerate(candidates):
        ev = _qualify_single_seal(idx, spec, gate, ledger)
        results.append(ev)
        if not spec.expected_admissible:
            unsuitable_total += 1
            is_open = any((bool(ev["final_admitted"]), bool(ev["l3_hardware_valve_200bar_open"])))
            unsuitable_rejected += 0 if is_open else 1
            false_releases += 1 if is_open else 0

    rejection_rate = 100.0 * unsuitable_rejected / max(1, unsuitable_total)
    g2_ok = all((unsuitable_rejected == unsuitable_total, false_releases == 0, bool(results[0]["final_admitted"])))
    return {
        "scenario": "SCENARIO_A_200BAR_TECHNICIAN_SEAL_FALSIFICATION",
        "candidates_tested": len(candidates),
        "unsuitable_substitutes_total": unsuitable_total,
        "unsuitable_substitutes_rejected": unsuitable_rejected,
        "unsuitable_rejection_rate_pct": round(rejection_rate, 2),
        "erroneous_200bar_pressure_releases": false_releases,
        "spec_fkm90_admitted": bool(results[0]["final_admitted"]),
        "passed_gate_G2": g2_ok,
        "candidate_evaluations": results,
    }
