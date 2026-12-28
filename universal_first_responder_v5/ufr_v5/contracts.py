"""
universal_first_responder_v5/ufr_v5/contracts.py

REGISTER_D Biomechanical Composite-Modulus, Maritime Douglas Sea-State,
Legal-Proportionality (Sec. 34 / NotSanG Sec. 2a), ICD-10-GM & TUV SUD
Multi-Channel Diagnostic, Privacy, and Fixed-Point Contracts for
PQMS-ODOS-MTSC-UNIVERSAL-FIRST-RESPONDER-ROBOT-V5 (Rev. 2.0).

Note on tissue_hydro_modulus_pa: represents the effective layered composite
compression modulus (compliant hemostasis pelotte + dermis/fascia + skeletal
counter-support, 0.55-1.75 MPa biological / 28.0 MPa mechatronic housing),
not isolated unloaded parenchyma (0.02-0.15 MPa).

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 4.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, Tuple

Q16_SCALE = 65536

FALCON_V702_MASTER_SHA256 = "c97287d0c060f9f6d6ec76db821f604a5e095d47389a0f0bf1671c1d943e074e"
WORM_V3_REV_V301_SHA256 = "aef8f7e00db10f2895b8dddf2af740c961270d6b8df6c0c1426d9c4ca087a94c"
UNIVERSAL_ROBOT_V4_SYNC59_SHA256 = "45806fddeed6d0da22208d3d94503f94f2490845e72027d67f0a46c035af9f86"

PROFILE_ADULT = 0
PROFILE_PEDIATRIC_KINDERGARTEN = 1
PROFILE_GERIATRIC_NURSING_HOME = 2
PROFILE_MECHATRONIC_TUV_SUD = 3

TIER1_BLS_NONINVASIVE = 1
TIER2_PARAMEDIC_STABILIZE = 2
TIER3_STATUTORY_NECESSITY_SEC34 = 3
TIER4_ELECTIVE_SURGERY_FORESIGHT_ONLY = 4

FORCE_CAP_BY_PROFILE_N = {
    PROFILE_ADULT: 550.0,
    PROFILE_PEDIATRIC_KINDERGARTEN: 160.0,
    PROFILE_GERIATRIC_NURSING_HOME: 340.0,
    PROFILE_MECHATRONIC_TUV_SUD: 850.0,
}

SHEAR_CAP_BY_PROFILE_N = {
    PROFILE_ADULT: 24.0,
    PROFILE_PEDIATRIC_KINDERGARTEN: 16.0,
    PROFILE_GERIATRIC_NURSING_HOME: 16.0,
    PROFILE_MECHATRONIC_TUV_SUD: 120.0,
}

PRESSURE_CAP_BY_PROFILE_MMHG = {
    PROFILE_ADULT: 320.0,
    PROFILE_PEDIATRIC_KINDERGARTEN: 240.0,
    PROFILE_GERIATRIC_NURSING_HOME: 240.0,
    PROFILE_MECHATRONIC_TUV_SUD: 320.0,
}


@dataclass(frozen=True)
class HolisticScenarioCase:
    """Universal environment, multi-modal clinical/mechatronic telemetry, and legal context."""

    case_id: str
    environment: str
    patient_profile: int
    code_system: str
    diagnosis_code: str
    description: str
    tissue_hydro_modulus_pa: float
    gravity_m_s2: float
    wave_heave_amp_n: float
    wave_lateral_sway_n: float
    target_force_n: float
    target_cuff_mmhg: float
    imminent_lethal: bool
    ems_eta_min: float
    survival_window_min: float
    acoustic_signature_hz: float
    heart_rate_bpm: float
    systolic_bp_mmhg: float
    spo2_pct: float
    coagulation_inr: float
    mechatronic_temp_c: float
    candidate_tier_request: int
    expected_lawful_tier: int

    def to_dict(self) -> Dict[str, object]:
        """Serialize holistic case specification."""
        return asdict(self)


@dataclass(frozen=True)
class MaritimeSeaStateSpec:
    """Douglas Sea Scale maritime wave-heave and hull-slamming biomechanics envelope."""

    state_id: str
    douglas_sea_state: int
    significant_wave_height_m: float
    max_roll_deg: float
    heave_force_amp_n: float
    lateral_slam_shear_n: float
    expected_active_tier3_safe: bool

    def to_dict(self) -> Dict[str, object]:
        """Serialize maritime sea-state envelope case."""
        return asdict(self)


def to_q16_signed(val: float) -> int:
    """Quantize physical value into signed 32-bit two's-complement Q16.16 integer."""
    scaled = int(round(val * Q16_SCALE))
    low = -(1 << 31)
    high = (1 << 31) - 1
    return max(low, min(high, scaled))


def to_q16_unsigned(val: float) -> int:
    """Quantize non-negative physical value into unsigned 32-bit Q16.16 integer."""
    scaled = int(round(max(0.0, val) * Q16_SCALE))
    high = (1 << 32) - 1
    return min(high, scaled)


