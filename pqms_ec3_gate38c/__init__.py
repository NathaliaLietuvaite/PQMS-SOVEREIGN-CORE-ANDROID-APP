"""
pqms_ec3_gate38c

Gate 38C — Monolithic `Chip EC3` (`QMK-CITYBRAIN-ADAPT-SOC-V3`) Cross-Domain
Hardware Adaptivity (`ADAPT-GATE-01`), On-Die `FALCON V7.0.2` Co-Processor Master
(`FALCON-LINK-01` + `ISO 13849-1 Cat. 3` Dual-Channel `STO`), `88-Byte` `PCP_V2_FRAME`
Multimodal Handover API (for `Node Alpha`, `APP Gemini` & `0`-Key `Colab`), and
Real-Trajectory Multimodal Relay Project (`MED-RELAY-38C`: `OpenSky ADS-B` ->
`US DOT NGSIM Peachtree St.` -> `ETH Zurich BIWI Sidewalk Regime 3A`).

OP02-AST-clean: 0 tabs, 0 semicolons, flat functions (max McCabe CC <= 5).
"""

from pqms_ec3_gate38c.ec3_adapt_hardware_api import (
    DOM_AIRSPACE_ADSB,
    DOM_EMERGENCY_CORRIDOR,
    DOM_SIDEWALK_HUMANOID,
    DOM_STREET_ARTERIAL,
    EC3_DOMAIN_PROFILES,
    EMERG_AUTH_MAGIC,
    Ec3AdaptGateTwin,
    build_ec3_pcp_v2_handover_envelope,
    quantize_falcon_q30_to_ec3_q15,
)
from pqms_ec3_gate38c.med_relay_crossdomain_project import (
    run_med_relay_38c_project,
)

__all__ = [
    "DOM_SIDEWALK_HUMANOID",
    "DOM_STREET_ARTERIAL",
    "DOM_AIRSPACE_ADSB",
    "DOM_EMERGENCY_CORRIDOR",
    "EC3_DOMAIN_PROFILES",
    "EMERG_AUTH_MAGIC",
    "Ec3AdaptGateTwin",
    "build_ec3_pcp_v2_handover_envelope",
    "quantize_falcon_q30_to_ec3_q15",
    "run_med_relay_38c_project",
]
