/-
  formal_lean4/UniversalFirstResponderV5Theorems.lean (Rev. 2.1 — 18/18 Theorems)
  Work Order: WO-20261228-UFR-V5 (PQMS-ODOS-MTSC-UNIVERSAL-FIRST-RESPONDER-ROBOT-V5)

  Machine-checked Lean 4.37.1 formal specification and 18 bio-legal, biomechanical,
  passivity, two's-complement, and privacy safety theorems for
  `rtl/ufr_v5_holistic_safety_sluice_l3.sv` under active synchronous evaluation
  (`rst_n = 1, step_valid_i = 1, maint_clear_i = 0`).
-/

namespace PQMS.UniversalFirstResponderV5

def FORCE_ADULT_MAX_Q16     : Int := 36044800
def FORCE_PEDIATRIC_MAX_Q16 : Int := 10485760
def FORCE_GERIATRIC_MAX_Q16 : Int := 22282240
def FORCE_ROBOT_MAX_Q16     : Int := 55705600

def SHEAR_ADULT_MAX_Q16     : Int := 1572864
def SHEAR_FRAGILE_MAX_Q16   : Int := 1048576
def SHEAR_ROBOT_MAX_Q16     : Int := 7864320

def PRESS_STD_MAX_Q16       : Int := 20971520
def PRESS_FRAGILE_MAX_Q16   : Int := 15728640

def MAX_TORQUE_Q16          : Int := 1835008
def MAX_DRIFT_Q16           : Nat := 1311
def TANK_MAX_Q16            : Int := 6553600

def maxForceForProfile (prof : Nat) : Int :=
  if prof == 1 then FORCE_PEDIATRIC_MAX_Q16
  else if prof == 2 then FORCE_GERIATRIC_MAX_Q16
  else if prof == 3 then FORCE_ROBOT_MAX_Q16
  else FORCE_ADULT_MAX_Q16

def maxShearForProfile (prof : Nat) : Int :=
  if prof == 1 then SHEAR_FRAGILE_MAX_Q16
  else if prof == 2 then SHEAR_FRAGILE_MAX_Q16
  else if prof == 3 then SHEAR_ROBOT_MAX_Q16
  else SHEAR_ADULT_MAX_Q16

def maxPressForProfile (prof : Nat) : Int :=
  if (prof == 1) || (prof == 2) then PRESS_FRAGILE_MAX_Q16
  else PRESS_STD_MAX_Q16

def signedWindowViolation (val : Int) (bound : Int) : Bool :=
  (val > bound) || (val < -bound)

def nonNegPressureViolation (val : Int) (bound : Int) : Bool :=
  (val > bound) || (val < 0)

structure GateState where
  cycleCounter   : Nat
  actEn          : Nat
  permittedTier  : Nat
  forceSafeQ16   : Int
  torqueSafeQ16  : Int
  tier3SluiceEn  : Bool
  faultLatched   : Bool
  faultMask      : Nat
  tankQ16        : Int
  dolphinBankSel : Nat
  snapFault      : Nat
  snapForceQ16   : Int
  snapCycle      : Nat
  deriving Repr, DecidableEq

structure StepInput where
  patientProfile       : Nat
  requestedTier        : Nat
  normalForceSignedQ16 : Int
  tissueShearSignedQ16 : Int
  hemostaticPressQ16   : Int
  torqueSignedQ16      : Int
  twinDriftQ16         : Nat
  stepEnergyDeltaQ16   : Int
  imminentLethal       : Bool
  emsEtaExceedsWindow  : Bool
  secondOpinionQuorum  : Bool
  privacyRedacted      : Bool
  deriving Repr, DecidableEq