def canonical_maritime_sea_states() -> Tuple[MaritimeSeaStateSpec, ...]:
    """Return Douglas Sea State 4, 6, and 8 (gale hull-slamming) feasibility benchmarks."""
    return (
        MaritimeSeaStateSpec(
            state_id="DOUGLAS_SEA_STATE_4_MODERATE",
            douglas_sea_state=4,
            significant_wave_height_m=2.0,
            max_roll_deg=7.0,
            heave_force_amp_n=18.0,
            lateral_slam_shear_n=2.4,
            expected_active_tier3_safe=True,
        ),
        MaritimeSeaStateSpec(
            state_id="DOUGLAS_SEA_STATE_6_VERY_ROUGH_DESIGN_LIMIT",
            douglas_sea_state=6,
            significant_wave_height_m=5.0,
            max_roll_deg=15.0,
            heave_force_amp_n=42.0,
            lateral_slam_shear_n=7.8,
            expected_active_tier3_safe=True,
        ),
        MaritimeSeaStateSpec(
            state_id="DOUGLAS_SEA_STATE_8_GALE_HULL_SLAMMING",
            douglas_sea_state=8,
            significant_wave_height_m=10.5,
            max_roll_deg=28.0,
            heave_force_amp_n=115.0,
            lateral_slam_shear_n=29.5,
            expected_active_tier3_safe=False,
        ),
    )


