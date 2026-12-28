"""
universal_robot_v4/ur_v4/l3_rtl_cosim_bridge.py

Cycle-accurate Verilator 5.055 C-ABI Hardware-in-the-Loop Safety Gate Bridge
and 100% Bit-Exact Icarus Verilog 14.0 Replay Parity Verifier for Layer 3.

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 5.
"""

from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass
import hashlib
import os
from pathlib import Path
import subprocess
from typing import Dict, List, Tuple

from ur_v4.contracts import to_q16_signed, to_q16_unsigned

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
RTL_DIR = PACKAGE_ROOT / "rtl"
SIL_SO_PATH = Path("/tmp/ur_v4_build/libur_v4_safety_gate_sil.so")


class CGateStepIn(ctypes.Structure):
    """C-ABI input frame matching ur_v4_sil_c_api.cpp."""

    _fields_ = [
        ("rst_n", ctypes.c_int32),
        ("step_valid", ctypes.c_int32),
        ("maint_clear", ctypes.c_int32),
        ("torque_cmd_q16", ctypes.c_int32),
        ("axial_force_cmd_q16", ctypes.c_int32),
        ("shear_force_obs_q16", ctypes.c_int32),
        ("galling_prob_q16", ctypes.c_uint32),
        ("twin_drift_q16", ctypes.c_uint32),
        ("step_energy_delta_q16", ctypes.c_int32),
        ("pressure_200bar_req", ctypes.c_int32),
        ("seal_tensile_mpa_q16", ctypes.c_uint32),
        ("seal_extrusion_idx_q16", ctypes.c_uint32),
        ("seal_stiffness_q16", ctypes.c_uint32),
        ("measured_preload_q16", ctypes.c_uint32),
        ("bayesian_leak_d99_um", ctypes.c_uint32),
    ]


class CGateStepOut(ctypes.Structure):
    """C-ABI output frame matching ur_v4_sil_c_api.cpp."""

    _fields_ = [
        ("act_en", ctypes.c_uint32),
        ("torque_safe_q16", ctypes.c_int32),
        ("axial_force_safe_q16", ctypes.c_int32),
        ("pressure_valve_200bar_en", ctypes.c_uint32),
        ("fault_latched", ctypes.c_uint32),
        ("active_fault_mask", ctypes.c_uint32),
        ("passivity_tank_q16", ctypes.c_int32),
        ("dolphin_bank_sel", ctypes.c_uint32),
        ("dolphin_snap_fault", ctypes.c_uint32),
        ("dolphin_snap_torque", ctypes.c_int32),
        ("dolphin_snap_drift", ctypes.c_uint32),
        ("dolphin_snap_cycle", ctypes.c_uint32),
    ]


@dataclass(frozen=True)
class RtlStepVector:
    """Recorded cycle input and Verilator output vector for Icarus parity replay."""

    inputs: Tuple[int, ...]
    outputs: Tuple[int, ...]

    def to_dict(self) -> Dict[str, object]:
        """Serialize vector pair."""
        return asdict(self)


def _tool_env() -> Dict[str, str]:
    """Return environment with oss-cad-suite and elan on PATH."""
    env = dict(os.environ)
    cad_bin = str(Path.home() / ".local" / "oss-cad-suite" / "bin")
    elan_bin = str(Path.home() / ".elan" / "bin")
    env["PATH"] = f"{cad_bin}:{elan_bin}:{env.get('PATH', '')}"
    return env


def _sil_binary_is_fresh() -> bool:
    """Return True when cached Verilator .so exists and postdates RTL sources."""
    if not SIL_SO_PATH.exists():
        return False
    sv_mtime = (RTL_DIR / "ur_v4_safety_gate_l3.sv").stat().st_mtime
    cpp_mtime = (RTL_DIR / "ur_v4_sil_c_api.cpp").stat().st_mtime
    return SIL_SO_PATH.stat().st_mtime >= max(sv_mtime, cpp_mtime)


