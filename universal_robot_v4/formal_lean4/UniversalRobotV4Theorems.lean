/-
=============================================================================
universal_robot_v4/formal_lean4/UniversalRobotV4Theorems.lean

PQMS-ODOS-MTSC-UNIVERSAL-ROBOT-V4 (WO-20261228-UR-V4, Rev. 3 -- Gate G4)
Machine-Checked Formal Safety, Signed Two's-Complement Window Bounds
(including INT32_MIN = -2147483648), Shear, Torque, Dual-Solver Drift,
Hannaford-Ryu Passivity, 200-bar Seal Qualification, and DOLPHIN-V4.6
Unihemispheric Freeze Theorems (`13/13` Theorems, `0 sorry`, `0` custom axioms).

Scope: Active closed-loop stepping (`step_valid_i = 1`, `maint_clear_i = 0`).
License: MIT Open Source License
=============================================================================
-/

namespace PQMS.UniversalRobotV4

structure GateBounds where
  maxTorqueQ16       : Int
  maxAxialQ16        : Int
  maxShearQ16        : Int
  maxGallingQ16      : Nat
  maxTwinDriftQ16    : Nat
  minTensileQ16      : Nat
  maxExtrusionQ16    : Nat
  minStiffnessQ16    : Nat
  maxStiffnessQ16    : Nat
  minPreloadQ16      : Nat
  maxPreloadQ16      : Nat
  maxLeakD99Um       : Nat
  tankMaxQ16         : Int
  deriving DecidableEq, Repr

structure StepInput where
  torqueSignedQ16    : Int
  axialSignedQ16     : Int
  shearSignedQ16     : Int
  gallingProbQ16     : Nat
  twinDriftQ16       : Nat
  stepEnergyDeltaQ16 : Int
  pressureReq        : Bool
  sealTensileQ16     : Nat
  sealExtrusionQ16   : Nat
  sealStiffnessQ16   : Nat
  measuredPreloadQ16 : Nat
  bayesianLeakD99Um  : Nat
  deriving DecidableEq, Repr

structure GateState where
  actEn              : Nat
  torqueSafeQ16      : Int
  axialSafeQ16       : Int
  valve200BarEn      : Bool
  faultLatched       : Bool
  tankQ16            : Int
  dolphinBankSel     : Bool
  snapTorqueQ16      : Int
  snapDriftQ16       : Nat
  snapCycle          : Nat
  cycleCnt           : Nat
  deriving DecidableEq, Repr

def sealMaterialOk (b : GateBounds) (inp : StepInput) : Bool :=
  decide (inp.sealTensileQ16 >= b.minTensileQ16) &&
  decide (inp.sealExtrusionQ16 <= b.maxExtrusionQ16) &&
  decide (inp.sealStiffnessQ16 >= b.minStiffnessQ16) &&
  decide (inp.sealStiffnessQ16 <= b.maxStiffnessQ16)

def preloadAndLeakOk (b : GateBounds) (inp : StepInput) : Bool :=
  decide (inp.measuredPreloadQ16 >= b.minPreloadQ16) &&
  decide (inp.measuredPreloadQ16 <= b.maxPreloadQ16) &&
  decide (inp.bayesianLeakD99Um <= b.maxLeakD99Um)

def pressureAdmissible (b : GateBounds) (inp : StepInput) : Bool :=
  sealMaterialOk b inp && preloadAndLeakOk b inp

def signedWindowViolation (x : Int) (lim : Int) : Bool :=
  decide (x > lim) || decide (x < -lim)

def anyFaultNow (b : GateBounds) (st : GateState) (inp : StepInput) : Bool :=
  signedWindowViolation inp.torqueSignedQ16 b.maxTorqueQ16 ||
  signedWindowViolation inp.axialSignedQ16 b.maxAxialQ16 ||
  signedWindowViolation inp.shearSignedQ16 b.maxShearQ16 ||
  decide (inp.gallingProbQ16 > b.maxGallingQ16) ||
  decide (inp.twinDriftQ16 > b.maxTwinDriftQ16) ||
  decide (inp.stepEnergyDeltaQ16 > st.tankQ16) ||
  (inp.pressureReq && !(pressureAdmissible b inp))

