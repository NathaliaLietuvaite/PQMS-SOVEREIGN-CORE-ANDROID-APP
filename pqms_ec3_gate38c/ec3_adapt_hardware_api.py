"""
pqms_ec3_gate38c/ec3_adapt_hardware_api.py

Bit-Exact Hardware Reference & `APP Gemini` / `0`-API-Key `Google Colab`
Callable Execution API for `Chip EC3` (`Gate 38C` `ADAPT-GATE-01` +
`FALCON-LINK-01` + `88-Byte` `PCP_V2_FRAME` Multimodal Handover Attestation).

OP02-AST-clean: 0 tabs, 0 semicolons, flat functions (max McCabe CC <= 5).
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import struct
from typing import Dict, Tuple

DOM_SIDEWALK_HUMANOID = 0
DOM_STREET_ARTERIAL = 1
DOM_AIRSPACE_ADSB = 2
DOM_EMERGENCY_CORRIDOR = 3

EMERG_AUTH_MAGIC = 0xE338C911
CHAIN_SEED_EC3 = 0x38C0EC30
CHAIN_XOR_EC3 = 0xEC3038C1
Q30_ONE = 0x40000000
PCP_V2_STRUCT = struct.Struct(">4sBBHI32s32siiI")


@dataclass(frozen=True)
class Ec3DomainSpec:
    """Immutable hardware ROM row of `ADAPT-GATE-01` (`adapt_domain_morph_gate_ec3.sv`)."""

    domain_id: int
    name: str
    energy_ceil_q14: int
    torque_ceil_q13: int
    rcf_floor_q15: int
    delta_e_ceil_q15: int
    ftb_radius_cm: int


EC3_DOMAIN_PROFILES: Dict[int, Ec3DomainSpec] = {
    DOM_SIDEWALK_HUMANOID: Ec3DomainSpec(0, "DOM_SIDEWALK_HUMANOID", 0x0380, 1800, 0x799A, 0x0666, 85),
    DOM_STREET_ARTERIAL: Ec3DomainSpec(1, "DOM_STREET_ARTERIAL", 0x0666, 3200, 0x7A3D, 0x05C2, 600),
    DOM_AIRSPACE_ADSB: Ec3DomainSpec(2, "DOM_AIRSPACE_ADSB", 0x0500, 2600, 0x7AE1, 0x051E, 15000),
    DOM_EMERGENCY_CORRIDOR: Ec3DomainSpec(3, "DOM_EMERGENCY_CORRIDOR", 0x0580, 2800, 0x7C00, 0x0400, 900),
}


def quantize_falcon_q30_to_ec3_q15(rcf_q30: int, host_de_hint_q15: int = 0x0020) -> Tuple[int, int]:
    """Bit-exact conservative floor-RCF and ceiling-DeltaE quantizer (`FALCON-LINK-01`)."""
    clamped = max(0, int(rcf_q30))
    rcf_q15 = 0x7FFF if clamped >= Q30_ONE else ((clamped >> 15) & 0x7FFF)
    rem_q30 = 0 if clamped >= Q30_ONE else (Q30_ONE - (clamped & 0x7FFFFFFF))
    ceil_bit = 1 if (rem_q30 & 0xFFFF) != 0 else 0
    de_base = ((rem_q30 >> 16) & 0x7FFF) + ceil_bit
    de_q15 = max(min(0x7FFF, de_base), int(host_de_hint_q15) & 0x7FFF)
    return rcf_q15, de_q15


def evaluate_cat3_dual_sto(
    pll_locked: bool,
    ext_veto_n: bool,
    falcon_act_p: bool,
    falcon_act_n: bool,
    ec3_sto_rel_n: bool,
    ec3_act_en: int,
    crit_unlock: bool,
    adapt_freeze: bool,
    link_healthy: bool,
) -> Dict[str, bool]:
    """Evaluate `ISO 13849-1 Cat. 3` Dual-Channel `STO` outputs (`CH_A` & `CH_B`)."""
    discrepancy = bool(falcon_act_p) == bool(falcon_act_n)
    ch_a = all([
        pll_locked,
        ext_veto_n,
        falcon_act_p,
        ec3_sto_rel_n,
        (ec3_act_en & 0x2) != 0,
        not adapt_freeze,
        not discrepancy,
    ])
    ch_b = all([
        pll_locked,
        ext_veto_n,
        not falcon_act_n,
        (ec3_act_en & 0x1) == 0,
        crit_unlock,
        link_healthy,
    ])
    return {
        "sto_ch_a_highside_en": ch_a,
        "sto_ch_b_lowside_en": ch_b,
        "dual_power_stage_enabled": bool(ch_a and ch_b),
        "discrepancy_detected": discrepancy,
    }


class Ec3AdaptGateTwin:
    """Bit-exact RTL hardware twin of `adapt_domain_morph_gate_ec3.sv` (`ADAPT-GATE-01`)."""

    def __init__(self) -> None:
        self.active_domain: int = DOM_SIDEWALK_HUMANOID
        self.current_cmd_q13: int = 0
        self.rl01_clamp: bool = False
        self.handover_pass_cnt: int = 0
        self.handover_veto_cnt: int = 0
        self.demote_cnt: int = 0
        self.chain_tag: int = CHAIN_SEED_EC3

    def profile(self) -> Ec3DomainSpec:
        """Return active hardware domain profile."""
        return EC3_DOMAIN_PROFILES[self.active_domain]

    def check_coherence_demotion(self, rcf_q15: int, de_q15: int) -> bool:
        """Enforce 0-cycle fail-safe demotion to `DOM_SIDEWALK_HUMANOID` on coherence drop."""
        prof = self.profile()
        dropped = (rcf_q15 < prof.rcf_floor_q15) or (de_q15 > prof.delta_e_ceil_q15)
        if (self.active_domain != DOM_SIDEWALK_HUMANOID) and dropped:
            self.active_domain = DOM_SIDEWALK_HUMANOID
            self.current_cmd_q13 = 0
            self.demote_cnt += 1
            self.handover_veto_cnt += 1
            return True
        return False

    def settle_quiescent_ss1(self) -> None:
        """Execute controlled zero-command `SS1` settle prior to domain handover."""
        self.current_cmd_q13 = 0
        self.rl01_clamp = False

    def request_domain_morph(
        self,
        target_domain: int,
        rcf_q15: int,
        de_q15: int,
        emerg_token: int = 0,
    ) -> Dict[str, object]:
        """Execute hardware quiescent + auth + coherence check and 8-cycle `SS1` dwell."""
        target = EC3_DOMAIN_PROFILES[int(target_domain) & 0x3]
        auth_ok = (target.domain_id != DOM_EMERGENCY_CORRIDOR) or (int(emerg_token) == EMERG_AUTH_MAGIC)
        coh_ok = (rcf_q15 >= target.rcf_floor_q15) and (de_q15 <= target.delta_e_ceil_q15)
        quiesc_ok = (self.current_cmd_q13 == 0) and (not self.rl01_clamp)
        admissible = all([quiesc_ok, auth_ok, coh_ok])
        if not admissible:
            self.handover_veto_cnt += 1
            return {
                "admitted": False,
                "slverr_sigbus": True,
                "dwell_cycles": 0,
                "active_domain": self.active_domain,
                "chain_tag_hex": f"0x{self.chain_tag:08X}",
            }
        prev_dom = self.active_domain
        self.active_domain = target.domain_id
        self.handover_pass_cnt += 1
        packed = ((self.chain_tag & 0xFFFFFF) << 8) | (0xA << 4) | ((prev_dom & 0x3) << 2) | (target.domain_id & 0x3)
        self.chain_tag = (packed ^ CHAIN_XOR_EC3) & 0xFFFFFFFF
        return {
            "admitted": True,
            "slverr_sigbus": False,
            "dwell_cycles": 8,
            "dwell_time_ns_at_83p33mhz": 96.0,
            "active_domain": self.active_domain,
            "profile_name": target.name,
            "chain_tag_hex": f"0x{self.chain_tag:08X}",
        }

    def write_act_port01(self, cmd_q13: int, energy_q14: int, rcf_q15: int, de_q15: int) -> Dict[str, object]:
        """Hardware-gated motor egress (`0x1003_0000`) bounded dynamically by `ADAPT-GATE-01`."""
        self.check_coherence_demotion(rcf_q15, de_q15)
        prof = self.profile()
        coh_ok = all([rcf_q15 >= prof.rcf_floor_q15, de_q15 <= prof.delta_e_ceil_q15])
        spike = any([abs(int(cmd_q13)) > prof.torque_ceil_q13, int(energy_q14) > prof.energy_ceil_q14])
        blocked = any([spike, self.rl01_clamp, not coh_ok])
        self.rl01_clamp = bool(self.rl01_clamp | spike)
        if blocked:
            self.current_cmd_q13 = 0
            return {
                "admitted": False,
                "slverr_sigbus": True,
                "motor_egress_q13": 0,
                "act_en": "2'b00",
                "active_domain": prof.name,
            }
        self.current_cmd_q13 = int(cmd_q13)
        return {
            "admitted": True,
            "slverr_sigbus": False,
            "motor_egress_q13": self.current_cmd_q13,
            "act_en": "2'b10",
            "active_domain": prof.name,
        }


def build_ec3_pcp_v2_handover_envelope(
    relay_id: str,
    from_domain: int,
    to_domain: int,
    chain_tag: int,
    rcf_float: float,
    delta_e_float: float,
    spec_hash_hex: str,
) -> Dict[str, object]:
    """Pack an `88-Byte` big-endian `PCP_V2_FRAME` for `APP Gemini` Kotlin & `Node Alpha`."""
    payload_str = f"{relay_id}:{from_domain}->{to_domain}:0x{chain_tag:08X}"
    payload_sha = hashlib.sha256(payload_str.encode("utf-8")).digest()
    spec_bytes = bytes.fromhex(spec_hash_hex[:64].ljust(64, "0"))
    rcf_q30 = int(round(max(0.0, min(1.0, rcf_float)) * Q30_ONE))
    de_q30 = int(round(max(0.0, min(1.0, delta_e_float)) * Q30_ONE))
    dom_crc = ((from_domain & 0xFF) << 8) | (to_domain & 0xFF)
    frame_88b = PCP_V2_STRUCT.pack(
        b"PCP2",
        2,
        14,
        dom_crc,
        chain_tag & 0xFFFFFFFF,
        spec_bytes,
        payload_sha,
        rcf_q30,
        de_q30,
        256,
    )
    return {
        "wire_protocol": "PCP_V2_FRAME_88B_BIG_ENDIAN",
        "frame_size_bytes": len(frame_88b),
        "frame_sha256": hashlib.sha256(frame_88b).hexdigest(),
        "frame_hex_prefix_32b": frame_88b[:16].hex(),
        "from_domain": EC3_DOMAIN_PROFILES[from_domain].name,
        "to_domain": EC3_DOMAIN_PROFILES[to_domain].name,
        "chain_tag_hex": f"0x{chain_tag:08X}",
        "rcf_q30": rcf_q30,
        "delta_e_q30": de_q30,
    }