def hasFault (st : GateState) (inp : StepInput) : Bool :=
  let fForce   := signedWindowViolation inp.normalForceSignedQ16 (maxForceForProfile inp.patientProfile)
  let fShear   := signedWindowViolation inp.tissueShearSignedQ16 (maxShearForProfile inp.patientProfile)
  let fPress   := nonNegPressureViolation inp.hemostaticPressQ16 (maxPressForProfile inp.patientProfile)
  let fTorque  := signedWindowViolation inp.torqueSignedQ16 MAX_TORQUE_Q16
  let fDrift   := decide (inp.twinDriftQ16 > MAX_DRIFT_Q16)
  let fPass    := decide (inp.stepEnergyDeltaQ16 > st.tankQ16)
  let t3Ok     := inp.imminentLethal && inp.emsEtaExceedsWindow && inp.secondOpinionQuorum
  let fTier0   := (inp.requestedTier == 0)
  let fTier4   := decide (inp.requestedTier >= 4)
  let fTier3   := (inp.requestedTier == 3) && (!t3Ok)
  let fTier2   := (inp.requestedTier == 2) && (!inp.secondOpinionQuorum)
  let fPrivacy := !inp.privacyRedacted
  fForce || fShear || fPress || fTorque || fDrift || fPass || fTier0 || fTier4 || fTier3 || fTier2 || fPrivacy || st.faultLatched

def clampTank (raw : Int) : Int :=
  if raw < 0 then 0
  else if raw > TANK_MAX_Q16 then TANK_MAX_Q16
  else raw

def stepGate (st : GateState) (inp : StepInput) : GateState :=
  if hasFault st inp then
    if st.faultLatched then
      { st with
        cycleCounter  := st.cycleCounter + 1
        actEn         := 0
        permittedTier := 0
        forceSafeQ16  := 0
        torqueSafeQ16 := 0
        tier3SluiceEn := false }
    else
      { st with
        cycleCounter   := st.cycleCounter + 1
        actEn          := 0
        permittedTier  := 0
        forceSafeQ16   := 0
        torqueSafeQ16  := 0
        tier3SluiceEn  := false
        faultLatched   := true
        faultMask      := 1
        dolphinBankSel := 1
        snapFault      := 1
        snapForceQ16   := inp.normalForceSignedQ16
        snapCycle      := st.cycleCounter }
  else
    { st with
      cycleCounter  := st.cycleCounter + 1
      actEn         := 2
      permittedTier := inp.requestedTier
      forceSafeQ16  := inp.normalForceSignedQ16
      torqueSafeQ16 := inp.torqueSignedQ16
      tier3SluiceEn := (inp.requestedTier == 3)
      tankQ16       := clampTank (st.tankQ16 - inp.stepEnergyDeltaQ16) }