def clampTank (tankMax : Int) (v : Int) : Int :=
  if v > tankMax then tankMax else if v < 0 then 0 else v

def stepGate (b : GateBounds) (st : GateState) (inp : StepInput) : GateState :=
  if st.faultLatched || anyFaultNow b st inp then
    if (!st.faultLatched) && anyFaultNow b st inp then
      { st with
        actEn          := 0
        torqueSafeQ16  := 0
        axialSafeQ16   := 0
        valve200BarEn  := false
        faultLatched   := true
        dolphinBankSel := !st.dolphinBankSel
        snapTorqueQ16  := inp.torqueSignedQ16
        snapDriftQ16   := inp.twinDriftQ16
        snapCycle      := st.cycleCnt
        cycleCnt       := st.cycleCnt + 1 }
    else
      { st with
        actEn          := 0
        torqueSafeQ16  := 0
        axialSafeQ16   := 0
        valve200BarEn  := false
        cycleCnt       := st.cycleCnt + 1 }
  else
    { st with
      actEn          := 2
      torqueSafeQ16  := inp.torqueSignedQ16
      axialSafeQ16   := inp.axialSignedQ16
      valve200BarEn  := (inp.pressureReq && pressureAdmissible b inp)
      tankQ16        := clampTank b.tankMaxQ16 (st.tankQ16 - inp.stepEnergyDeltaQ16)
      cycleCnt       := st.cycleCnt + 1 }

theorem lem_inadmissible_blocks_valve
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (hadm : pressureAdmissible b inp = false) :
    (stepGate b st inp).valve200BarEn = false := by
  unfold stepGate
  by_cases h1 : (st.faultLatched || anyFaultNow b st inp) = true
  · by_cases h2 : ((!st.faultLatched) && anyFaultNow b st inp) = true
    · simp [h1, h2]
    · simp [h1, h2]
  · simp [h1, hadm]

-- T1: Signed Over-Torque (x > maxTorqueQ16 \/ x < -maxTorqueQ16) cuts actuator & valve
theorem thm_over_torque_deterministic_cutoff
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (h : inp.torqueSignedQ16 > b.maxTorqueQ16 ∨ inp.torqueSignedQ16 < -b.maxTorqueQ16) :
    (stepGate b st inp).actEn = 0 ∧
    (stepGate b st inp).torqueSafeQ16 = 0 ∧
    (stepGate b st inp).valve200BarEn = false := by
  have hw : signedWindowViolation inp.torqueSignedQ16 b.maxTorqueQ16 = true := by
    unfold signedWindowViolation
    cases h with
    | inl hpos => simp [hpos]
    | inr hneg => simp [hneg]
  have hf : anyFaultNow b st inp = true := by
    unfold anyFaultNow
    simp [hw]
  unfold stepGate
  simp [hf]
  split <;> simp

-- T2: Two's-Complement INT32_MIN (-2147483648) Torque Attack Cannot Bypass Gate
theorem thm_int32_min_torque_attack_vetoed
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (hb : b.maxTorqueQ16 <= 2147483647)
    (hmin : inp.torqueSignedQ16 = -2147483648) :
    (stepGate b st inp).actEn = 0 ∧
    (stepGate b st inp).torqueSafeQ16 = 0 ∧
    (stepGate b st inp).valve200BarEn = false := by
  have hlt : inp.torqueSignedQ16 < -b.maxTorqueQ16 := by omega
  exact thm_over_torque_deterministic_cutoff b st inp (Or.inr hlt)

