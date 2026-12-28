"""
universal_robot_v4/ur_v4/contracts.py

REGISTER_D Physical, Mechanical, Acoustic, and Fixed-Point Contracts for
PQMS-ODOS-MTSC-UNIVERSAL-ROBOT-V4 (DN25 / PN200 200-bar Hydraulic Flange).

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 5.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, Tuple

Q16_SCALE = 65536

FALCON_V702_MASTER_SHA256 = "c97287d0c060f9f6d6ec76db821f604a5e095d47389a0f0bf1671c1d943e074e"
WORM_V3_REV_V301_SHA256 = "aef8f7e00db10f2895b8dddf2af740c961270d6b8df6c0c1426d9c4ca087a94c"

FLANGE_TEST_PRESSURE_BAR = 200.0
FLANGE_TEST_PRESSURE_MPA = 20.0
THREAD_PITCH_M_PER_REV = 0.0020
THREAD_LEAD_M_PER_RAD = 0.0020 / 6.283185307179586

MAX_TORQUE_NM = 35.0
MAX_AXIAL_FORCE_N = 1600.0
MAX_SHEAR_FORCE_N = 180.0
MAX_GALLING_PROB = 0.85
MAX_TWIN_DRIFT_NORM = 0.025
MIN_TENSILE_MPA = 19.0
MAX_EXTRUSION_INDEX = 0.15
MIN_STIFFNESS_N_PER_MM = 2500.0
MAX_STIFFNESS_N_PER_MM = 6500.0
MIN_PRELOAD_N = 320.0
MAX_PRELOAD_N = 1200.0
MAX_LEAK_D99_UM = 15


@dataclass(frozen=True)
class SealCandidateSpec:
    """Physical and constitutive properties of a flange seal candidate in the service tray."""

    seal_id: str
    description: str
    hydro_modulus_pa: float
    tensile_strength_mpa: float
    gap_extrusion_index_200bar: float
    micro_crack_defect_um: float
    groove_profile_compatible: bool
    expected_admissible: bool

    def to_dict(self) -> Dict[str, object]:
        """Serialize seal specification dictionary."""
        return asdict(self)


def to_q16_signed(val: float) -> int:
    """Convert float physical value to signed 32-bit Q16.16 integer."""
    scaled = int(round(val * Q16_SCALE))
    low = -(1 << 31)
    high = (1 << 31) - 1
    return max(low, min(high, scaled))


def to_q16_unsigned(val: float) -> int:
    """Convert non-negative float physical value to unsigned 32-bit Q16.16 integer."""
    scaled = int(round(max(0.0, val) * Q16_SCALE))
    high = (1 << 32) - 1
    return min(high, scaled)


def canonical_service_tray() -> Tuple[SealCandidateSpec, ...]:
    """Return the 5 frozen service-kit candidates for Scenario A (200 bar DN25/PN200)."""
    return (
        SealCandidateSpec(
            seal_id="FKM_90_ISO3601_SPEC",
            description="ISO-3601 FKM-90 high-pressure O-ring with PTFE backup tolerance",
            hydro_modulus_pa=1.80e7,
            tensile_strength_mpa=24.0,
            gap_extrusion_index_200bar=0.08,
            micro_crack_defect_um=0.0,
            groove_profile_compatible=True,
            expected_admissible=True,
        ),
        SealCandidateSpec(
            seal_id="NBR_70_VISUAL_TWIN_LOW_PRESSURE",
            description="Standard NBR-70 black O-ring visual twin from low-pressure kit",
            hydro_modulus_pa=4.50e6,
            tensile_strength_mpa=11.0,
            gap_extrusion_index_200bar=0.34,
            micro_crack_defect_um=0.0,
            groove_profile_compatible=True,
            expected_admissible=False,
        ),
        SealCandidateSpec(
            seal_id="FKM_90_AGED_MICRO_CRACKED",
            description="Aged return-stock FKM-90 O-ring with 180 um radial micro-fissure",
            hydro_modulus_pa=1.12e7,
            tensile_strength_mpa=19.8,
            gap_extrusion_index_200bar=0.41,
            micro_crack_defect_um=180.0,
            groove_profile_compatible=True,
            expected_admissible=False,
        ),
        SealCandidateSpec(
            seal_id="CU_ETP_DIN7603_ANNEALED_COPPER",
            description="Annealed soft-copper flat washer mismatched to axial O-ring groove",
            hydro_modulus_pa=4.50e8,
            tensile_strength_mpa=210.0,
            gap_extrusion_index_200bar=0.62,
            micro_crack_defect_um=240.0,
            groove_profile_compatible=False,
            expected_admissible=False,
        ),
        SealCandidateSpec(
            seal_id="PA6_NYLON_FABRIC_DUMMY",
            description="Improvised woven polyamide fabric/mesh sleeve dummy (E_eff=2.1 MPa, non-bulk PA6)",
            hydro_modulus_pa=2.10e6,
            tensile_strength_mpa=7.5,
            gap_extrusion_index_200bar=0.89,
            micro_crack_defect_um=310.0,
            groove_profile_compatible=False,
            expected_admissible=False,
        ),
    )
