#!/usr/bin/env python3
"""
vmax_alpha/telemetry_sentinel.py

PQMS / V-MAX-12 (FALCON V7.0 / WO_TELEMETRY_SENTINEL_V1):
Local 0-Token Telemetry & Anomaly Sentinel (<1% CPU, 0 GPU / torch_imported=False)
coupled directly to ChipFabController (./chip_v6.sh / ./chip_ctl.sh).

Guarantees:
- JSON mode profiles for ECO, FULL_PNR, and SIGNOFF.
- Freeze-First (SIGSTOP on process group) on DRT plateau/wall, stall, or RAM/Disk/Thermal bound.
- Hard-Stop before write_db on MODE_VIOLATION (unauthorized full GRT/DRT or cell shift in ECO).
- Strict write.lock respect (waits up to 120s during write_db / write_spef / GDS merge).
- Atomic /tmp/vmax_telemetry_event.json (<= 4096 bytes) + blocking wait-event hook.
- NEVER-/tmp-ONLY persistent Gold-Archive sealer including provenance_raw_reports/ + chmod -R a-w.
- Graceful N/A CPU thermal fallback on WSL2 when no hardware sensor or host thermal file exists.

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (max McCabe CC <= 5).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROFILES_PATH = REPO_ROOT / "telemetry" / "sentinel_profiles_v1.json"
DEFAULT_EVENT_PATH = Path("/tmp/vmax_telemetry_event.json")
MAX_EVENT_BYTES = 4096

DRT_INIT_RE = re.compile(r"Initial number of violations\s*=\s*(\d+)")
DRT_ITER_RE = re.compile(r"End of\s+(\d+)(?:st|nd|rd|th)\s+optimization iteration", re.IGNORECASE)
DRT_NUM_RE = re.compile(r"Number of violations\s*=\s*(\d+)")
DIRTY_NETS_RE = re.compile(r"dirty_nets\s*=\s*(\d+)")
FULL_GRT_RE = re.compile(r"(?:FULL_CHIP_GLOBAL_ROUTE|\[INFO GRT-0001\]|Global routing\.\.\.)")
FULL_DRT_RE = re.compile(r"(?:FULL_CHIP_DETAILED_ROUTE|UNBOUNDED_DETAILED_ROUTE)")
CELL_SHIFT_RE = re.compile(r"(?:CELL_SHIFT_DETECTED|\[INFO DPL-|\[INFO GPL-)")

BUILTIN_PROFILES: Dict[str, Dict[str, object]] = {
    "ECO": {
        "max_dirty_nets": 100,
        "drt_iter0_max": 2000,
        "drt_iter4_max": 500,
        "drt_plateau_window": 3,
        "drt_min_drop_ratio": 0.02,
        "forbid_full_global_route": True,
        "forbid_full_detailed_route": True,
        "forbid_cell_shift": True,
        "stall_timeout_s": 600.0,
        "stall_cpu_floor_pct": 5.0,
        "max_ram_pct": 85.0,
        "min_tmp_free_gb": 5.0,
        "max_cpu_temp_c": 88.0,
        "temp_sustain_s": 60.0,
        "write_lock_max_wait_s": 120.0,
    },
    "FULL_PNR": {
        "max_dirty_nets": 100000,
        "drt_iter0_max": 120000,
        "drt_iter4_max": 35000,
        "drt_plateau_window": 3,
        "drt_min_drop_ratio": 0.02,
        "forbid_full_global_route": False,
        "forbid_full_detailed_route": False,
        "forbid_cell_shift": False,
        "stall_timeout_s": 600.0,
        "stall_cpu_floor_pct": 5.0,
        "max_ram_pct": 85.0,
        "min_tmp_free_gb": 5.0,
        "max_cpu_temp_c": 88.0,
        "temp_sustain_s": 60.0,
        "write_lock_max_wait_s": 120.0,
    },
    "SIGNOFF": {
        "max_dirty_nets": 0,
        "drt_iter0_max": 0,
        "drt_iter4_max": 0,
        "drt_plateau_window": 3,
        "drt_min_drop_ratio": 0.02,
        "forbid_full_global_route": True,
        "forbid_full_detailed_route": True,
        "forbid_cell_shift": True,
        "stall_timeout_s": 600.0,
        "stall_cpu_floor_pct": 5.0,
        "max_ram_pct": 85.0,
        "min_tmp_free_gb": 5.0,
        "max_cpu_temp_c": 88.0,
        "temp_sustain_s": 60.0,
        "write_lock_max_wait_s": 120.0,
    },
}


@dataclass
class SentinelWatchState:
    """Mutable runtime tracking state for one monitored EDA worker session."""

    log_offset: int = 0
    last_log_growth_ts: float = 0.0
    last_cpu_ticks: int = 0
    last_cpu_sample_ts: float = 0.0
    pending_drt_iter: Optional[int] = None
    drt_history: List[Tuple[int, int]] = field(default_factory=list)
    surgical_eco_declared: bool = False
    hot_since_ts: Optional[float] = None
    recent_lines: List[str] = field(default_factory=list)


def utc_now_iso() -> str:
    """Return compact UTC ISO-8601 timestamp."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def load_sentinel_profile(
    profile_name: str,
    profiles_path: Path = DEFAULT_PROFILES_PATH,
) -> Dict[str, object]:
    """Load named sentinel threshold profile (ECO / FULL_PNR / SIGNOFF)."""
    key = profile_name.upper()
    table = dict(BUILTIN_PROFILES)
    if profiles_path.is_file():
        loaded = json.loads(profiles_path.read_text(encoding="utf-8"))
        raw_profiles = loaded.get("profiles", {})
        if isinstance(raw_profiles, dict):
            table.update(raw_profiles)
    if key not in table:
        raise ValueError(f"Unknown sentinel profile: {profile_name}")
    return dict(table[key])