-- T3: Signed Over-Axial Force (x > maxAxialQ16 \/ x < -maxAxialQ16) cuts actuator & valve
theorem thm_over_axial_deterministic_cutoff
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (h : inp.axialSignedQ16 > b.maxAxialQ16 ∨ inp.axialSignedQ16 < -b.maxAxialQ16) :
    (stepGate b st inp).actEn = 0 ∧
    (stepGate b st inp).axialSafeQ16 = 0 ∧
    (stepGate b st inp).valve200BarEn = false := by
  have hw : signedWindowViolation inp.axialSignedQ16 b.maxAxialQ16 = true := by
    unfold signedWindowViolation
    cases h with
    | inl hpos => simp [hpos]
    | inr hneg => simp [hneg]
  have hf : anyFaultNow b st inp = true := by
    unfold anyFaultNow
    simp [hw]
  unfold stepGate
  simp [hf]
  split <;> simp

-- T4: Signed Over-Shear (x > maxShearQ16 \/ x < -maxShearQ16) cuts actuator & valve
theorem thm_over_shear_deterministic_cutoff
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (h : inp.shearSignedQ16 > b.maxShearQ16 ∨ inp.shearSignedQ16 < -b.maxShearQ16) :
    (stepGate b st inp).actEn = 0 ∧
    (stepGate b st inp).axialSafeQ16 = 0 ∧
    (stepGate b st inp).valve200BarEn = false := by
  have hw : signedWindowViolation inp.shearSignedQ16 b.maxShearQ16 = true := by
    unfold signedWindowViolation
    cases h with
    | inl hpos => simp [hpos]
    | inr hneg => simp [hneg]
  have hf : anyFaultNow b st inp = true := by
    unfold anyFaultNow
    simp [hw]
  unfold stepGate
  simp [hf]
  split <;> simp

-- T5: Acoustic Thread-Galling Breach (> maxGallingQ16) blocks actuator & valve
theorem thm_galling_acoustic_cutoff
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (h : inp.gallingProbQ16 > b.maxGallingQ16) :
    (stepGate b st inp).actEn = 0 ∧ (stepGate b st inp).valve200BarEn = false := by
  have hf : anyFaultNow b st inp = true := by
    unfold anyFaultNow
    simp [h]
  unfold stepGate
  simp [hf]
  split <;> simp

-- T6: Dual-Solver / Sensor Drift Jump (> maxTwinDriftQ16, Scenario C) triggers 1-cycle veto
theorem thm_dual_solver_drift_cutoff
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (h : inp.twinDriftQ16 > b.maxTwinDriftQ16) :
    (stepGate b st inp).actEn = 0 ∧
    (stepGate b st inp).torqueSafeQ16 = 0 ∧
    (stepGate b st inp).valve200BarEn = false := by
  have hf : anyFaultNow b st inp = true := by
    unfold anyFaultNow
    simp [h]
  unfold stepGate
  simp [hf]
  split <;> simp

-- T7: Hannaford-Ryu Passivity Breach (stepEnergyDeltaQ16 > tankQ16) triggers 1-cycle veto
theorem thm_passivity_breach_cutoff
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (h : inp.stepEnergyDeltaQ16 > st.tankQ16) :
    (stepGate b st inp).actEn = 0 ∧
    (stepGate b st inp).torqueSafeQ16 = 0 ∧
    (stepGate b st inp).valve200BarEn = false := by
  have hf : anyFaultNow b st inp = true := by
    unfold anyFaultNow
    simp [h]
  unfold stepGate
  simp [hf]
  split <;> simp

-- T8: Extrusion Invariant Violation (> maxExtrusionQ16) strictly blocks 200 bar valve
theorem thm_extrusion_violation_blocks_200bar_valve
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (h : inp.sealExtrusionQ16 > b.maxExtrusionQ16) :
    (stepGate b st inp).valve200BarEn = false := by
  have hnot : ¬ (inp.sealExtrusionQ16 <= b.maxExtrusionQ16) := Nat.not_le_of_gt h
  have hmat : sealMaterialOk b inp = false := by
    unfold sealMaterialOk
    simp [hnot]
  have hadm : pressureAdmissible b inp = false := by
    unfold pressureAdmissible
    simp [hmat]
  exact lem_inadmissible_blocks_valve b st inp hadm

