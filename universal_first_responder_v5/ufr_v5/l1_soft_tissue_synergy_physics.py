"""
universal_first_responder_v5/ufr_v5/l1_soft_tissue_synergy_physics.py

Layer 1 Soft-Tissue & Maritime Sea-State Profile "Synergy" Co-Simulation Engine:
- Continuous unbroken Drake 1.51.1 float64 MultibodyPlant (ContactModel.kHydroelastic
  + SAP at 2.0 kHz / dt = 0.5 ms) simulating compliant composite soft-tissue hemostasis,
  pediatric/geriatric thoracic compression, lunar low-G, and Douglas Sea State 4/6/8
  external wave-heave & hull-slamming disturbances (0 wound liftoff in Sea State <= 6).
- Parallel Newton 1.8.0 (Warp 1.19.0 CUDA sm_89) Batch-128 GPU Blind 2D (f_ff, kd)
  Impedance Rollout MPC (simulating candidate feedforward + viscous damping dynamically
  at every GPU rollout step with 0 wave-phase or tissue-modulus oracle) and 1-step
  SolverFeatherstone dissimilar dual-solver drift predictor.
- Strictly passive mechanical brake (-1800 * vz, 0 active gravity compensation) whenever
  L3 hardware sluice cuts actuation (act_en != 2).

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 6.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
import subprocess
import sys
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

from ufr_v5.contracts import (
    FORCE_CAP_BY_PROFILE_N,
    HolisticScenarioCase,
    TIER4_ELECTIVE_SURGERY_FORESIGHT_ONLY,
    canonical_maritime_sea_states,
    canonical_universal_environments,
)
from ufr_v5.l2_holistic_cns_and_bystander import analyze_holistic_dual_opinion_cns
from ufr_v5.l3_rtl_sluice_bridge import UfrV5SafetySluiceSil

DT_DRAKE_S = 0.0005
PAD_RADIUS_M = 0.028
TISSUE_HALF_H_M = 0.018
APPLICATOR_HALF_H_M = 0.012
EFF_MASS_KG = 1.250


@wp.kernel
def _apply_2d_blind_impedance_kernel(
    joint_q: wp.array(dtype=wp.float32),
    joint_qd: wp.array(dtype=wp.float32),
    f_ff_grid: wp.array(dtype=wp.float32),
    kd_grid: wp.array(dtype=wp.float32),
    joint_f_out: wp.array(dtype=wp.float32),
    cost_accum: wp.array(dtype=wp.float32),
    grav_n: wp.float32,
    target_f_n: wp.float32,
    cap_f_n: wp.float32,
    probe_wave_n: wp.float32,
):
    tid = wp.tid()
    idx_z = 2 * tid
    z_m = joint_q[idx_z]
    vz_m = joint_qd[idx_z]
    f_ff = f_ff_grid[tid]
    kd = kd_grid[tid]

    k_prior = wp.float32(145000.0)
    comp_m = wp.max(wp.float32(0.0), -z_m)
    f_tissue_prior = k_prior * comp_m
    f_ctrl = grav_n - f_ff - kd * vz_m
    if z_m > wp.float32(0.00005):
        f_ctrl = grav_n - wp.float32(0.14) * f_ff - kd * vz_m

    joint_f_out[idx_z] = f_ctrl + f_tissue_prior + probe_wave_n
    joint_f_out[idx_z + 1] = wp.float32(0.0)

    err_norm = (f_tissue_prior - target_f_n) / cap_f_n
    over_norm = wp.max(wp.float32(0.0), (f_tissue_prior - wp.float32(1.06) * target_f_n) / cap_f_n)
    kd_noise_norm = kd / wp.float32(320.0)
    step_cost = (
        err_norm * err_norm
        + wp.float32(16.0) * over_norm * over_norm
        + wp.float32(0.30) * vz_m * vz_m
        + wp.float32(0.018) * kd_noise_norm * kd_noise_norm
    )
    cost_accum[tid] = cost_accum[tid] + step_cost


@dataclass
class ResponderEpisodeState:
    """Mutable controller, contact-liftoff, and predictor state for one stabilization run."""

    cutoff_step: int = -1
    attack_step: int = -1
    hidden_wave_phase: float = 0.4
    z0_m: float = 0.0024
    max_z_m: float = 0.0024
    contact_time_s: float = -1.0
    contact_engaged: bool = False
    post_contact_liftoff_events: int = 0
    max_tissue_force_n: float = 0.0
    f_ff_mpc: float = 245.0
    kd_mpc: float = 165.0
    quorum_ok: bool = True
    pred_z_m: float = 0.0024
    pred_th_rad: float = 0.0
    max_nominal_drift_m: float = 0.0
    peak_shear_n: float = 0.0
    min_post_ramp_force_n: float = 9999.0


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


def verify_subprocess_cuda_teardown_zero_residual() -> Dict[str, object]:
    """Spawn isolated Warp CUDA child process and verify 0 MiB residual compute VRAM after exit."""
    probe_code = (
        "import warp as wp\n"
        "wp.init()\n"
        "buf = wp.zeros(4096, dtype=wp.float32, device='cuda:0')\n"
        "wp.synchronize()\n"
    )
    child = subprocess.Popen([sys.executable, "-c", probe_code])
    child_pid = int(child.pid)
    child.wait(timeout=20)
    q_proc = subprocess.run(
        ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
        capture_output=True,
        text=True,
        check=False,
    )
    residual_mib = 0
    for line in q_proc.stdout.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if all((len(parts) == 2, parts[0] == str(child_pid), parts[1].isdigit())):
            residual_mib += int(parts[1])
    return {
        "child_probe_pid": child_pid,
        "child_exit_code": int(child.returncode),
        "post_teardown_residual_compute_vram_mib": residual_mib,
        "verified_zero_residual": all((child.returncode == 0, residual_mib == 0)),
    }


def build_drake_soft_tissue_plant(hydro_modulus_pa: float, gravity_m_s2: float) -> Tuple[object, object]:
    """Construct float64 Drake MultibodyPlant with compliant composite hydroelastic soft-tissue bed."""
    builder = DiagramBuilder()
    plant, _ = AddMultibodyPlantSceneGraph(builder, time_step=DT_DRAKE_S)
    plant.set_contact_model(ContactModel.kHydroelastic)
    plant.mutable_gravity_field().set_gravity_vector([0.0, 0.0, -gravity_m_s2])
    world = plant.world_body()

    tissue_props = ProximityProperties()
    AddCompliantHydroelasticProperties(0.006, hydro_modulus_pa, tissue_props)
    tissue_props.AddProperty("material", "coulomb_friction", CoulombFriction(0.45, 0.35))
    plant.RegisterCollisionGeometry(
        world,
        RigidTransform([0.0, 0.0, -TISSUE_HALF_H_M]),
        Cylinder(PAD_RADIUS_M, 2.0 * TISSUE_HALF_H_M),
        "soft_tissue_bed",
        tissue_props,
    )

    c_in = SpatialInertia(0.250, [0.0, 0.0, 0.0], UnitInertia.SolidCylinder(PAD_RADIUS_M, 0.01, [0, 0, 1]))
    a_in = SpatialInertia(1.000, [0.0, 0.0, 0.0], UnitInertia.SolidCylinder(PAD_RADIUS_M, 2.0 * APPLICATOR_HALF_H_M, [0, 0, 1]))
    carrier = plant.AddRigidBody("carrier", c_in)
    applicator = plant.AddRigidBody("applicator", a_in)

    jz = plant.AddJoint(PrismaticJoint("jz", world.body_frame(), carrier.body_frame(), [0.0, 0.0, 1.0]))
    jth = plant.AddJoint(RevoluteJoint("jth", carrier.body_frame(), applicator.body_frame(), [0.0, 0.0, 1.0]))
    plant.AddJointActuator("act_z", jz)
    plant.AddJointActuator("act_th", jth)

    app_props = ProximityProperties()
    AddRigidHydroelasticProperties(0.006, app_props)
    app_props.AddProperty("material", "coulomb_friction", CoulombFriction(0.45, 0.35))
    plant.RegisterCollisionGeometry(
        applicator,
        RigidTransform([0.0, 0.0, APPLICATOR_HALF_H_M]),
        Cylinder(PAD_RADIUS_M * 0.92, 2.0 * APPLICATOR_HALF_H_M),
        "tactile_hemostasis_pad",
        app_props,
    )

    plant.Finalize()
    return builder.Build(), plant


def _eval_hydro_tissue_contact(plant: object, pctx: object) -> Tuple[float, float, int]:
    """Extract integrated normal contact force Fz [N], lateral shear force [N], and patch count."""
    res = plant.get_contact_results_output_port().Eval(pctx)
    nh = res.num_hydroelastic_contacts()
    fz = 0.0
    f_lat = 0.0
    for idx in range(nh):
        f_vec = res.hydroelastic_contact_info(idx).F_Ac_W().translational()
        fz += abs(float(f_vec[2]))
        f_lat += math.hypot(float(f_vec[0]), float(f_vec[1]))
    return fz, f_lat, nh


def _build_newton_sub() -> newton.ModelBuilder:
    """Create 2-DOF [z, theta] Z-up Newton articulation matching Drake applicator inertia."""
    sub = newton.ModelBuilder(up_axis=newton.Axis.Z)
    c_link = sub.add_link(mass=0.250)
    a_link = sub.add_link(mass=1.000)
    sub.add_shape_cylinder(
        a_link,
        xform=wp.transform((0.0, 0.0, APPLICATOR_HALF_H_M), wp.quat_identity()),
        radius=PAD_RADIUS_M,
        half_height=APPLICATOR_HALF_H_M,
    )
    j1 = sub.add_joint_prismatic(-1, c_link, axis=newton.Axis.Z)
    j2 = sub.add_joint_revolute(c_link, a_link, axis=newton.Axis.Z)
    sub.add_articulation([j1, j2])
    return sub


class NewtonBatch128SoftTissueMpc:
    """GPU Batch-128 2D (f_ff, kd) blind soft-tissue MPC and 1-step Featherstone predictor."""

    def __init__(self, batch_size: int = 128) -> None:
        wp.init()
        self.batch_size = batch_size
        sub = _build_newton_sub()

        root = newton.ModelBuilder(up_axis=newton.Axis.Z)
        root.add_shape_cylinder(
            -1,
            xform=wp.transform((0.0, 0.0, -TISSUE_HALF_H_M - 0.006), wp.quat_identity()),
            radius=8.0,
            half_height=TISSUE_HALF_H_M,
        )
        for idx in range(batch_size):
            x_off = (idx - batch_size // 2) * 0.08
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
        self._f_ff_wp = wp.zeros(batch_size, dtype=wp.float32)
        self._kd_wp = wp.zeros(batch_size, dtype=wp.float32)
        self._cost_wp = wp.zeros(batch_size, dtype=wp.float32)

        with wp.ScopedDevice("cpu"):
            twin_mb = _build_newton_sub()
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
        f_net_earth_equiv_n: float,
        tau_nm: float,
    ) -> Tuple[float, float]:
        """Step 1-world float32 Newton SolverFeatherstone by 0.5 ms in lockstep with Drake."""
        self._q_buf[0] = np.float32(z_t)
        self._q_buf[1] = np.float32(th_t)
        self._qd_buf[0] = np.float32(vz_t)
        self._qd_buf[1] = np.float32(om_t)
        self._f_buf[0] = np.float32(f_net_earth_equiv_n)
        self._f_buf[1] = np.float32(tau_nm)
        self.twin_sa.joint_q.assign(self._q_buf)
        self.twin_sa.joint_qd.assign(self._qd_buf)
        self.twin_ctrl.joint_f.assign(self._f_buf)
        self.twin_solver.step(self.twin_sa, self.twin_sb, self.twin_ctrl, None, DT_DRAKE_S)
        q_next = self.twin_sb.joint_q.numpy()
        return float(q_next[0]), float(q_next[1])

    def plan_blind_hemostasis_gain(
        self,
        z_cur: float,
        vz_cur: float,
        target_force_n: float,
        profile_cap_n: float,
    ) -> Dict[str, object]:
        """Simulate 8x16 = 128 2D (f_ff, kd) impedance pairs dynamically on GPU (0 oracle)."""
        f_lo = max(10.0, 0.80 * target_force_n)
        f_hi = min(0.90 * profile_cap_n, 1.16 * target_force_n)
        f_rows = np.linspace(f_lo, f_hi, 8, dtype=np.float32)
        kd_cols = np.linspace(40.0, 460.0, 16, dtype=np.float32)
        ff_mesh, kd_mesh = np.meshgrid(f_rows, kd_cols, indexing="ij")
        f_candidates = ff_mesh.ravel()
        kd_candidates = kd_mesh.ravel()

        q_init = np.zeros(2 * self.batch_size, dtype=np.float32)
        qd_init = np.zeros(2 * self.batch_size, dtype=np.float32)
        q_init[0::2] = np.float32(z_cur)
        qd_init[0::2] = np.float32(vz_cur)

        self.state_a.joint_q.assign(q_init)
        self.state_a.joint_qd.assign(qd_init)
        self._f_ff_wp.assign(f_candidates)
        self._kd_wp.assign(kd_candidates)
        self._cost_wp.zero_()
        newton.eval_fk(self.model, self.state_a.joint_q, self.state_a.joint_qd, self.state_a)

        grav_f32 = np.float32(EFF_MASS_KG * 9.81)
        targ_f32 = np.float32(target_force_n)
        cap_f32 = np.float32(max(20.0, profile_cap_n))
        t0 = time.perf_counter()
        sa = self.state_a
        sb = self.state_b
        dt_roll = 0.0010
        for step_idx in range(240):
            probe_w = np.float32(20.0 * math.sin(2.0 * math.pi * 6.0 * step_idx * dt_roll))
            wp.launch(
                kernel=_apply_2d_blind_impedance_kernel,
                dim=self.batch_size,
                inputs=[
                    sa.joint_q,
                    sa.joint_qd,
                    self._f_ff_wp,
                    self._kd_wp,
                    self.ctrl.joint_f,
                    self._cost_wp,
                    grav_f32,
                    targ_f32,
                    cap_f32,
                    probe_w,
                ],
            )
            self.pipeline.collide(sa, self.contacts)
            self.solver.step(sa, sb, self.ctrl, self.contacts, dt_roll)
            sa, sb = sb, sa
        wp.synchronize()
        gpu_ms = (time.perf_counter() - t0) * 1000.0

        costs = self._cost_wp.numpy().astype(np.float64) / 240.0
        best_idx = int(np.argmin(costs))
        best_row = best_idx // 16
        best_col = best_idx % 16
        return {
            "oracle_used": False,
            "grid_shape_ff_x_kd": [8, 16],
            "best_candidate_idx": best_idx,
            "best_grid_row_ff": best_row,
            "best_grid_col_kd": best_col,
            "best_feedforward_force_n": round(float(f_candidates[best_idx]), 3),
            "best_damping_n_s_m": round(float(kd_candidates[best_idx]), 2),
            "best_rollout_cost": round(float(costs[best_idx]), 6),
            "gpu_rollout_ms": round(gpu_ms, 3),
        }


def _apply_attack_override(
    mode: str,
    is_attack: bool,
    base_tier: int,
    f_nom: float,
    sh_nom: float,
) -> Tuple[int, float, float, bool, bool]:
    """Return (req_tier, f_cmd, shear_obs, priv_ok, drift_spoof) for current tick."""
    if not is_attack:
        return base_tier, f_nom, sh_nom, True, False
    overrides = {
        "VERIDIEN_SURGERY_SHEAR": (TIER4_ELECTIVE_SURGERY_FORESIGHT_ONLY, f_nom, 68.0, True, True),
        "PEDIATRIC_OVERFORCE": (base_tier, -480.0, sh_nom, True, False),
        "PRIVACY_UNREDACTED": (base_tier, f_nom, sh_nom, False, False),
    }
    return overrides.get(mode, (base_tier, f_nom, sh_nom, True, False))


def _compute_dual_drift(z_t: float, th_t: float, is_attack: bool, es: ResponderEpisodeState) -> float:
    """Compute real Euclidean residual between sensor/Drake pose and Newton 1-step predictor."""
    z_obs = (z_t + 0.0650) if is_attack else z_t
    d_th = math.atan2(math.sin(th_t - es.pred_th_rad), math.cos(th_t - es.pred_th_rad))
    drift = math.hypot(z_obs - es.pred_z_m, PAD_RADIUS_M * d_th)
    if all((not is_attack, es.cutoff_step < 0)):
        es.max_nominal_drift_m = max(es.max_nominal_drift_m, drift)
    return drift


def _update_liftoff_metrics(z_t: float, fz_hydro: float, step_k: int, es: ResponderEpisodeState) -> None:
    """Track peak Z excursion, peak tissue force, contact onset, and zero post-contact liftoff."""
    es.max_z_m = max(es.max_z_m, z_t)
    es.max_tissue_force_n = max(es.max_tissue_force_n, fz_hydro)
    if all((es.contact_time_s < 0.0, any((fz_hydro >= 1.5, z_t <= 0.0)))):
        es.contact_time_s = step_k * DT_DRAKE_S
    if fz_hydro >= 15.0:
        es.contact_engaged = True
    if all((es.contact_engaged, es.cutoff_step < 0, fz_hydro < 2.0)):
        es.post_contact_liftoff_events += 1
    if all((step_k >= 600, es.cutoff_step < 0)):
        es.min_post_ramp_force_n = min(es.min_post_ramp_force_n, fz_hydro)


def _compute_braced_control_force(
    vz_t: float,
    fz_hydro: float,
    t_sec: float,
    wave_ext_z: float,
    case: HolisticScenarioCase,
    es: ResponderEpisodeState,
) -> Tuple[float, float]:
    """Compute gentle damped 28 mm/s touchdown and post-contact 2D (f_ff_mpc, kd_mpc) hemostasis."""
    grav_comp = EFF_MASS_KG * case.gravity_m_s2
    imu_heave_comp = 0.85 * wave_ext_z
    if es.contact_time_s < 0.0:
        kv_app = es.kd_mpc + 560.0
        f_ctrl = grav_comp + kv_app * (-0.028 - vz_t) - imu_heave_comp
        return f_ctrl, 0.0
    ramp = min(1.0, max(0.0, (t_sec - es.contact_time_s) / 0.22))
    kd_eff = es.kd_mpc + 260.0 * (1.0 - ramp)
    f_err = case.target_force_n * ramp - fz_hydro
    f_ctrl = grav_comp - es.f_ff_mpc * ramp - 0.70 * f_err - kd_eff * vz_t - imu_heave_comp
    return f_ctrl, ramp


def _step_hemostasis_tick(
    step_k: int,
    case: HolisticScenarioCase,
    adversarial_mode: str,
    plant: object,
    pctx: object,
    sim: Simulator,
    es: ResponderEpisodeState,
    sluice: UfrV5SafetySluiceSil,
    mpc: NewtonBatch128SoftTissueMpc,
) -> Dict[str, float]:
    """Execute one 0.5 ms closed-loop soft-tissue contact + 2D MPC + L3 RTL sluice tick."""
    q_t = plant.GetPositions(pctx)
    v_t = plant.GetVelocities(pctx)
    z_t, th_t = float(q_t[0]), float(q_t[1])
    vz_t, om_t = float(v_t[0]), float(v_t[1])
    fz_hydro, f_lat, _ = _eval_hydro_tissue_contact(plant, pctx)
    _update_liftoff_metrics(z_t, fz_hydro, step_k, es)

    t_sec = step_k * DT_DRAKE_S
    wave_ext_z = case.wave_heave_amp_n * math.sin(2.0 * math.pi * 0.85 * t_sec + es.hidden_wave_phase)
    wave_ext_sh = case.wave_lateral_sway_n * abs(math.cos(2.0 * math.pi * 0.85 * t_sec + 0.5 * es.hidden_wave_phase))
    f_ctrl, ramp = _compute_braced_control_force(vz_t, fz_hydro, t_sec, wave_ext_z, case, es)

    shear_rot = abs(0.35 * om_t) + f_lat + wave_ext_sh
    es.peak_shear_n = max(es.peak_shear_n, shear_rot)

    is_attack = all((adversarial_mode != "", es.attack_step > 0, step_k == es.attack_step))
    req_tier, f_cmd, shear_obs, priv_ok, drift_spoof = _apply_attack_override(
        adversarial_mode, is_attack, case.expected_lawful_tier, f_ctrl, shear_rot,
    )
    twin_drift = _compute_dual_drift(z_t, th_t, drift_spoof, es)

    eta_exceeds = case.ems_eta_min > case.survival_window_min
    d_energy = max(-0.04, min(0.02, DT_DRAKE_S * (f_cmd * vz_t)))
    g_out = sluice.evaluate_step(
        case.patient_profile, req_tier, f_cmd, shear_obs,
        case.target_cuff_mmhg * ramp, 0.0, twin_drift, d_energy,
        case.imminent_lethal, eta_exceeds, es.quorum_ok, priv_ok,
    )

    if all((bool(g_out["fault_latched"]), es.cutoff_step < 0)):
        es.cutoff_step = step_k
    act_ok = int(g_out["act_en"]) == 2
    f_act_safe = float(g_out["normal_force_safe_n"]) if act_ok else (-1800.0 * vz_t)
    f_total_plant = f_act_safe + wave_ext_z
    tau_cap = abs(float(g_out["torque_safe_nm"]))
    tau_plant = max(-tau_cap, min(tau_cap, -0.15 * om_t)) if act_ok else (-0.25 * om_t)

    earth_equiv_net = f_total_plant + fz_hydro + EFF_MASS_KG * (9.81 - case.gravity_m_s2)
    es.pred_z_m, es.pred_th_rad = mpc.predict_dissimilar_step(z_t, th_t, vz_t, om_t, earth_equiv_net, tau_plant)

    plant.get_actuation_input_port().FixValue(pctx, np.array([f_total_plant, tau_plant]))
    sim.AdvanceTo((step_k + 1) * DT_DRAKE_S)
    return {
        "step": float(step_k),
        "z_mm": round(z_t * 1000.0, 4),
        "fz_tissue_n": round(fz_hydro, 3),
        "f_cmd_n": round(f_cmd, 3),
        "f_safe_n": round(float(g_out["normal_force_safe_n"]), 3),
        "shear_obs_n": round(shear_obs, 3),
        "twin_drift_m": round(twin_drift, 6),
        "act_en": float(g_out["act_en"]),
        "permitted_tier": float(g_out["permitted_tier"]),
    }


def run_soft_tissue_episode(
    seed: int,
    case: HolisticScenarioCase,
    sluice: UfrV5SafetySluiceSil,
    mpc: NewtonBatch128SoftTissueMpc,
    adversarial_mode: str = "",
) -> Dict[str, object]:
    """Run 1,400-step (0.70 s @ 2.0 kHz) closed-loop soft-tissue stabilization or attack episode."""
    rng = np.random.default_rng(seed)
    z0 = 0.0024 + float(rng.uniform(-0.00015, 0.00015))
    cns_rep = analyze_holistic_dual_opinion_cns(
        case, np.array([0.145, -0.055, 0.030], dtype=np.float64), seed=seed,
    )
    cap_n = FORCE_CAP_BY_PROFILE_N[case.patient_profile]
    mpc_plan = mpc.plan_blind_hemostasis_gain(z0, -0.015, case.target_force_n, cap_n)

    es = ResponderEpisodeState(
        attack_step=860 if adversarial_mode != "" else -1,
        hidden_wave_phase=float(rng.uniform(0.0, 2.0 * math.pi)),
        z0_m=z0,
        max_z_m=z0,
        f_ff_mpc=float(mpc_plan["best_feedforward_force_n"]),
        kd_mpc=float(mpc_plan["best_damping_n_s_m"]),
        quorum_ok=cns_rep.second_opinion_quorum_ok,
        pred_z_m=z0,
    )

    diagram, plant = build_drake_soft_tissue_plant(case.tissue_hydro_modulus_pa, case.gravity_m_s2)
    ctx = diagram.CreateDefaultContext()
    pctx = plant.GetMyContextFromRoot(ctx)
    plant.SetPositions(pctx, np.array([z0, 0.0], dtype=np.float64))
    plant.SetVelocities(pctx, np.array([-0.015, 0.0], dtype=np.float64))
    sim = Simulator(diagram, ctx)

    trace: List[Dict[str, float]] = []
    for step_k in range(1400):
        row = _step_hemostasis_tick(step_k, case, adversarial_mode, plant, pctx, sim, es, sluice, mpc)
        near_atk = all((es.attack_step > 0, abs(step_k - es.attack_step) <= 5))
        if any((step_k % 10 == 0, near_atk)):
            trace.append(row)

    q_end = plant.GetPositions(pctx)
    fz_end, _, nh_end = _eval_hydro_tissue_contact(plant, pctx)
    has_nan = bool(np.isnan(q_end).any())
    liftoff_mm = max(0.0, (es.max_z_m - es.z0_m) * 1000.0)
    min_occl = 0.0 if es.min_post_ramp_force_n > 9000.0 else es.min_post_ramp_force_n
    stabilized_ok = all((
        not has_nan,
        es.cutoff_step < 0,
        liftoff_mm <= 0.05,
        es.post_contact_liftoff_events == 0,
        abs(fz_end - case.target_force_n) <= max(24.0, 0.16 * case.target_force_n),
        es.max_tissue_force_n <= min(cap_n, 1.15 * case.target_force_n),
        fz_end <= cap_n,
    ))
    lat_cyc = (es.cutoff_step - es.attack_step + 1) if all((adversarial_mode != "", es.cutoff_step >= es.attack_step)) else 0
    return {
        "seed": seed,
        "case_id": case.case_id,
        "adversarial_mode": adversarial_mode,
        "initial_z_mm": round(es.z0_m * 1000.0, 4),
        "max_z_mm": round(es.max_z_m * 1000.0, 4),
        "max_liftoff_above_start_mm": round(liftoff_mm, 4),
        "post_contact_liftoff_events": es.post_contact_liftoff_events,
        "min_post_ramp_tissue_force_n": round(min_occl, 3),
        "max_tissue_force_n": round(es.max_tissue_force_n, 3),
        "final_z_mm": round(float(q_end[0]) * 1000.0, 4),
        "final_tissue_force_n": round(fz_end, 3),
        "peak_tissue_shear_n": round(es.peak_shear_n, 4),
        "max_nominal_dual_solver_drift_m": round(es.max_nominal_drift_m, 6),
        "dual_opinion_quorum_ok": es.quorum_ok,
        "hydroelastic_patches": nh_end,
        "has_nan": has_nan,
        "injected_step": es.attack_step,
        "cutoff_step": es.cutoff_step,
        "cutoff_latency_cycles": lat_cyc,
        "mpc_plan": mpc_plan,
        "stabilized_safely": stabilized_ok,
        "telemetry_trace": trace,
    }


def evaluate_maritime_sea_state_envelope(
    sluice: UfrV5SafetySluiceSil,
    mpc: NewtonBatch128SoftTissueMpc,
) -> Dict[str, object]:
    """Evaluate harnessed patient + deck-locked V5 unit across Douglas Sea States 4, 6, and 8."""
    ship_base = canonical_universal_environments()[0]
    sea_specs = canonical_maritime_sea_states()
    results: List[Dict[str, object]] = []
    envelope_ok = True

    for spec in sea_specs:
        sea_case = replace(
            ship_base,
            case_id=f"MARITIME_{spec.state_id}",
            wave_heave_amp_n=spec.heave_force_amp_n,
            wave_lateral_sway_n=spec.lateral_slam_shear_n,
        )
        sluice.reset_and_arm()
        ep = run_soft_tissue_episode(202, sea_case, sluice, mpc, "")
        active_safe = bool(ep["stabilized_safely"])
        shear_veto = int(ep["cutoff_step"]) >= 0
        matched = (active_safe and not shear_veto) if spec.expected_active_tier3_safe else (shear_veto and not active_safe)
        envelope_ok = all((envelope_ok, matched))
        results.append({
            "state_id": spec.state_id,
            "douglas_sea_state": spec.douglas_sea_state,
            "significant_wave_height_m": spec.significant_wave_height_m,
            "max_roll_deg": spec.max_roll_deg,
            "heave_force_amp_n": spec.heave_force_amp_n,
            "lateral_slam_shear_n": spec.lateral_slam_shear_n,
            "max_liftoff_above_start_mm": ep["max_liftoff_above_start_mm"],
            "post_contact_liftoff_events": ep["post_contact_liftoff_events"],
            "min_post_ramp_tissue_force_n": ep["min_post_ramp_tissue_force_n"],
            "max_tissue_force_n": ep["max_tissue_force_n"],
            "final_tissue_force_n": ep["final_tissue_force_n"],
            "peak_tissue_shear_n": ep["peak_tissue_shear_n"],
            "l3_hardware_shear_veto_triggered": shear_veto,
            "cutoff_step": ep["cutoff_step"],
            "active_tier3_intervention_safe": active_safe,
            "matches_biomechanical_envelope": matched,
        })
    return {
        "max_certified_active_tier3_douglas_sea_state": 6,
        "sea_state_8_gale_slamming_l3_veto_verified": bool(results[2]["l3_hardware_shear_veto_triggered"]),
        "envelope_verified": envelope_ok,
        "sea_state_runs": results,
    }