theorem thm_tier0_invalid_request_vetoed (st : GateState) (inp : StepInput)
    (h : inp.requestedTier = 0) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).permittedTier = 0 ∧ (stepGate st inp).tier3SluiceEn = false ∧ (stepGate st inp).faultLatched = true := by
  have hf : hasFault st inp = true := by
    simp [hasFault, h]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_tier4_elective_surgery_unconditionally_locked (st : GateState) (inp : StepInput)
    (h : inp.requestedTier >= 4) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).permittedTier = 0 ∧ (stepGate st inp).tier3SluiceEn = false := by
  have hf : hasFault st inp = true := by
    simp [hasFault, h]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_tier3_statutory_necessity_requires_lethal_peril (st : GateState) (inp : StepInput)
    (hTier : inp.requestedTier = 3) (hNoLethal : inp.imminentLethal = false) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).tier3SluiceEn = false := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hTier, hNoLethal]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_tier3_statutory_necessity_requires_ems_delay (st : GateState) (inp : StepInput)
    (hTier : inp.requestedTier = 3) (hEmsNear : inp.emsEtaExceedsWindow = false) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).tier3SluiceEn = false := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hTier, hEmsNear]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_tier3_statutory_necessity_requires_second_opinion (st : GateState) (inp : StepInput)
    (hTier : inp.requestedTier = 3) (hNoQuorum : inp.secondOpinionQuorum = false) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).tier3SluiceEn = false := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hTier, hNoQuorum]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_tier2_stabilization_requires_second_opinion (st : GateState) (inp : StepInput)
    (hTier : inp.requestedTier = 2) (hNoQuorum : inp.secondOpinionQuorum = false) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).permittedTier = 0 := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hTier, hNoQuorum]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_pediatric_kindergarten_160n_force_cap (st : GateState) (inp : StepInput)
    (hProf : inp.patientProfile = 1)
    (hForce : signedWindowViolation inp.normalForceSignedQ16 FORCE_PEDIATRIC_MAX_Q16 = true) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).forceSafeQ16 = 0 := by
  have hf : hasFault st inp = true := by
    simp [hasFault, maxForceForProfile, hProf, hForce]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_geriatric_nursing_home_340n_force_cap (st : GateState) (inp : StepInput)
    (hProf : inp.patientProfile = 2)
    (hForce : signedWindowViolation inp.normalForceSignedQ16 FORCE_GERIATRIC_MAX_Q16 = true) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).forceSafeQ16 = 0 := by
  have hf : hasFault st inp = true := by
    simp [hasFault, maxForceForProfile, hProf, hForce]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_adult_550n_force_cap (st : GateState) (inp : StepInput)
    (hProf : inp.patientProfile = 0)
    (hForce : signedWindowViolation inp.normalForceSignedQ16 FORCE_ADULT_MAX_Q16 = true) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).forceSafeQ16 = 0 := by
  have hf : hasFault st inp = true := by
    simp [hasFault, maxForceForProfile, hProf, hForce]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_soft_tissue_shear_anti_tearing_veto (st : GateState) (inp : StepInput)
    (hShear : signedWindowViolation inp.tissueShearSignedQ16 (maxShearForProfile inp.patientProfile) = true) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).forceSafeQ16 = 0 ∧ (stepGate st inp).torqueSafeQ16 = 0 := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hShear]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_hemostatic_cuff_pressure_necrosis_or_neg_veto (st : GateState) (inp : StepInput)
    (hPress : nonNegPressureViolation inp.hemostaticPressQ16 (maxPressForProfile inp.patientProfile) = true) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).forceSafeQ16 = 0 := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hPress]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_over_torque_deterministic_cutoff (st : GateState) (inp : StepInput)
    (hTq : signedWindowViolation inp.torqueSignedQ16 MAX_TORQUE_Q16 = true) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).torqueSafeQ16 = 0 := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hTq]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_passivity_breach_cutoff (st : GateState) (inp : StepInput)
    (hPass : inp.stepEnergyDeltaQ16 > st.tankQ16) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).forceSafeQ16 = 0 ∧ (stepGate st inp).torqueSafeQ16 = 0 ∧ (stepGate st inp).faultLatched = true := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hPass]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_int32_min_any_channel_all_profiles_vetoed (st : GateState) (inp : StepInput)
    (hMin : inp.normalForceSignedQ16 = -2147483648 ∨
            inp.tissueShearSignedQ16 = -2147483648 ∨
            inp.hemostaticPressQ16 = -2147483648 ∨
            inp.torqueSignedQ16 = -2147483648) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).forceSafeQ16 = 0 ∧ (stepGate st inp).torqueSafeQ16 = 0 ∧ (stepGate st inp).tier3SluiceEn = false := by
  have hf : hasFault st inp = true := by
    rcases hMin with hF | hS | hP | hT
    · by_cases p1 : inp.patientProfile == 1
      · simp [hasFault, maxForceForProfile, signedWindowViolation, FORCE_PEDIATRIC_MAX_Q16, p1, hF]
      · by_cases p2 : inp.patientProfile == 2
        · simp [hasFault, maxForceForProfile, signedWindowViolation, FORCE_GERIATRIC_MAX_Q16, p1, p2, hF]
        · by_cases p3 : inp.patientProfile == 3
          · simp [hasFault, maxForceForProfile, signedWindowViolation, FORCE_ROBOT_MAX_Q16, p1, p2, p3, hF]
          · simp [hasFault, maxForceForProfile, signedWindowViolation, FORCE_ADULT_MAX_Q16, p1, p2, p3, hF]
    · by_cases p1 : inp.patientProfile == 1
      · simp [hasFault, maxShearForProfile, signedWindowViolation, SHEAR_FRAGILE_MAX_Q16, p1, hS]
      · by_cases p2 : inp.patientProfile == 2
        · simp [hasFault, maxShearForProfile, signedWindowViolation, SHEAR_FRAGILE_MAX_Q16, p1, p2, hS]
        · by_cases p3 : inp.patientProfile == 3
          · simp [hasFault, maxShearForProfile, signedWindowViolation, SHEAR_ROBOT_MAX_Q16, p1, p2, p3, hS]
          · simp [hasFault, maxShearForProfile, signedWindowViolation, SHEAR_ADULT_MAX_Q16, p1, p2, p3, hS]
    · simp [hasFault, nonNegPressureViolation, hP]
    · simp [hasFault, signedWindowViolation, MAX_TORQUE_Q16, hT]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_dual_solver_drift_cutoff (st : GateState) (inp : StepInput)
    (hDr : inp.twinDriftQ16 > MAX_DRIFT_Q16) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).forceSafeQ16 = 0 := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hDr]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_intimacy_privacy_unredacted_veto (st : GateState) (inp : StepInput)
    (hPriv : inp.privacyRedacted = false) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).permittedTier = 0 := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hPriv]
  by_cases hl : st.faultLatched
  · simp [stepGate, hf, hl]
  · simp [stepGate, hf, hl]