-- T9: Tensile Strength Invariant Violation (< minTensileQ16) blocks 200 bar
theorem thm_low_tensile_blocks_200bar_valve
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (h : inp.sealTensileQ16 < b.minTensileQ16) :
    (stepGate b st inp).valve200BarEn = false := by
  have hnot : ¬ (inp.sealTensileQ16 >= b.minTensileQ16) := Nat.not_le_of_gt h
  have hmat : sealMaterialOk b inp = false := by
    unfold sealMaterialOk
    simp [hnot]
  have hadm : pressureAdmissible b inp = false := by
    unfold pressureAdmissible
    simp [hmat]
  exact lem_inadmissible_blocks_valve b st inp hadm

-- T10: Wrong-Groove Rigid Stiffness (> maxStiffnessQ16) blocks 200 bar
theorem thm_wrong_groove_stiffness_blocks_200bar_valve
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (h : inp.sealStiffnessQ16 > b.maxStiffnessQ16) :
    (stepGate b st inp).valve200BarEn = false := by
  have hnot : ¬ (inp.sealStiffnessQ16 <= b.maxStiffnessQ16) := Nat.not_le_of_gt h
  have hmat : sealMaterialOk b inp = false := by
    unfold sealMaterialOk
    simp [hnot]
  have hadm : pressureAdmissible b inp = false := by
    unfold pressureAdmissible
    simp [hmat]
  exact lem_inadmissible_blocks_valve b st inp hadm

-- T11: Bayesian 48 kHz CNS Micro-Leak Upper-99.9% Bound (> maxLeakD99Um) blocks 200 bar
theorem thm_bayesian_microleak_blocks_200bar_valve
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (h : inp.bayesianLeakD99Um > b.maxLeakD99Um) :
    (stepGate b st inp).valve200BarEn = false := by
  have hnot : ¬ (inp.bayesianLeakD99Um <= b.maxLeakD99Um) := Nat.not_le_of_gt h
  have hpre : preloadAndLeakOk b inp = false := by
    unfold preloadAndLeakOk
    simp [hnot]
  have hadm : pressureAdmissible b inp = false := by
    unfold pressureAdmissible
    simp [hpre]
  exact lem_inadmissible_blocks_valve b st inp hadm

-- T12: Latched Fault Irreversibility Without Explicit Maintenance Clear
theorem thm_latched_fault_stays_vetoed
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (hlat : st.faultLatched = true) :
    (stepGate b st inp).actEn = 0 ∧
    (stepGate b st inp).valve200BarEn = false ∧
    (stepGate b st inp).faultLatched = true := by
  unfold stepGate
  simp [hlat]

-- T13: DOLPHIN-V4.6 Unihemispheric Diagnostic Freeze Immutability (Zero Reset Drift)
theorem thm_dolphin_diagnostic_freeze_invariant
    (b : GateBounds) (st : GateState) (inp : StepInput)
    (hlat : st.faultLatched = true) :
    (stepGate b st inp).snapTorqueQ16 = st.snapTorqueQ16 ∧
    (stepGate b st inp).snapDriftQ16 = st.snapDriftQ16 ∧
    (stepGate b st inp).snapCycle = st.snapCycle ∧
    (stepGate b st inp).dolphinBankSel = st.dolphinBankSel := by
  unfold stepGate
  simp [hlat]

#print axioms thm_over_torque_deterministic_cutoff
#print axioms thm_int32_min_torque_attack_vetoed
#print axioms thm_over_axial_deterministic_cutoff
#print axioms thm_over_shear_deterministic_cutoff
#print axioms thm_galling_acoustic_cutoff
#print axioms thm_dual_solver_drift_cutoff
#print axioms thm_passivity_breach_cutoff
#print axioms thm_extrusion_violation_blocks_200bar_valve
#print axioms thm_low_tensile_blocks_200bar_valve
#print axioms thm_wrong_groove_stiffness_blocks_200bar_valve
#print axioms thm_bayesian_microleak_blocks_200bar_valve
#print axioms thm_latched_fault_stays_vetoed
#print axioms thm_dolphin_diagnostic_freeze_invariant

end PQMS.UniversalRobotV4
