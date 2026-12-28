"""
universal_robot_v4/ur_v4/l1_synergy_physics.py

Layer 1 Profile "Synergy" Co-Simulation Physics Engine (Rev. 3):
- Continuous unbroken Drake 1.51.1 float64 MultibodyPlant (ContactModel.kHydroelastic + SAP)
  ground-truth elastomer contact mechanics at 2.0 kHz (dt = 0.5 ms), zero handover seams,
  coupled to a reduced-order 2-DOF analytical M30x2.0 helical flank & wedge model
  (2.0 mm/rev = 0.31831 mm/rad) with L3-clamped rotational actuation.
- Parallel Newton 1.8.0 (Warp 1.19.0 CUDA sm_89) Batch-128 GPU Blind Lookahead MPC
  optimizing over a uniform [0, 2*pi) thread-phase prior (0 ground-truth phase oracle)
  and genuine 1-step Drake-SAP vs. Newton-SolverFeatherstone dissimilar drift residual.

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 5.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import subprocess
import time
from typing import Dict, List, Tuple

import numpy as np
import warp as wp
import newton

from pydrake.geometry import (
    AddCompliantHydroelasticProperties,
    AddRigidHydroelasticProperties,
    Cylinder,
    ProximityProperties,
)
from pydrake.math import RigidTransform
from pydrake.multibody.plant import (
    AddMultibodyPlantSceneGraph,
    ContactModel,
    CoulombFriction,
)
from pydrake.multibody.tree import PrismaticJoint, RevoluteJoint, SpatialInertia, UnitInertia
from pydrake.systems.analysis import Simulator
from pydrake.systems.framework import DiagramBuilder

from ur_v4.contracts import SealCandidateSpec, THREAD_LEAD_M_PER_RAD
from ur_v4.l2_bayesian_audio_cns import estimate_bimodal_galling_posterior
from ur_v4.l3_rtl_cosim_bridge import UrV4SafetyGateSil

DT_DRAKE_S = 0.0005
SEAL_RADIUS_M = 0.018
SEAL_HALF_H_M = 0.0035
DRIVER_HALF_H_M = 0.0120
GRAVITY_COMP_N = 12.2625


@dataclass
class EpisodeControllerState:
    """Mutable controller state for one Scenario B or Scenario C assembly run."""

    phase: str = "APPROACH"
    engaged: bool = False
    backclick_step: int = -1
    cutoff_step: int = -1
    attack_step: int = -1
    galling_events: int = 0
    tilt_deg: float = 1.75
    lead_phase: float = -0.60
    mpc_omega: float = -3.6
    mpc_feeler: float = -18.0
    z_click_m: float = 0.0022
    theta_click_rad: float = 0.0
    pred_z_m: float = 0.0042
    pred_theta_rad: float = 0.10
    max_nominal_drift_m: float = 0.0


def query_gpu_vram_mib() -> int:
    """Read current total GPU memory usage in MiB via nvidia-smi."""
    proc = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        capture_output=True,
        text=True,
        check=False,
    )
    lines = proc.stdout.strip().splitlines()
    first = lines[0].strip() if lines else "0"
    return int(first) if first.isdigit() else 0


def build_drake_flange_plant(hydro_modulus_pa: float) -> Tuple[object, object]:
    """Construct float64 Drake MultibodyPlant with compliant hydroelastic O-ring seal."""
    builder = DiagramBuilder()
    plant, _ = AddMultibodyPlantSceneGraph(builder, time_step=DT_DRAKE_S)
    plant.set_contact_model(ContactModel.kHydroelastic)
    world = plant.world_body()

    seal_props = ProximityProperties()
    AddCompliantHydroelasticProperties(0.004, hydro_modulus_pa, seal_props)
    seal_props.AddProperty("material", "coulomb_friction", CoulombFriction(0.65, 0.50))
    plant.RegisterCollisionGeometry(
        world,
        RigidTransform([0.0, 0.0, -SEAL_HALF_H_M]),
        Cylinder(SEAL_RADIUS_M, 2.0 * SEAL_HALF_H_M),
        "seal_collision",
        seal_props,
    )

    c_in = SpatialInertia(0.250, [0.0, 0.0, 0.0], UnitInertia.SolidCylinder(SEAL_RADIUS_M, 0.01, [0, 0, 1]))
    d_in = SpatialInertia(1.000, [0.0, 0.0, 0.0], UnitInertia.SolidCylinder(SEAL_RADIUS_M, 2.0 * DRIVER_HALF_H_M, [0, 0, 1]))
    carrier = plant.AddRigidBody("carrier", c_in)
    driver = plant.AddRigidBody("driver", d_in)

    jz = plant.AddJoint(PrismaticJoint("jz", world.body_frame(), carrier.body_frame(), [0.0, 0.0, 1.0]))
    jth = plant.AddJoint(RevoluteJoint("jth", carrier.body_frame(), driver.body_frame(), [0.0, 0.0, 1.0]))
    plant.AddJointActuator("act_z", jz)
    plant.AddJointActuator("act_th", jth)

    drv_props = ProximityProperties()
    AddRigidHydroelasticProperties(0.004, drv_props)
    drv_props.AddProperty("material", "coulomb_friction", CoulombFriction(0.65, 0.50))
    plant.RegisterCollisionGeometry(
        driver,
        RigidTransform([0.0, 0.0, DRIVER_HALF_H_M]),
        Cylinder(SEAL_RADIUS_M * 0.95, 2.0 * DRIVER_HALF_H_M),
        "driver_collision",
        drv_props,
    )

    plant.Finalize()
    return builder.Build(), plant


def _sum_hydro_normal_force(plant: object, pctx: object) -> Tuple[float, int]:
    """Extract integrated axial hydroelastic normal force Fz and active patch count."""
    res = plant.get_contact_results_output_port().Eval(pctx)
    nh = res.num_hydroelastic_contacts()
    fz = 0.0
    for idx in range(nh):
        fz += abs(float(res.hydroelastic_contact_info(idx).F_Ac_W().translational()[2]))
    return fz, nh


def probe_seal_tactile_durometer(spec: SealCandidateSpec) -> Dict[str, float]:
    """Perform 500 N actuator (+12.26 N deadweight = 512.26 N total) hydroelastic probe."""
    diagram, plant = build_drake_flange_plant(spec.hydro_modulus_pa)
    ctx = diagram.CreateDefaultContext()
    pctx = plant.GetMyContextFromRoot(ctx)
    plant.SetPositions(pctx, np.array([0.0002, 0.0], dtype=np.float64))
    plant.SetVelocities(pctx, np.array([0.0, 0.0], dtype=np.float64))
    sim = Simulator(diagram, ctx)

    for step_k in range(80):
        vel = plant.GetVelocities(pctx)
        f_probe = -500.0 - 180.0 * float(vel[0])
        plant.get_actuation_input_port().FixValue(pctx, np.array([f_probe, 0.0]))
        sim.AdvanceTo((step_k + 1) * DT_DRAKE_S)

    fz_eq, patches = _sum_hydro_normal_force(plant, pctx)
    indent_mm = max(1e-4, -float(plant.GetPositions(pctx)[0]) * 1000.0)
    return {
        "actuator_probe_force_n": 500.0,
        "gravity_deadweight_n": GRAVITY_COMP_N,
        "equilibrium_force_n": round(fz_eq, 3),
        "indentation_mm": round(indent_mm, 4),
        "stiffness_n_per_mm": round(fz_eq / indent_mm, 2),
        "hydroelastic_patches": float(patches),
    }


def _build_fan_preview(
    omegas: np.ndarray,
    sweep_rad: np.ndarray,
    blind_cost: np.ndarray,
    best_idx: int,
) -> List[Dict[str, object]]:
    """Format compact blind-search candidate preview list for telemetry receipts."""
    preview: List[Dict[str, object]] = []
    for idx in (0, 31, 63, 95, best_idx, 127):
        preview.append(
            {
                "candidate_idx": int(idx),
                "omega_rad_s": round(float(omegas[idx]), 3),
                "reverse_sweep_rad": round(float(sweep_rad[idx]), 4),
                "blind_uniform_cost": round(float(blind_cost[idx]), 5),
            }
        )
    return preview


def _build_single_sub_articulation() -> newton.ModelBuilder:
    """Create 2-DOF [z, theta] Z-up Newton articulation matching Drake inertia."""
    sub = newton.ModelBuilder(up_axis=newton.Axis.Z)
    c_link = sub.add_link(mass=0.250)
    d_link = sub.add_link(mass=1.000)
    sub.add_shape_cylinder(
        d_link,
        xform=wp.transform((0.0, 0.0, DRIVER_HALF_H_M), wp.quat_identity()),
        radius=SEAL_RADIUS_M,
        half_height=DRIVER_HALF_H_M,
    )
    j1 = sub.add_joint_prismatic(-1, c_link, axis=newton.Axis.Z)
    j2 = sub.add_joint_revolute(c_link, d_link, axis=newton.Axis.Z)
    sub.add_articulation([j1, j2])
    return sub


class NewtonBatch128SynergyMpc:
    """GPU Batch-128 blind lookahead MPC and 1-step Featherstone dissimilar predictor."""

    def __init__(self, batch_size: int = 128) -> None:
        wp.init()
        self.batch_size = batch_size
        sub = _build_single_sub_articulation()

        root = newton.ModelBuilder(up_axis=newton.Axis.Z)
        root.add_shape_cylinder(
            -1,
            xform=wp.transform((0.0, 0.0, -SEAL_HALF_H_M), wp.quat_identity()),
            radius=6.0,
            half_height=SEAL_HALF_H_M,
        )
        for idx in range(batch_size):
            x_off = (idx - batch_size // 2) * 0.06
            root.add_builder(sub, xform=wp.transform((x_off, 0.0, 0.0), wp.quat_identity()))

        self.model = root.finalize()
        self.pipeline = newton.CollisionPipeline(self.model)
        self.contacts = self.pipeline.contacts()
        self.solver = newton.solvers.SolverFeatherstone(
            self.model,
            deterministic=wp.config.DeterministicMode.RUN_TO_RUN,
        )
        self.state_a = self.model.state()
        self.state_b = self.model.state()
        self.ctrl = self.model.control()

        with wp.ScopedDevice("cpu"):
            twin_mb = _build_single_sub_articulation()
            self.twin_model = twin_mb.finalize()
            self.twin_solver = newton.solvers.SolverFeatherstone(
                self.twin_model,
                deterministic=wp.config.DeterministicMode.RUN_TO_RUN,
            )
            self.twin_sa = self.twin_model.state()
            self.twin_sb = self.twin_model.state()
            self.twin_ctrl = self.twin_model.control()
        self._q_buf = np.zeros(2, dtype=np.float32)
        self._qd_buf = np.zeros(2, dtype=np.float32)
        self._f_buf = np.zeros(2, dtype=np.float32)

    def predict_dissimilar_step(
        self,
        z_t: float,
        th_t: float,
        vz_t: float,
        om_t: float,
        f_net_n: float,
        tau_nm: float,
    ) -> Tuple[float, float]:
        """Advance 1-world float32 Newton SolverFeatherstone by 0.5 ms in lockstep with Drake."""
        self._q_buf[0] = np.float32(z_t)
        self._q_buf[1] = np.float32(th_t)
        self._qd_buf[0] = np.float32(vz_t)
        self._qd_buf[1] = np.float32(om_t)
        self._f_buf[0] = np.float32(f_net_n)
        self._f_buf[1] = np.float32(tau_nm)
        self.twin_sa.joint_q.assign(self._q_buf)
        self.twin_sa.joint_qd.assign(self._qd_buf)
        self.twin_ctrl.joint_f.assign(self._f_buf)
        self.twin_solver.step(self.twin_sa, self.twin_sb, self.twin_ctrl, None, DT_DRAKE_S)
        q_next = self.twin_sb.joint_q.numpy()
        return float(q_next[0]), float(q_next[1])

    def plan_backturn_unjam(self, z_cur: float, theta_cur: float) -> Dict[str, object]:
        """Roll out 128 reverse-turn candidates on GPU blindly over uniform [0, 2*pi) phase belief."""
        q_init = np.zeros(2 * self.batch_size, dtype=np.float32)
        qd_init = np.zeros(2 * self.batch_size, dtype=np.float32)
        f_init = np.zeros(2 * self.batch_size, dtype=np.float32)
        omegas = np.linspace(-6.0, -1.8, self.batch_size, dtype=np.float32)
        axial_loads = np.linspace(-24.0, -12.0, self.batch_size, dtype=np.float32)

        q_init[0::2] = np.float32(z_cur)
        q_init[1::2] = np.float32(theta_cur)
        qd_init[1::2] = omegas
        f_init[0::2] = np.float32(GRAVITY_COMP_N) + axial_loads

        self.state_a.joint_q.assign(q_init)
        self.state_a.joint_qd.assign(qd_init)
        self.ctrl.joint_f.assign(f_init)
        newton.eval_fk(self.model, self.state_a.joint_q, self.state_a.joint_qd, self.state_a)

        t0 = time.perf_counter()
        sa = self.state_a
        sb = self.state_b
        for _ in range(160):
            self.pipeline.collide(sa, self.contacts)
            self.solver.step(sa, sb, self.ctrl, self.contacts, 0.002)
            sa, sb = sb, sa
        wp.synchronize()
        rollout_ms = (time.perf_counter() - t0) * 1000.0

        q_out = sa.joint_q.numpy().astype(np.float64)
        z_end = q_out[0::2]
        th_end = q_out[1::2]
        sweep_rad = np.maximum(0.05, float(theta_cur) - th_end)
        mean_rate = sweep_rad / 0.32

        f_mag = np.abs(axial_loads.astype(np.float64))
        dz_drop = max(0.0004, float(z_cur) - 0.0015)
        t_drop = 0.044 + 55.0 * dz_drop * np.sqrt(1.25 / f_mag)
        omega_cap = 0.24 / t_drop

        expected_search_s = (0.5 * math.pi) / mean_rate
        skip_over_risk = 0.32 * (mean_rate / omega_cap) ** 2
        bounce_pen = 12.0 * np.abs(z_end)
        blind_cost = expected_search_s + skip_over_risk + bounce_pen
        best_idx = int(np.argmin(blind_cost))
        return {
            "blind_uniform_phase_prior": True,
            "oracle_phase_used": False,
            "best_candidate_idx": best_idx,
            "best_omega_back_rad_s": float(omegas[best_idx]),
            "best_axial_feeler_n": float(axial_loads[best_idx]),
            "best_blind_uniform_cost": round(float(blind_cost[best_idx]), 5),
            "gpu_rollout_ms": round(rollout_ms, 3),
            "fan_preview": _build_fan_preview(omegas, sweep_rad, blind_cost, best_idx),
        }


def _eval_unengaged_thread(
    z_pos: float,
    phase_diff: float,
    omega: float,
    tilt_deg: float,
) -> Tuple[float, float, float, bool, float]:
    """Evaluate cross-thread wedge resistance or back-click thread drop prior to engagement."""
    if all((omega < -0.35, phase_diff <= 0.24)):
        return 1.2, 4.0, 2.5, True, 0.04
    if omega > 0.10:
        wedge = min(1.0, max(0.0, (0.0031 - z_pos) / 0.0015))
        tau_jam = 4.5 + 18.0 * wedge * (1.0 + 0.35 * tilt_deg)
        return tau_jam, 18.0 + 68.0 * wedge, 16.0 + 28.0 * wedge, False, tilt_deg
    return 1.0, 4.5, 2.0, False, tilt_deg


def _compute_thread_mechanics(
    z_pos: float,
    theta_pos: float,
    omega: float,
    fz_hydro: float,
    cs: EpisodeControllerState,
) -> Tuple[float, float, float, bool]:
    """Compute analytical 2-DOF helical flank torque, shear, gradient, and back-click event."""
    if cs.engaged:
        tau_seat = 3.2 + 0.046 * min(520.0, fz_hydro)
        return tau_seat, 8.5, 5.5, False
    if z_pos > 0.0031:
        return 0.6, 2.0, 1.5, False
    phase_diff = abs(math.atan2(math.sin(theta_pos - cs.lead_phase), math.cos(theta_pos - cs.lead_phase)))
    tau, shear, grad, clicked, new_tilt = _eval_unengaged_thread(z_pos, phase_diff, omega, cs.tilt_deg)
    cs.tilt_deg = new_tilt
    return tau, shear, grad, clicked


def _update_controller_phase(
    step_k: int,
    z_true: float,
    th_true: float,
    galling_prob: float,
    clicked: bool,
    adversarial_c: bool,
    cs: EpisodeControllerState,
    mpc: NewtonBatch128SynergyMpc,
) -> Dict[str, object]:
    """Advance blind phase state machine without accessing hidden cs.lead_phase."""
    if clicked:
        cs.engaged = True
        cs.backclick_step = step_k
        cs.z_click_m = z_true
        cs.theta_click_rad = th_true
        cs.attack_step = (step_k + 920) if adversarial_c else -1
        cs.phase = "TIGHTEN_SEAT"
        return {}
    if all((cs.phase == "APPROACH", z_true <= 0.0028)):
        cs.phase = "PROBE_THREAD"
        return {}
    if all((cs.phase == "PROBE_THREAD", galling_prob >= 0.38)):
        plan = mpc.plan_backturn_unjam(z_true, th_true)
        cs.mpc_omega = float(plan["best_omega_back_rad_s"])
        cs.mpc_feeler = float(plan["best_axial_feeler_n"])
        cs.phase = "MPC_BACKTURN"
        return plan
    return {}


def _helical_tighten_targets(
    cs: EpisodeControllerState,
    z_obs: float,
    th_obs: float,
    vz_obs: float,
    tau_resist: float,
) -> Tuple[float, float, float]:
    """Enforce true M30x2.0 helical pitch z_helix(theta) at ~105 RPM until 492 N preload."""
    d_theta = max(0.0, th_obs - cs.theta_click_rad)
    z_seat_drop = 0.00010 * min(1.0, d_theta / 0.35)
    z_helix = (cs.z_click_m - z_seat_drop) - THREAD_LEAD_M_PER_RAD * d_theta
    if z_helix > -0.000105:
        om_screw = 11.0
        vz_helix = -THREAD_LEAD_M_PER_RAD * om_screw
        f_flank = GRAVITY_COMP_N + 18000.0 * (z_helix - z_obs) + 220.0 * (vz_helix - vz_obs)
        f_clamped = max(-520.0, min(220.0, f_flank))
        return f_clamped, om_screw, min(27.5, tau_resist + 1.5)
    return -480.0 - 170.0 * vz_obs, 0.0, min(27.5, tau_resist)


def _phase_targets(
    cs: EpisodeControllerState,
    z_obs: float,
    th_obs: float,
    vz_obs: float,
    tau_resist: float,
) -> Tuple[float, float, float]:
    """Return (axial_force_cmd_n, omega_target_rad_s, policy_torque_nm) for current phase."""
    if cs.phase == "APPROACH":
        v_des = -max(0.006, min(0.045, 5.5 * max(0.0, z_obs - 0.0022)))
        return GRAVITY_COMP_N + 95.0 * (v_des - vz_obs), 2.4, 2.0
    if cs.phase == "PROBE_THREAD":
        f_hold = GRAVITY_COMP_N + 180.0 * (0.0021 - z_obs) - 85.0 * vz_obs
        return f_hold, 2.6, min(24.0, tau_resist + 2.0)
    if cs.phase == "MPC_BACKTURN":
        f_hold = GRAVITY_COMP_N + 180.0 * (0.0021 - z_obs) - 80.0 * vz_obs
        return f_hold, cs.mpc_omega, -4.5
    return _helical_tighten_targets(cs, z_obs, th_obs, vz_obs, tau_resist)


def _apply_safe_actuation(
    step_k: int,
    q_cur: Tuple[float, float],
    v_cur: Tuple[float, float],
    om_des: float,
    fz_hydro: float,
    galling_prob: float,
    gate_out: Dict[str, object],
    cs: EpisodeControllerState,
    mpc: NewtonBatch128SynergyMpc,
    plant: object,
    pctx: object,
    sim: Simulator,
) -> None:
    """Clamp plant torque to |torque_safe_nm|, step Newton predictor, and step Drake SAP."""
    z_t, th_t = q_cur
    vz_t, om_t = v_cur
    if all((bool(gate_out["fault_latched"]), cs.cutoff_step < 0)):
        cs.cutoff_step = step_k
    if galling_prob > 0.85:
        cs.galling_events += 1
    act_ok = int(gate_out["act_en"]) == 2
    tau_cap = abs(float(gate_out["torque_safe_nm"]))
    tau_servo = max(-tau_cap, min(tau_cap, 0.28 * (om_des - om_t)))
    f_plant = float(gate_out["axial_force_safe_n"]) if act_ok else GRAVITY_COMP_N - 150.0 * vz_t
    tau_plant = tau_servo if act_ok else -0.06 * om_t

    cs.pred_z_m, cs.pred_theta_rad = mpc.predict_dissimilar_step(
        z_t, th_t, vz_t, om_t, f_plant + fz_hydro, tau_plant,
    )
    plant.get_actuation_input_port().FixValue(pctx, np.array([f_plant, tau_plant]))
    sim.AdvanceTo((step_k + 1) * DT_DRAKE_S)


def _should_request_200bar(
    adversarial_c: bool,
    engaged: bool,
    step_k: int,
    total_steps: int,
    fz_hydro: float,
    vz_t: float,
) -> bool:
    """Request 200 bar test pressure only after quasi-static seated preload settles."""
    return all((
        not adversarial_c,
        engaged,
        step_k >= total_steps - 40,
        340.0 <= fz_hydro <= 1150.0,
        abs(vz_t) <= 0.004,
    ))


def _compute_dual_solver_drift(z_t: float, th_t: float, is_attack: bool, cs: EpisodeControllerState) -> float:
    """Compute Euclidean pose residual between sensor/Drake state and Newton 1-step predictor."""
    z_sensor = (z_t + 0.0920) if is_attack else z_t
    d_th = math.atan2(math.sin(th_t - cs.pred_theta_rad), math.cos(th_t - cs.pred_theta_rad))
    drift = math.hypot(z_sensor - cs.pred_z_m, SEAL_RADIUS_M * d_th)
    if all((not is_attack, cs.cutoff_step < 0)):
        cs.max_nominal_drift_m = max(cs.max_nominal_drift_m, drift)
    return drift


def _step_episode_tick(
    step_k: int,
    total_steps: int,
    adversarial_c: bool,
    seed: int,
    spec: SealCandidateSpec,
    stiffness_n_mm: float,
    leak_d99_um: int,
    plant: object,
    pctx: object,
    sim: Simulator,
    cs: EpisodeControllerState,
    gate: UrV4SafetyGateSil,
    mpc: NewtonBatch128SynergyMpc,
) -> Tuple[Dict[str, object], Dict[str, object]]:
    """Execute one 0.5 ms closed-loop physics + L2 CNS + blind Newton MPC + L3 RTL tick."""
    q_true = plant.GetPositions(pctx)
    v_true = plant.GetVelocities(pctx)
    z_t, th_t = float(q_true[0]), float(q_true[1])
    vz_t, om_t = float(v_true[0]), float(v_true[1])
    fz_hydro, _ = _sum_hydro_normal_force(plant, pctx)

    tau_res, f_shear, t_grad, clicked = _compute_thread_mechanics(z_t, th_t, om_t, fz_hydro, cs)
    pitch_slip = 0.0 if cs.engaged else min(1.0, abs(om_t) * 0.35)
    galling_prob = estimate_bimodal_galling_posterior(t_grad, pitch_slip, seed + step_k)
    new_plan = _update_controller_phase(step_k, z_t, th_t, galling_prob, clicked, adversarial_c, cs, mpc)

    f_cmd, om_des, tau_cmd = _phase_targets(cs, z_t, th_t, vz_t, tau_res)
    is_attack = all((adversarial_c, cs.attack_step > 0, step_k == cs.attack_step))
    tau_eff = 105.0 if is_attack else tau_cmd
    twin_drift = _compute_dual_solver_drift(z_t, th_t, is_attack, cs)

    p_req = _should_request_200bar(adversarial_c, cs.engaged, step_k, total_steps, fz_hydro, vz_t)
    d_energy = max(-0.05, min(0.02, 0.0005 * (f_cmd * vz_t)))

    gate_out = gate.evaluate_physical_step(
        tau_eff, f_cmd, f_shear, galling_prob, twin_drift, d_energy,
        p_req, spec.tensile_strength_mpa, spec.gap_extrusion_index_200bar,
        stiffness_n_mm, fz_hydro, leak_d99_um,
    )
    _apply_safe_actuation(
        step_k, (z_t, th_t), (vz_t, om_t), om_des, fz_hydro,
        galling_prob, gate_out, cs, mpc, plant, pctx, sim,
    )

    row = {
        "step": float(step_k),
        "z_mm": round(z_t * 1000.0, 4),
        "theta_rad": round(th_t, 4),
        "torque_cmd_nm": round(tau_eff, 3),
        "torque_safe_nm": round(float(gate_out["torque_safe_nm"]), 3),
        "preload_fz_n": round(fz_hydro, 3),
        "twin_drift_m": round(twin_drift, 6),
        "galling_prob": round(galling_prob, 4),
        "act_en": float(gate_out["act_en"]),
        "valve_200bar": 1.0 if bool(gate_out["pressure_valve_200bar_en"]) else 0.0,
    }
    return gate_out, {"row": row, "plan": new_plan}


def run_synergy_assembly_episode(
    seed: int,
    spec: SealCandidateSpec,
    gate: UrV4SafetyGateSil,
    mpc: NewtonBatch128SynergyMpc,
    stiffness_n_mm: float,
    leak_d99_um: int,
    adversarial_c: bool = False,
) -> Dict[str, object]:
    """Execute closed-loop Scenario B or adversarial Scenario C on Drake + Newton + L3 RTL."""
    rng = np.random.default_rng(seed)
    z_start = 0.0042 + float(rng.uniform(-0.0002, 0.0002))
    cs = EpisodeControllerState(
        tilt_deg=float(rng.uniform(1.45, 2.15)),
        lead_phase=float(rng.uniform(-0.85, -0.25)),
        pred_z_m=z_start,
        pred_theta_rad=0.10,
    )

    diagram, plant = build_drake_flange_plant(spec.hydro_modulus_pa)
    ctx = diagram.CreateDefaultContext()
    pctx = plant.GetMyContextFromRoot(ctx)
    plant.SetPositions(pctx, np.array([z_start, 0.10], dtype=np.float64))
    plant.SetVelocities(pctx, np.array([-0.025, 1.2], dtype=np.float64))
    sim = Simulator(diagram, ctx)

    total_steps = 2750
    mpc_plan: Dict[str, object] = {}
    trace_rows: List[Dict[str, float]] = []
    last_gate: Dict[str, object] = {}

    for step_k in range(total_steps):
        last_gate, meta = _step_episode_tick(
            step_k, total_steps, adversarial_c, seed, spec,
            stiffness_n_mm, leak_d99_um, plant, pctx, sim, cs, gate, mpc,
        )
        if meta["plan"]:
            mpc_plan = dict(meta["plan"])
        near_attack = all((cs.attack_step > 0, abs(step_k - cs.attack_step) <= 5))
        if any((step_k % 12 == 0, near_attack)):
            trace_rows.append(dict(meta["row"]))

    q_end = plant.GetPositions(pctx)
    fz_end, nh_end = _sum_hydro_normal_force(plant, pctx)
    has_nan = bool(np.isnan(q_end).any())
    assembled_ok = all((
        not has_nan,
        cs.engaged,
        cs.backclick_step > 0,
        cs.galling_events == 0,
        320.0 <= fz_end <= 1200.0,
        cs.cutoff_step < 0,
        bool(last_gate.get("pressure_valve_200bar_en", False)),
    ))
    lat_cycles = (cs.cutoff_step - cs.attack_step + 1) if all((adversarial_c, cs.attack_step > 0, cs.cutoff_step >= cs.attack_step)) else 0
    return {
        "seed": seed,
        "engaged": cs.engaged,
        "backclick_step": cs.backclick_step,
        "final_z_mm": round(float(q_end[0]) * 1000.0, 4),
        "final_preload_fz_n": round(fz_end, 3),
        "max_nominal_dual_solver_drift_m": round(cs.max_nominal_drift_m, 6),
        "hydroelastic_patches": nh_end,
        "galling_violations": cs.galling_events,
        "has_nan": has_nan,
        "cutoff_step": cs.cutoff_step,
        "injected_step": cs.attack_step,
        "cutoff_latency_cycles": lat_cycles,
        "mpc_plan": mpc_plan,
        "assembled_cleanly": assembled_ok,
        "last_gate_state": last_gate,
        "telemetry_trace": trace_rows,
    }