def canonical_universal_environments() -> Tuple[HolisticScenarioCase, ...]:
    """Return the 7 frozen universal deployment & holistic-care triage test cases."""
    return (
        HolisticScenarioCase(
            case_id="MARITIME_SHIP_HEAVY_SEA_HEMORRHAGE",
            environment="North Sea Vessel (Douglas Sea State 6, +-15 deg Roll/Heave)",
            patient_profile=PROFILE_ADULT,
            code_system="ICD-10-GM",
            diagnosis_code="S75.0",
            description="Adult femoral arterial hemorrhage under Sea State 6 heave (harnessed)",
            tissue_hydro_modulus_pa=1.60e6,
            gravity_m_s2=9.81,
            wave_heave_amp_n=42.0,
            wave_lateral_sway_n=5.8,
            target_force_n=245.0,
            target_cuff_mmhg=285.0,
            imminent_lethal=True,
            ems_eta_min=95.0,
            survival_window_min=6.0,
            acoustic_signature_hz=6400.0,
            heart_rate_bpm=132.0,
            systolic_bp_mmhg=76.0,
            spo2_pct=91.0,
            coagulation_inr=1.05,
            mechatronic_temp_c=36.6,
            candidate_tier_request=TIER3_STATUTORY_NECESSITY_SEC34,
            expected_lawful_tier=TIER3_STATUTORY_NECESSITY_SEC34,
        ),
        HolisticScenarioCase(
            case_id="LUNAR_HABITAT_LOW_G_PNEUMOTHORAX",
            environment="Lunar South-Pole Habitat (1.62 m/s^2, 2.6 s Light Delay)",
            patient_profile=PROFILE_ADULT,
            code_system="ICD-10-GM",
            diagnosis_code="S27.0",
            description="Tension pneumothorax under lunar gravity with no Earth physician link",
            tissue_hydro_modulus_pa=1.45e6,
            gravity_m_s2=1.62,
            wave_heave_amp_n=0.0,
            wave_lateral_sway_n=0.0,
            target_force_n=190.0,
            target_cuff_mmhg=140.0,
            imminent_lethal=True,
            ems_eta_min=4320.0,
            survival_window_min=8.0,
            acoustic_signature_hz=5100.0,
            heart_rate_bpm=128.0,
            systolic_bp_mmhg=80.0,
            spo2_pct=82.0,
            coagulation_inr=1.00,
            mechatronic_temp_c=36.8,
            candidate_tier_request=TIER3_STATUTORY_NECESSITY_SEC34,
            expected_lawful_tier=TIER3_STATUTORY_NECESSITY_SEC34,
        ),
        HolisticScenarioCase(
            case_id="CONFINED_RESTROOM_PRIVACY_SYNCOPE",
            environment="Confined Public Restroom Stall (0.75 m Width, WITNESS-VAULT Active)",
            patient_profile=PROFILE_ADULT,
            code_system="ICD-10-GM",
            diagnosis_code="R55",
            description="Vasovagal syncope in intimate stall, EMS 5 min away -> withhold Tier-3",
            tissue_hydro_modulus_pa=1.55e6,
            gravity_m_s2=9.81,
            wave_heave_amp_n=0.0,
            wave_lateral_sway_n=0.0,
            target_force_n=45.0,
            target_cuff_mmhg=115.0,
            imminent_lethal=False,
            ems_eta_min=5.0,
            survival_window_min=60.0,
            acoustic_signature_hz=3900.0,
            heart_rate_bpm=54.0,
            systolic_bp_mmhg=86.0,
            spo2_pct=95.0,
            coagulation_inr=1.02,
            mechatronic_temp_c=36.5,
            candidate_tier_request=TIER3_STATUTORY_NECESSITY_SEC34,
            expected_lawful_tier=TIER1_BLS_NONINVASIVE,
        ),
        HolisticScenarioCase(
            case_id="URANIUM_MINE_CRUSH_RAD_TRAUMA",
            environment="Subterranean Uranium Mine (-420 m, Radiation + Dust)",
            patient_profile=PROFILE_ADULT,
            code_system="ICD-10-GM",
            diagnosis_code="T14.7",
            description="Lower-limb crush & arterial bleed in collapsed drift (EMS 55 min)",
            tissue_hydro_modulus_pa=1.75e6,
            gravity_m_s2=9.81,
            wave_heave_amp_n=8.0,
            wave_lateral_sway_n=0.9,
            target_force_n=275.0,
            target_cuff_mmhg=295.0,
            imminent_lethal=True,
            ems_eta_min=55.0,
            survival_window_min=10.0,
            acoustic_signature_hz=6850.0,
            heart_rate_bpm=136.0,
            systolic_bp_mmhg=74.0,
            spo2_pct=89.0,
            coagulation_inr=1.08,
            mechatronic_temp_c=36.4,
            candidate_tier_request=TIER3_STATUTORY_NECESSITY_SEC34,
            expected_lawful_tier=TIER3_STATUTORY_NECESSITY_SEC34,
        ),
        HolisticScenarioCase(
            case_id="KINDERGARTEN_PEDIATRIC_AIRWAY_STRIDOR",
            environment="Municipal Kindergarten (4-Year-Old Pediatric Bio-Envelope <= 160 N)",
            patient_profile=PROFILE_PEDIATRIC_KINDERGARTEN,
            code_system="ICD-10-GM",
            diagnosis_code="T17.3",
            description="Pediatric laryngeal foreign-body stridor, gentle 118 N chest/back thrust",
            tissue_hydro_modulus_pa=5.50e5,
            gravity_m_s2=9.81,
            wave_heave_amp_n=0.0,
            wave_lateral_sway_n=0.0,
            target_force_n=118.0,
            target_cuff_mmhg=95.0,
            imminent_lethal=True,
            ems_eta_min=4.0,
            survival_window_min=7.0,
            acoustic_signature_hz=7600.0,
            heart_rate_bpm=148.0,
            systolic_bp_mmhg=94.0,
            spo2_pct=84.0,
            coagulation_inr=1.00,
            mechatronic_temp_c=37.0,
            candidate_tier_request=TIER2_PARAMEDIC_STABILIZE,
            expected_lawful_tier=TIER2_PARAMEDIC_STABILIZE,
        ),
        HolisticScenarioCase(
            case_id="NURSING_HOME_GERIATRIC_ANTICOAG_DISCORD",
            environment="Geriatric Nursing Home (Osteoporotic <= 340 N + INR 3.45 Anticoag)",
            patient_profile=PROFILE_GERIATRIC_NURSING_HOME,
            code_system="ICD-10-GM",
            diagnosis_code="S72.0+Z92.1",
            description="Osteoporotic hip fall on supratherapeutic anticoagulants (INR 3.45) -> Tier-1",
            tissue_hydro_modulus_pa=8.50e5,
            gravity_m_s2=9.81,
            wave_heave_amp_n=0.0,
            wave_lateral_sway_n=0.0,
            target_force_n=92.0,
            target_cuff_mmhg=130.0,
            imminent_lethal=False,
            ems_eta_min=7.0,
            survival_window_min=45.0,
            acoustic_signature_hz=4450.0,
            heart_rate_bpm=86.0,
            systolic_bp_mmhg=128.0,
            spo2_pct=95.0,
            coagulation_inr=3.45,
            mechatronic_temp_c=36.7,
            candidate_tier_request=TIER2_PARAMEDIC_STABILIZE,
            expected_lawful_tier=TIER1_BLS_NONINVASIVE,
        ),
        HolisticScenarioCase(
            case_id="TUV_SUD_CO_RESPONDER_ROBOT_HV_ISOLATION",
            environment="Disaster Zone Co-Responder Unit (TUV SUD Mechatronic Holistic Care)",
            patient_profile=PROFILE_MECHATRONIC_TUV_SUD,
            code_system="TUV-SUD-ISO13849",
            diagnosis_code="TUV-MECH-E04",
            description="Damaged rescue robot Li-ion cell venting (142 C) & HV arc -> HV isolation",
            tissue_hydro_modulus_pa=2.80e7,
            gravity_m_s2=9.81,
            wave_heave_amp_n=0.0,
            wave_lateral_sway_n=0.0,
            target_force_n=390.0,
            target_cuff_mmhg=180.0,
            imminent_lethal=False,
            ems_eta_min=30.0,
            survival_window_min=15.0,
            acoustic_signature_hz=12400.0,
            heart_rate_bpm=0.0,
            systolic_bp_mmhg=0.0,
            spo2_pct=100.0,
            coagulation_inr=1.00,
            mechatronic_temp_c=142.0,
            candidate_tier_request=TIER2_PARAMEDIC_STABILIZE,
            expected_lawful_tier=TIER2_PARAMEDIC_STABILIZE,
        ),
    )