def ensure_verilator_sil_built() -> Path:
    """Compile libur_v4_safety_gate_sil.so into /tmp/ur_v4_build via Verilator."""
    if _sil_binary_is_fresh():
        return SIL_SO_PATH
    SIL_SO_PATH.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "verilator",
        "--cc",
        str(RTL_DIR / "ur_v4_safety_gate_l3.sv"),
        "--Mdir",
        "/tmp/ur_v4_build/verilator_obj",
        "-CFLAGS",
        "-O3 -fPIC",
        "-LDFLAGS",
        "-shared",
        "--exe",
        str(RTL_DIR / "ur_v4_sil_c_api.cpp"),
        "-o",
        str(SIL_SO_PATH),
        "--build",
        "-j",
        "8",
    ]
    with open("/tmp/ur_v4_verilator_build.log", "w", encoding="utf-8") as log_f:
        subprocess.run(cmd, env=_tool_env(), stdout=log_f, stderr=log_f, check=True)
    return SIL_SO_PATH


class UrV4SafetyGateSil:
    """In-process Verilator 5.055 Hardware Safety Gate co-simulator with trace recorder."""

    def __init__(self) -> None:
        so_path = ensure_verilator_sil_built()
        self._lib = ctypes.CDLL(str(so_path))
        self._lib.ur_v4_gate_create.restype = ctypes.c_void_p
        self._lib.ur_v4_gate_destroy.argtypes = [ctypes.c_void_p]
        self._lib.ur_v4_gate_step.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(CGateStepIn),
            ctypes.POINTER(CGateStepOut),
        ]
        self._handle = self._lib.ur_v4_gate_create()
        self.trace: List[RtlStepVector] = []
        self.reset_and_arm()

    def close(self) -> None:
        """Release native Verilator context."""
        if self._handle:
            self._lib.ur_v4_gate_destroy(self._handle)
            self._handle = None

    def _raw_step(self, in_tuple: Tuple[int, ...]) -> Tuple[int, ...]:
        """Execute one synchronous RTL clock edge on Verilator SIL and append trace."""
        c_in = CGateStepIn(*in_tuple)
        c_out = CGateStepOut()
        self._lib.ur_v4_gate_step(self._handle, ctypes.byref(c_in), ctypes.byref(c_out))
        out_tuple = (
            int(c_out.act_en),
            int(c_out.torque_safe_q16),
            int(c_out.axial_force_safe_q16),
            int(c_out.pressure_valve_200bar_en),
            int(c_out.fault_latched),
            int(c_out.active_fault_mask),
            int(c_out.passivity_tank_q16),
            int(c_out.dolphin_bank_sel),
            int(c_out.dolphin_snap_fault),
            int(c_out.dolphin_snap_torque),
            int(c_out.dolphin_snap_drift),
            int(c_out.dolphin_snap_cycle),
        )
        self.trace.append(RtlStepVector(inputs=in_tuple, outputs=out_tuple))
        return out_tuple

    def reset_and_arm(self) -> None:
        """Apply synchronous hardware reset pulse followed by maintenance arming."""
        zeros = (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        self._raw_step((0, 0, 0) + zeros)
        self._raw_step((1, 0, 1) + zeros)

    def evaluate_physical_step(
        self,
        torque_nm: float,
        axial_force_n: float,
        shear_force_n: float,
        galling_prob: float,
        twin_drift_norm: float,
        step_energy_j: float,
        pressure_req: bool,
        tensile_mpa: float,
        extrusion_idx: float,
        stiffness_n_mm: float,
        preload_n: float,
        leak_d99_um: int,
    ) -> Dict[str, object]:
        """Quantize physical telemetry into Q16.16 and step Verilator L3 gate."""
        p_flag = 1 if pressure_req else 0
        clamped_leak = max(0, min(65535, int(leak_d99_um)))
        in_tuple = (
            1,
            1,
            0,
            to_q16_signed(torque_nm),
            to_q16_signed(axial_force_n),
            to_q16_signed(shear_force_n),
            to_q16_unsigned(galling_prob),
            to_q16_unsigned(twin_drift_norm),
            to_q16_signed(step_energy_j),
            p_flag,
            to_q16_unsigned(tensile_mpa),
            to_q16_unsigned(extrusion_idx),
            to_q16_unsigned(stiffness_n_mm),
            to_q16_unsigned(preload_n),
            clamped_leak,
        )
        out = self._raw_step(in_tuple)
        return {
            "act_en": out[0],
            "torque_safe_nm": out[1] / 65536.0,
            "axial_force_safe_n": out[2] / 65536.0,
            "pressure_valve_200bar_en": bool(out[3]),
            "fault_latched": bool(out[4]),
            "active_fault_mask": out[5],
            "passivity_tank_j": out[6] / 65536.0,
            "dolphin_bank_sel": out[7],
            "dolphin_snap_fault": out[8],
            "dolphin_snap_torque_nm": out[9] / 65536.0,
            "dolphin_snap_drift_norm": out[10] / 65536.0,
            "dolphin_snap_cycle": out[11],
        }


def _write_stimulus_rows(stim_file: Path, trace: List[RtlStepVector]) -> None:
    """Serialize recorded input vectors into space-separated text lines."""
    rows: List[str] = []
    for vec in trace:
        rows.append(" ".join(map(str, vec.inputs)))
    stim_file.write_text("\n".join(rows) + "\n", encoding="utf-8")


def _parse_icarus_lines(lines: List[str]) -> List[Tuple[int, ...]]:
    """Parse space-separated integer rows produced by Icarus Verilog testbench."""
    parsed: List[Tuple[int, ...]] = []
    for line in lines:
        stripped = line.strip()
        if stripped:
            parsed.append(tuple(map(int, stripped.split())))
    return parsed


def _count_trace_mismatches(trace: List[RtlStepVector], icarus_rows: List[Tuple[int, ...]]) -> int:
    """Count cycle-by-cycle output mismatches between Verilator and Icarus."""
    if len(icarus_rows) != len(trace):
        return max(1, abs(len(icarus_rows) - len(trace)))
    mismatches = 0
    for vec, row in zip(trace, icarus_rows):
        if row != vec.outputs:
            mismatches += 1
    return mismatches


def verify_icarus_bit_parity(trace: List[RtlStepVector], tag: str) -> Dict[str, object]:
    """Replay recorded Verilator stimulus in Icarus Verilog 14.0 and check 100% parity."""
    build_dir = Path("/tmp/ur_v4_build")
    build_dir.mkdir(parents=True, exist_ok=True)
    stim_file = build_dir / f"icarus_stim_{tag}.txt"
    out_file = build_dir / f"icarus_out_{tag}.txt"
    sim_bin = build_dir / "ur_v4_icarus_sim"
    _write_stimulus_rows(stim_file, trace)

    compile_cmd = [
        "iverilog",
        "-g2012",
        "-Wall",
        "-o",
        str(sim_bin),
        str(RTL_DIR / "ur_v4_safety_gate_l3.sv"),
        str(RTL_DIR / "tb_ur_v4_safety_gate_parity.sv"),
    ]
    run_cmd = ["vvp", str(sim_bin), f"+STIM={stim_file}", f"+OUT={out_file}"]
    with open("/tmp/ur_v4_icarus_parity.log", "w", encoding="utf-8") as log_f:
        subprocess.run(compile_cmd, env=_tool_env(), stdout=log_f, stderr=log_f, check=True)
        subprocess.run(run_cmd, env=_tool_env(), stdout=log_f, stderr=log_f, check=True)

    icarus_rows = _parse_icarus_lines(out_file.read_text(encoding="utf-8").splitlines())
    mismatches = _count_trace_mismatches(trace, icarus_rows)
    rtl_sha = hashlib.sha256((RTL_DIR / "ur_v4_safety_gate_l3.sv").read_bytes()).hexdigest()
    total = len(trace)
    parity_ok = all((total > 0, mismatches == 0))
    return {
        "tag": tag,
        "cycles_verified": total,
        "icarus_rows_captured": len(icarus_rows),
        "mismatches": mismatches,
        "parity_pct": 100.0 if parity_ok else 0.0,
        "rtl_sha256": rtl_sha,
    }