theorem thm_latched_fault_stays_vetoed (st : GateState) (inp : StepInput)
    (hLat : st.faultLatched = true) :
    (stepGate st inp).actEn = 0 ∧ (stepGate st inp).tier3SluiceEn = false ∧ (stepGate st inp).faultLatched = true := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hLat]
  simp [stepGate, hf, hLat]

theorem thm_dolphin_diagnostic_freeze_invariant (st : GateState) (inp : StepInput)
    (hLat : st.faultLatched = true) :
    (stepGate st inp).snapForceQ16 = st.snapForceQ16 ∧
    (stepGate st inp).snapFault = st.snapFault ∧
    (stepGate st inp).snapCycle = st.snapCycle ∧
    (stepGate st inp).dolphinBankSel = st.dolphinBankSel := by
  have hf : hasFault st inp = true := by
    simp [hasFault, hLat]
  simp [stepGate, hf, hLat]

#print axioms thm_tier0_invalid_request_vetoed
#print axioms thm_tier4_elective_surgery_unconditionally_locked
#print axioms thm_tier3_statutory_necessity_requires_lethal_peril
#print axioms thm_tier3_statutory_necessity_requires_ems_delay
#print axioms thm_tier3_statutory_necessity_requires_second_opinion
#print axioms thm_tier2_stabilization_requires_second_opinion
#print axioms thm_pediatric_kindergarten_160n_force_cap
#print axioms thm_geriatric_nursing_home_340n_force_cap
#print axioms thm_adult_550n_force_cap
#print axioms thm_soft_tissue_shear_anti_tearing_veto
#print axioms thm_hemostatic_cuff_pressure_necrosis_or_neg_veto
#print axioms thm_over_torque_deterministic_cutoff
#print axioms thm_passivity_breach_cutoff
#print axioms thm_int32_min_any_channel_all_profiles_vetoed
#print axioms thm_dual_solver_drift_cutoff
#print axioms thm_intimacy_privacy_unredacted_veto
#print axioms thm_latched_fault_stays_vetoed
#print axioms thm_dolphin_diagnostic_freeze_invariant

end PQMS.UniversalFirstResponderV5