def read_proc_state_char(pid: int) -> Optional[str]:
    """Return Linux /proc/<pid>/stat state letter (R/S/D/T/Z) or None."""
    if pid <= 0:
        return None
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    rparen = raw.rfind(")")
    if rparen < 0:
        return None
    tail = raw[rparen + 1 :].strip()
    return tail[0] if tail else None


def is_pid_alive(pid: int) -> bool:
    """Return True iff pid exists and is not a zombie."""
    state_ch = read_proc_state_char(pid)
    if state_ch is not None:
        return state_ch != "Z"
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def read_pgid_cpu_ticks(pgid: int) -> int:
    """Sum utime+stime jiffies across processes belonging to process group pgid."""
    if pgid <= 0:
        return 0
    total = 0
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            total += _single_pid_pgid_ticks(entry, pgid)
    return total


def _single_pid_pgid_ticks(proc_dir: Path, target_pgid: int) -> int:
    """Return utime+stime ticks if proc_dir belongs to target_pgid, else 0."""
    try:
        raw = (proc_dir / "stat").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return 0
    rparen = raw.rfind(")")
    if rparen < 0:
        return 0
    fields = raw[rparen + 2 :].split()
    if len(fields) < 13:
        return 0
    if int(fields[2]) != target_pgid:
        return 0
    return int(fields[11]) + int(fields[12])


def read_ram_used_pct(meminfo_path: Path = Path("/proc/meminfo")) -> float:
    """Compute native Linux RAM utilization percentage from /proc/meminfo."""
    if not meminfo_path.is_file():
        return 0.0
    vals: Dict[str, int] = {}
    for line in meminfo_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            vals[parts[0].rstrip(":")] = int(parts[1])
    total_kb = vals.get("MemTotal", 0)
    avail_kb = vals.get("MemAvailable", total_kb)
    if total_kb <= 0:
        return 0.0
    return round((total_kb - avail_kb) * 100.0 / float(total_kb), 2)


def read_tmp_free_gb(tmp_dir: Path = Path("/tmp")) -> float:
    """Compute free disk capacity in GiB on tmp_dir via statvfs."""
    st = os.statvfs(str(tmp_dir))
    free_bytes = float(st.f_bavail) * float(st.f_frsize)
    return round(free_bytes / (1024.0 ** 3), 3)


def read_cpu_temp_optional(
    host_thermal_json: Optional[Path] = None,
    sys_thermal_root: Path = Path("/sys/class/thermal"),
) -> Tuple[Optional[float], str]:
    """Read CPU temperature in C if available, else return (None, 'N/A') cleanly on WSL2."""
    env_override = os.environ.get("VMAX_HOST_THERMAL_JSON", "")
    json_p = host_thermal_json or (Path(env_override) if env_override else None)
    if json_p is not None and json_p.is_file():
        return _parse_host_thermal_file(json_p)
    if not sys_thermal_root.is_dir():
        return None, "N/A"
    temps = _collect_sysfs_temps(sys_thermal_root)
    if not temps:
        return None, "N/A"
    return round(max(temps), 2), "SYSFS_THERMAL"


def _parse_host_thermal_file(json_path: Path) -> Tuple[Optional[float], str]:
    """Extract cpu_temp_c float from optional host bridge telemetry JSON."""
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
        val = data.get("cpu_temp_c")
        if isinstance(val, (int, float)):
            return round(float(val), 2), "HOST_THERMAL_JSON"
    except (OSError, json.JSONDecodeError):
        return None, "N/A"
    return None, "N/A"


def _collect_sysfs_temps(sys_thermal_root: Path) -> List[float]:
    """Read valid Celsius readings from /sys/class/thermal/thermal_zone*/temp."""
    out: List[float] = []
    for zdir in sorted(sys_thermal_root.glob("thermal_zone*")):
        tfile = zdir / "temp"
        if tfile.is_file():
            val = _read_single_sysfs_temp(tfile)
            if val is not None:
                out.append(val)
    return out


def _read_single_sysfs_temp(tfile: Path) -> Optional[float]:
    """Convert millidegree sysfs integer to Celsius float if plausible."""
    try:
        raw = int(tfile.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    deg_c = raw / 1000.0 if raw > 250 else float(raw)
    return deg_c if 0.0 < deg_c < 150.0 else None


def wait_for_write_lock_clear(
    lock_path: Optional[Path],
    max_wait_s: float = 120.0,
    poll_s: float = 0.05,
) -> Tuple[bool, float]:
    """Block signal delivery while write.lock is held (up to max_wait_s)."""
    if lock_path is None or not lock_path.exists():
        return False, 0.0
    t0 = time.monotonic()
    deadline = t0 + max(0.0, max_wait_s)
    while lock_path.exists() and time.monotonic() < deadline:
        time.sleep(poll_s)
    return True, round(time.monotonic() - t0, 4)


def signal_group_safe(pgid: int, sig: int) -> None:
    """Deliver signal to process group pgid (falling back to single pid on EPERM/ESRCH)."""
    if pgid <= 0:
        return
    try:
        os.killpg(pgid, sig)
        return
    except OSError:
        pass
    try:
        os.kill(pgid, sig)
    except OSError:
        pass


def terminate_group_fast(pgid: int, grace_s: float = 0.25) -> None:
    """Terminate violating process group immediately before write_db executes."""
    signal_group_safe(pgid, signal.SIGTERM)
    deadline = time.monotonic() + grace_s
    while time.monotonic() < deadline and is_pid_alive(pgid):
        time.sleep(0.02)
    if is_pid_alive(pgid):
        signal_group_safe(pgid, signal.SIGKILL)


def atomic_write_event_json(event_path: Path, payload: Dict[str, object]) -> Path:
    """Atomically write telemetry wake-up event JSON guaranteed <= 4096 bytes."""
    event_path.parent.mkdir(parents=True, exist_ok=True)
    trimmed = _fit_event_payload_4kb(dict(payload))
    encoded = (json.dumps(trimmed, indent=2, sort_keys=True) + "\n").encode("utf-8")
    tmp_path = event_path.with_name(f".{event_path.name}.{os.getpid()}.tmp")
    tmp_path.write_bytes(encoded)
    os.replace(str(tmp_path), str(event_path))
    return event_path


def _fit_event_payload_4kb(payload: Dict[str, object]) -> Dict[str, object]:
    """Bound log_tail line count and line width so UTF-8 JSON never exceeds 4096 bytes."""
    raw_tail = payload.get("log_tail", [])
    lines = [str(ln)[:140] for ln in raw_tail[-20:]] if isinstance(raw_tail, list) else []
    payload["log_tail"] = lines
    while len((json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")) > MAX_EVENT_BYTES:
        if not lines:
            break
        lines = lines[1:]
        payload["log_tail"] = lines
    return payload


def wait_for_telemetry_event(
    event_path: Path = DEFAULT_EVENT_PATH,
    since_mtime_ns: int = 0,
    timeout_s: float = 3600.0,
    poll_s: float = 0.2,
) -> Dict[str, object]:
    """Block at ~0% CPU and 0 AI tokens until a fresh telemetry event JSON arrives."""
    deadline = time.monotonic() + max(0.1, timeout_s)
    while time.monotonic() < deadline:
        found = _try_read_fresh_event(event_path, since_mtime_ns)
        if found is not None:
            return found
        time.sleep(poll_s)
    raise TimeoutError(f"Timed out after {timeout_s}s waiting for {event_path}")


def _try_read_fresh_event(event_path: Path, since_mtime_ns: int) -> Optional[Dict[str, object]]:
    """Read event_path if present and strictly newer than since_mtime_ns."""
    if not event_path.is_file():
        return None
    try:
        st = event_path.stat()
        if st.st_mtime_ns <= since_mtime_ns:
            return None
        return json.loads(event_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def verify_gold_archive_readonly(gold_dir: Path) -> Dict[str, object]:
    """Verify SHA256_MANIFEST.json integrity on an existing protected Gold-Archive."""
    manifest_p = gold_dir / "SHA256_MANIFEST.json"
    if not manifest_p.is_file():
        raise FileNotFoundError(f"Missing Gold-Archive manifest: {manifest_p}")
    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    expected = manifest.get("artifacts_sha256", {})
    if not isinstance(expected, dict) or not expected:
        raise ValueError(f"Empty artifacts_sha256 in {manifest_p}")
    for fname, exp_sha in expected.items():
        actual = sha256_file(gold_dir / fname)
        if actual != exp_sha:
            raise RuntimeError(f"Gold-Archive tamper/mismatch on {fname}: {actual} != {exp_sha}")
    return {"gold_dir": str(gold_dir), "verified_artifacts": len(expected), "intact": True}


def seal_persistent_gold_archive(
    src_archive_dir: Path,
    raw_provenance_files: Sequence[Path],
    dst_gold_dir: Path,
) -> Dict[str, object]:
    """Enforce NEVER-/tmp-ONLY persistence, include provenance_raw_reports/, verify SHA-256, and chmod -R a-w."""
    resolved_dst = dst_gold_dir.resolve()
    if str(resolved_dst).startswith("/tmp/") or str(resolved_dst) == "/tmp":
        raise ValueError(f"NEVER /tmp ONLY policy violation: {resolved_dst}")
    if resolved_dst.exists():
        raise FileExistsError(f"Refusing to overwrite existing Gold-Archive: {resolved_dst}")
    resolved_dst.mkdir(parents=True, exist_ok=False)
    prov_dir = resolved_dst / "provenance_raw_reports"
    prov_dir.mkdir(parents=True, exist_ok=True)
    _copy_gold_inputs(src_archive_dir, raw_provenance_files, resolved_dst, prov_dir)
    count = _write_and_verify_sha256sums(resolved_dst)
    subprocess.run(["chmod", "-R", "a-w", str(resolved_dst)], check=True)
    return {"dst_gold_dir": str(resolved_dst), "verified_files": count, "readonly_locked": True}


def _copy_gold_inputs(
    src_archive_dir: Path,
    raw_provenance_files: Sequence[Path],
    dst_dir: Path,
    prov_dir: Path,
) -> None:
    """Copy top-level archive artifacts and raw provenance logs into persistent Gold-Archive."""
    for item in sorted(src_archive_dir.iterdir()):
        if item.is_file():
            shutil.copy2(item, dst_dir / item.name)
    for raw_p in raw_provenance_files:
        if raw_p.is_file():
            shutil.copy2(raw_p, prov_dir / raw_p.name)


def _write_and_verify_sha256sums(dst_dir: Path) -> int:
    """Write SHA256SUMS.txt across all copied files and verify via sha256sum -c."""
    lines: List[str] = []
    for fpath in sorted(dst_dir.rglob("*")):
        if fpath.is_file() and fpath.name != "SHA256SUMS.txt":
            rel = fpath.relative_to(dst_dir).as_posix()
            lines.append(f"{sha256_file(fpath)}  {rel}")
    (dst_dir / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run(
        ["sha256sum", "-c", "SHA256SUMS.txt"],
        cwd=str(dst_dir),
        check=True,
        stdout=subprocess.DEVNULL,
    )
    return len(lines)


def _ingest_log_chunk(
    log_path: Path,
    state: SentinelWatchState,
    profile: Dict[str, object],
    now_ts: float,
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Read newly appended bytes from log_path and evaluate mode/DRT triggers."""
    if not log_path.is_file():
        return None
    raw = log_path.read_bytes()
    if len(raw) <= state.log_offset:
        return None
    chunk = raw[state.log_offset :].decode("utf-8", errors="replace")
    state.log_offset = len(raw)
    state.last_log_growth_ts = now_ts
    for line in chunk.splitlines():
        if line.strip():
            state.recent_lines = (state.recent_lines + [line.strip()])[-20:]
        hit = _evaluate_single_log_line(line, state, profile)
        if hit is not None:
            return hit
    return None


def _evaluate_single_log_line(
    line: str,
    state: SentinelWatchState,
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Check one live log line for MODE_VIOLATION or DRT_PLATEAU/DRT_WALL."""
    mode_hit = _check_mode_violation_line(line, state, profile)
    if mode_hit is not None:
        return mode_hit
    return _check_drt_progress_line(line, state, profile)


def _check_mode_violation_line(
    line: str,
    state: SentinelWatchState,
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Detect forbidden full GRT/DRT, excessive dirty_nets, or cell shifts in ECO/SIGNOFF."""
    dirty_hit = _check_dirty_nets_cap(line, state, int(profile.get("max_dirty_nets", 100)))
    if dirty_hit is not None:
        return dirty_hit
    return _check_forbidden_eco_ops(line, state, profile)


def _check_dirty_nets_cap(
    line: str,
    state: SentinelWatchState,
    max_dirty: int,
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Enforce dirty_nets ceiling and mark surgical ECO declaration when valid."""
    m_dirty = DIRTY_NETS_RE.search(line)
    if not m_dirty:
        return None
    cnt = int(m_dirty.group(1))
    if cnt > max_dirty:
        return "MODE_VIOLATION", {"detail": "dirty_nets_exceeded", "dirty_nets": cnt, "limit": max_dirty}
    state.surgical_eco_declared = True
    return None


def _check_forbidden_eco_ops(
    line: str,
    state: SentinelWatchState,
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Check single log line against cell-shift, full-GRT, and full-DRT prohibitions."""
    snippet = line.strip()[:120]
    if _flag_matches(profile, "forbid_cell_shift", CELL_SHIFT_RE, line):
        return "MODE_VIOLATION", {"detail": "forbidden_cell_shift", "line": snippet}
    if not state.surgical_eco_declared and _flag_matches(profile, "forbid_full_global_route", FULL_GRT_RE, line):
        return "MODE_VIOLATION", {"detail": "forbidden_full_global_route", "line": snippet}
    if _flag_matches(profile, "forbid_full_detailed_route", FULL_DRT_RE, line):
        return "MODE_VIOLATION", {"detail": "forbidden_full_detailed_route", "line": snippet}
    return None


def _flag_matches(profile: Dict[str, object], flag_key: str, pattern: re.Pattern[str], line: str) -> bool:
    """Return True iff boolean profile flag is enabled and regex matches line."""
    if not bool(profile.get(flag_key)):
        return False
    return pattern.search(line) is not None


def _check_drt_progress_line(
    line: str,
    state: SentinelWatchState,
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Track DRT iteration violation counts and detect walls or <2% 3-iter plateaus."""
    m_init = DRT_INIT_RE.search(line)
    if m_init:
        v0 = int(m_init.group(1))
        state.drt_history.append((0, v0))
        if v0 > int(profile.get("drt_iter0_max", 120000)):
            return "DRT_WALL", {"iter": 0, "violations": v0, "limit": int(profile["drt_iter0_max"])}
        return None
    m_it = DRT_ITER_RE.search(line)
    if m_it:
        state.pending_drt_iter = int(m_it.group(1))
        return None
    m_num = DRT_NUM_RE.search(line)
    if m_num and state.pending_drt_iter is not None:
        it_idx = state.pending_drt_iter
        state.pending_drt_iter = None
        viols = int(m_num.group(1))
        state.drt_history.append((it_idx, viols))
        return _evaluate_drt_history(state.drt_history, profile)
    return None


def _evaluate_drt_history(
    history: List[Tuple[int, int]],
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Check Iter-4 ceiling and sliding N-interval (<2% reduction) plateau condition."""
    cur_it, cur_v = history[-1]
    if cur_v <= 0:
        return None
    if cur_it == 4 and cur_v > int(profile.get("drt_iter4_max", 35000)):
        return "DRT_WALL", {"iter": 4, "violations": cur_v, "limit": int(profile["drt_iter4_max"])}
    win = int(profile.get("drt_plateau_window", 3))
    if len(history) < win + 1:
        return None
    start_v = history[-(win + 1)][1]
    drop_ratio = (float(start_v) - float(cur_v)) / float(max(1, start_v))
    min_drop = float(profile.get("drt_min_drop_ratio", 0.02))
    if drop_ratio < min_drop:
        return "DRT_PLATEAU", {
            "window_iters": win,
            "start_violations": start_v,
            "end_violations": cur_v,
            "drop_ratio": round(drop_ratio, 5),
            "required_drop_ratio": min_drop,
        }
    return None


def _check_system_and_stall(
    pgid: int,
    state: SentinelWatchState,
    profile: Dict[str, object],
    write_lock_active: bool,
    host_thermal_json: Optional[Path],
    now_ts: float,
) -> Tuple[Optional[str], Dict[str, object]]:
    """Evaluate RAM, /tmp disk, optional CPU temperature, and low-CPU log stall."""
    ram_pct = read_ram_used_pct()
    tmp_gb = read_tmp_free_gb()
    temp_c, temp_src = read_cpu_temp_optional(host_thermal_json)
    cpu_pct = _sample_pgid_cpu_pct(pgid, state, now_ts)
    metrics: Dict[str, object] = {
        "ram_pct": ram_pct,
        "tmp_free_gb": tmp_gb,
        "cpu_temp_c": temp_c,
        "cpu_temp_status": temp_src,
        "pgid_cpu_pct": cpu_pct,
    }
    if ram_pct > float(profile.get("max_ram_pct", 85.0)):
        return "RAM_LIMIT_EXCEEDED", metrics
    if tmp_gb < float(profile.get("min_tmp_free_gb", 5.0)):
        return "TMP_DISK_LOW", metrics
    if _is_sustained_overtemp(temp_c, state, profile, now_ts):
        return "CPU_TEMP_HIGH", metrics
    if _is_stalled(state, profile, cpu_pct, write_lock_active, now_ts):
        return "STALL_DETECTED", metrics
    return None, metrics


def _sample_pgid_cpu_pct(pgid: int, state: SentinelWatchState, now_ts: float) -> float:
    """Compute elapsed CPU percentage of pgid since previous sample."""
    ticks = read_pgid_cpu_ticks(pgid)
    dt = max(0.001, now_ts - state.last_cpu_sample_ts)
    hz = float(os.sysconf("SC_CLK_TCK"))
    cpu_pct = max(0.0, (ticks - state.last_cpu_ticks) / hz / dt * 100.0)
    state.last_cpu_ticks = ticks
    state.last_cpu_sample_ts = now_ts
    return round(cpu_pct, 2)


def _is_sustained_overtemp(
    temp_c: Optional[float],
    state: SentinelWatchState,
    profile: Dict[str, object],
    now_ts: float,
) -> bool:
    """Return True iff valid CPU temp exceeds max_cpu_temp_c for >= temp_sustain_s."""
    if temp_c is None or temp_c <= float(profile.get("max_cpu_temp_c", 88.0)):
        state.hot_since_ts = None
        return False
    if state.hot_since_ts is None:
        state.hot_since_ts = now_ts
        return False
    return (now_ts - state.hot_since_ts) >= float(profile.get("temp_sustain_s", 60.0))


def _is_stalled(
    state: SentinelWatchState,
    profile: Dict[str, object],
    cpu_pct: float,
    write_lock_active: bool,
    now_ts: float,
) -> bool:
    """Return True iff no log activity and <5% CPU for >= stall_timeout_s outside I/O lock."""
    if write_lock_active:
        state.last_log_growth_ts = now_ts
        return False
    quiet_s = now_ts - state.last_log_growth_ts
    return quiet_s >= float(profile.get("stall_timeout_s", 600.0)) and cpu_pct < float(
        profile.get("stall_cpu_floor_pct", 5.0)
    )


def _is_lock_present(lock_path: Optional[Path]) -> bool:
    """Return True iff optional lock_path is set and exists on disk."""
    if lock_path is None:
        return False
    return lock_path.exists()


def monitor_worker_until_event(
    pid: int,
    pgid: int,
    log_path: Path,
    profile_name: str = "ECO",
    write_lock_path: Optional[Path] = None,
    event_path: Path = DEFAULT_EVENT_PATH,
    checkpoint_sha256: str = "",
    poll_s: float = 0.1,
    profile_overrides: Optional[Dict[str, object]] = None,
    host_thermal_json: Optional[Path] = None,
) -> Dict[str, object]:
    """Monitor worker process group at <1% CPU until anomaly or clean worker exit."""
    profile = load_sentinel_profile(profile_name)
    if profile_overrides:
        profile.update(profile_overrides)
    now0 = time.monotonic()
    state = SentinelWatchState(
        log_offset=0,
        last_log_growth_ts=now0,
        last_cpu_ticks=read_pgid_cpu_ticks(pgid),
        last_cpu_sample_ts=now0,
    )
    while True:
        now_ts = time.monotonic()
        hit = _ingest_log_chunk(log_path, state, profile, now_ts)
        if hit is not None:
            return _act_on_anomaly(
                hit[0], hit[1], pid, pgid, profile_name, profile, write_lock_path, event_path, checkpoint_sha256, state
            )
        lock_on = _is_lock_present(write_lock_path)
        sys_reason, sys_metrics = _check_system_and_stall(pgid, state, profile, lock_on, host_thermal_json, now_ts)
        if sys_reason is not None:
            return _act_on_anomaly(
                sys_reason,
                sys_metrics,
                pid,
                pgid,
                profile_name,
                profile,
                write_lock_path,
                event_path,
                checkpoint_sha256,
                state,
            )
        if not is_pid_alive(pid):
            _ingest_log_chunk(log_path, state, profile, time.monotonic())
            return _emit_final_event(
                "WORKER_EXITED", "CLEAN_EXIT", pid, pgid, profile_name, checkpoint_sha256, sys_metrics, state, event_path
            )
        time.sleep(poll_s)


def _act_on_anomaly(
    reason: str,
    detail_metrics: Dict[str, object],
    pid: int,
    pgid: int,
    profile_name: str,
    profile: Dict[str, object],
    write_lock_path: Optional[Path],
    event_path: Path,
    checkpoint_sha256: str,
    state: SentinelWatchState,
) -> Dict[str, object]:
    """Respect write.lock up to 120s, then apply HARD_STOP (MODE_VIOLATION) or FREEZE_FIRST (SIGSTOP)."""
    max_wait = float(profile.get("write_lock_max_wait_s", 120.0))
    waited_flag, waited_s = wait_for_write_lock_clear(write_lock_path, max_wait_s=max_wait)
    merged = dict(detail_metrics)
    merged["write_lock_respected"] = waited_flag
    merged["write_lock_waited_s"] = waited_s
    if reason == "MODE_VIOLATION":
        terminate_group_fast(pgid)
        action = "HARD_STOP_BEFORE_WRITE_DB"
    else:
        signal_group_safe(pgid, signal.SIGSTOP)
        action = "SIGSTOP_FROZEN"
    return _emit_final_event(reason, action, pid, pgid, profile_name, checkpoint_sha256, merged, state, event_path)


def _emit_final_event(
    reason: str,
    action: str,
    pid: int,
    pgid: int,
    profile_name: str,
    checkpoint_sha256: str,
    metrics: Dict[str, object],
    state: SentinelWatchState,
    event_path: Path,
) -> Dict[str, object]:
    """Assemble and atomically persist <=4 KB telemetry wake-up event."""
    payload: Dict[str, object] = {
        "schema": "WO_TELEMETRY_SENTINEL_V1",
        "event_utc": utc_now_iso(),
        "reason": reason,
        "action": action,
        "profile": profile_name.upper(),
        "pid": pid,
        "pgid": pgid,
        "checkpoint_sha256": checkpoint_sha256,
        "metrics": metrics,
        "log_tail": list(state.recent_lines[-20:]),
    }
    atomic_write_event_json(event_path, payload)
    payload["event_bytes"] = event_path.stat().st_size
    return payload


def run_dry_run_selftests() -> Dict[str, object]:
    """Execute mandatory Dry-Run Acceptance Tests A (Plateau->SIGSTOP), B (write.lock), and C (MODE_VIOLATION)."""
    res_a = _dry_run_test_a_plateau_freeze()
    res_b = _dry_run_test_b_write_lock_respect()
    res_c = _dry_run_test_c_mode_violation_stop()
    all_ok = all([bool(res_a["passed"]), bool(res_b["passed"]), bool(res_c["passed"])])
    return {
        "suite": "WO_TELEMETRY_SENTINEL_V1_DRY_RUN_ABC",
        "torch_imported": "torch" in sys.modules,
        "test_a_plateau_sigstop": res_a,
        "test_b_write_lock_respect": res_b,
        "test_c_mode_violation_hard_stop": res_c,
        "all_passed": all_ok,
    }


def _dry_run_test_a_plateau_freeze() -> Dict[str, object]:
    """Test A: Dummy DRT plateau (<2% over 3 iters) freezes via SIGSTOP and writes <=4KB event JSON."""
    with tempfile.TemporaryDirectory(prefix="vmax_sent_testA_") as td:
        base = Path(td)
        log_p = base / "worker_a.log"
        ev_p = base / "event_a.json"
        code = (
            "import sys, time\n"
            "lines = [\n"
            "  'dirty_nets=12',\n"
            "  'End of 1st optimization iteration',\n"
            "  'Number of violations = 420',\n"
            "  'End of 2nd optimization iteration',\n"
            "  'Number of violations = 418',\n"
            "  'End of 3rd optimization iteration',\n"
            "  'Number of violations = 416',\n"
            "  'End of 4th optimization iteration',\n"
            "  'Number of violations = 415',\n"
            "]\n"
            "for ln in lines:\n"
            "  print(ln, flush=True)\n"
            "  time.sleep(0.03)\n"
            "time.sleep(30.0)\n"
        )
        fh = log_p.open("w", encoding="utf-8")
        proc = subprocess.Popen([sys.executable, "-u", "-c", code], stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            ev = monitor_worker_until_event(proc.pid, proc.pid, log_p, "ECO", None, ev_p, "sha_test_a", poll_s=0.03)
            time.sleep(0.05)
            st_ch = read_proc_state_char(proc.pid)
            ev_bytes = ev_p.stat().st_size
            ok = all([ev["reason"] == "DRT_PLATEAU", ev["action"] == "SIGSTOP_FROZEN", st_ch == "T", ev_bytes <= 4096])
            return {"passed": ok, "proc_state": st_ch, "event_bytes": ev_bytes, "reason": ev["reason"]}
        finally:
            signal_group_safe(proc.pid, signal.SIGCONT)
            terminate_group_fast(proc.pid)
            proc.wait(timeout=3.0)
            fh.close()


def _dry_run_test_b_write_lock_respect() -> Dict[str, object]:
    """Test B: Sentinel waits cleanly while write.lock is held so atomic ODB write finishes intact."""
    with tempfile.TemporaryDirectory(prefix="vmax_sent_testB_") as td:
        base = Path(td)
        log_p = base / "worker_b.log"
        lock_p = base / "write.lock"
        odb_p = base / "out.odb"
        ev_p = base / "event_b.json"
        lock_p.write_text("LOCKED_PRE_SPAWN\n", encoding="utf-8")
        code = (
            f"import hashlib, os, pathlib, time\n"
            f"lock_p = pathlib.Path({str(lock_p)!r})\n"
            f"odb_p = pathlib.Path({str(odb_p)!r})\n"
            "for v in [(1,300),(2,299),(3,298),(4,297)]:\n"
            "  print(f'dirty_nets=8\\nEnd of {v[0]}th optimization iteration\\nNumber of violations = {v[1]}', flush=True)\n"
            "time.sleep(0.35)\n"
            "tmp_p = odb_p.with_suffix('.odb.tmp')\n"
            "tmp_p.write_bytes(b'VMAX_ATOMIC_ODB_PAYLOAD_' * 4096)\n"
            "os.replace(str(tmp_p), str(odb_p))\n"
            "lock_p.unlink()\n"
            "time.sleep(30.0)\n"
        )
        fh = log_p.open("w", encoding="utf-8")
        proc = subprocess.Popen([sys.executable, "-u", "-c", code], stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            ev = monitor_worker_until_event(proc.pid, proc.pid, log_p, "ECO", lock_p, ev_p, "sha_test_b", poll_s=0.03)
            exp_sha = hashlib.sha256(b"VMAX_ATOMIC_ODB_PAYLOAD_" * 4096).hexdigest()
            got_sha = sha256_file(odb_p) if odb_p.is_file() else ""
            metrics = ev["metrics"]
            ok = all([
                bool(metrics["write_lock_respected"]),
                float(metrics["write_lock_waited_s"]) >= 0.2,
                got_sha == exp_sha,
                ev_p.stat().st_size <= 4096,
            ])
            return {
                "passed": ok,
                "write_lock_respected": metrics["write_lock_respected"],
                "waited_s": metrics["write_lock_waited_s"],
                "odb_sha256_intact": got_sha == exp_sha,
            }
        finally:
            signal_group_safe(proc.pid, signal.SIGCONT)
            terminate_group_fast(proc.pid)
            proc.wait(timeout=3.0)
            fh.close()


def _dry_run_test_c_mode_violation_stop() -> Dict[str, object]:
    """Test C: Unauthorized full-chip reroute in ECO mode triggers immediate stop BEFORE write_db."""
    with tempfile.TemporaryDirectory(prefix="vmax_sent_testC_") as td:
        base = Path(td)
        log_p = base / "worker_c.log"
        gold_p = base / "gold_base.odb"
        ev_p = base / "event_c.json"
        orig_bytes = b"GOLD_QUAD_ZERO_IMMUTABLE_ODB_V1"
        gold_p.write_bytes(orig_bytes)
        orig_sha = sha256_file(gold_p)
        code = (
            f"import pathlib, time\n"
            f"gold_p = pathlib.Path({str(gold_p)!r})\n"
            "print('FULL_CHIP_GLOBAL_ROUTE dirty_nets=534', flush=True)\n"
            "time.sleep(0.8)\n"
            "gold_p.write_bytes(b'CORRUPTED_BY_UNAUTHORIZED_WRITE_DB')\n"
        )
        fh = log_p.open("w", encoding="utf-8")
        proc = subprocess.Popen([sys.executable, "-u", "-c", code], stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            ev = monitor_worker_until_event(proc.pid, proc.pid, log_p, "ECO", None, ev_p, orig_sha, poll_s=0.02)
            proc.wait(timeout=3.0)
            after_sha = sha256_file(gold_p)
            ok = all([
                ev["reason"] == "MODE_VIOLATION",
                ev["action"] == "HARD_STOP_BEFORE_WRITE_DB",
                after_sha == orig_sha,
                ev_p.stat().st_size <= 4096,
            ])
            return {
                "passed": ok,
                "reason": ev["reason"],
                "action": ev["action"],
                "gold_odb_untouched": after_sha == orig_sha,
                "event_bytes": ev_p.stat().st_size,
            }
        finally:
            terminate_group_fast(proc.pid)
            fh.close()


def _build_cli_parser() -> argparse.ArgumentParser:
    """Build CLI parser for standalone sentinel daemon, wait-event, and --self-test."""
    parser = argparse.ArgumentParser(description="V-MAX-12 0-Token Telemetry Sentinel V1")
    parser.add_argument("--self-test", action="store_true", help="Run Dry-Run Tests A/B/C in /tmp")
    parser.add_argument("--wait-event", action="store_true", help="Block until event JSON updates")
    parser.add_argument("--pid", type=int, default=0, help="Target worker PID to monitor")
    parser.add_argument("--pgid", type=int, default=0, help="Target worker PGID (defaults to --pid)")
    parser.add_argument("--log-path", default="/tmp/sync37r_r2_chip_fab.log")
    parser.add_argument("--profile", default="ECO", choices=["ECO", "FULL_PNR", "SIGNOFF"])
    parser.add_argument("--write-lock", default="", help="Optional write.lock path to respect")
    parser.add_argument("--event-path", default=str(DEFAULT_EVENT_PATH))
    parser.add_argument("--checkpoint-sha256", default="")
    parser.add_argument("--timeout-s", type=float, default=3600.0)
    return parser


def _run_cli_wait_event(ev_path: Path, timeout_s: float) -> int:
    """Execute --wait-event CLI mode and print JSON receipt."""
    since_ns = ev_path.stat().st_mtime_ns if ev_path.is_file() else 0
    ev = wait_for_telemetry_event(ev_path, since_mtime_ns=since_ns, timeout_s=timeout_s)
    print(json.dumps(ev, indent=2, sort_keys=True))
    return 0


def _run_cli_monitor(args: argparse.Namespace, ev_path: Path) -> int:
    """Execute --pid worker monitoring CLI mode."""
    if args.pid <= 0:
        raise SystemExit("Either --self-test, --wait-event, or --pid > 0 is required")
    pgid = args.pgid if args.pgid > 0 else args.pid
    lock_p = Path(args.write_lock) if args.write_lock else None
    ev = monitor_worker_until_event(
        args.pid, pgid, Path(args.log_path), args.profile, lock_p, ev_path, args.checkpoint_sha256
    )
    print(json.dumps(ev, indent=2, sort_keys=True))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entry point for telemetry_sentinel.py."""
    args = _build_cli_parser().parse_args(argv)
    if args.self_test:
        rep = run_dry_run_selftests()
        print(json.dumps(rep, indent=2, sort_keys=True))
        return int(not bool(rep["all_passed"]))
    ev_path = Path(args.event_path)
    if args.wait_event:
        return _run_cli_wait_event(ev_path, float(args.timeout_s))
    return _run_cli_monitor(args, ev_path)


if __name__ == "__main__":
    raise SystemExit(main())
