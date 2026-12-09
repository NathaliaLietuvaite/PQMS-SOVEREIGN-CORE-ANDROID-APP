#!/usr/bin/env python3
"""
vmax_alpha/telemetry_sentinel.py

PQMS / V-MAX-12 (FALCON V7.0.1 / WO_TELEMETRY_SENTINEL_V1):
Local 0-Token Telemetry & Process-Group Sentinel (<1% CPU, 0 GPU / torch_imported=False)
coupled directly to ChipFabController (./chip_v6.sh / ./chip_ctl.sh).

Capabilities:
- JSON mode profiles for ECO, FULL_PNR, and SIGNOFF.
- Freeze-First (SIGSTOP on process group) on DRT plateau/wall, stall, or RAM/Disk/Thermal bound.
- Hard-Stop before write_db on MODE_VIOLATION (unauthorized full GRT/DRT or cell shift in ECO).
- Exclusive O_CREAT|O_EXCL write.lock guard with dead-PID / stale-age crash recovery.
- Atomic /tmp/vmax_telemetry_event.json (<= 4096 bytes) + blocking wait-event hook.
- NEVER-/tmp-ONLY persistent Gold-Archive sealer including provenance_raw_reports/ + chmod -R a-w.
- Graceful N/A CPU thermal fallback on WSL2 when no hardware sensor or host thermal file exists.

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (every function McCabe CC <= 5).
"""

from __future__ import annotations

import argparse
import contextlib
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
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROFILES_PATH = REPO_ROOT / "telemetry" / "sentinel_profiles_v1.json"
DEFAULT_EVENT_PATH = Path("/tmp/vmax_telemetry_event.json")
MAX_EVENT_BYTES = 4096
DEFAULT_STALE_LOCK_S = 900.0

DRT_INIT_RE = re.compile(r"Initial number of violations\s*=\s*(\d+)")
DRT_ITER_RE = re.compile(r"(?:Start|End of)\s+(\d+)(?:st|nd|rd|th)\s+optimization iteration", re.IGNORECASE)
DRT_NUM_RE = re.compile(r"Number of violations\s*=\s*(\d+)")
DRT_ELAPSED_RE = re.compile(r"\[INFO DRT-0267\].*?elapsed time\s*=\s*(\d+):(\d+):(\d+)")
GATE_A_LINE_RE = re.compile(r"(V7_GATE_A:\s*.+)")
DIRTY_NETS_RE = re.compile(r"dirty_nets\s*=\s*(\d+)")
FULL_GRT_RE = re.compile(r"(?:FULL_CHIP_GLOBAL_ROUTE|\[INFO GRT-0001\]|Global routing\.\.\.)")
FULL_DRT_RE = re.compile(r"(?:FULL_CHIP_DETAILED_ROUTE|UNBOUNDED_DETAILED_ROUTE)")
CELL_SHIFT_RE = re.compile(r"(?:CELL_SHIFT_DETECTED|\[INFO DPL-|\[INFO GPL-)")
LOCK_PID_RE = re.compile(r'"pid"\s*:\s*(\d+)|pid=(\d+)')
LOCK_TS_RE = re.compile(r'"ts_epoch"\s*:\s*([0-9.]+)|ts=([0-9.]+)')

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
        "drt_plateau_min_violations": 60,
        "gate_b_iter0_max": 60000,
        "gate_c_min_iter": 3,
        "gate_c_min_violations": 3000,
        "gate_c_min_drop_ratio": 0.15,
        "gate_c_max_iter_s": 600.0,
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
    active_drt_iter: Optional[int] = None
    active_drt_start_ts: float = 0.0
    last_drt_iter: Optional[int] = None
    last_drt_violations: int = 0
    gate_a_summary: str = ""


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
        raw_profiles = json.loads(profiles_path.read_text(encoding="utf-8")).get("profiles", {})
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
    if len(fields) < 15 or int(fields[2]) != target_pgid:
        return 0
    return int(fields[11]) + int(fields[12]) + int(fields[13]) + int(fields[14])


def _parse_meminfo_kb(meminfo_path: Path) -> Dict[str, int]:
    """Parse integer kB entries from /proc/meminfo."""
    vals: Dict[str, int] = {}
    for line in meminfo_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            vals[parts[0].rstrip(":")] = int(parts[1])
    return vals


def read_ram_used_pct(meminfo_path: Path = Path("/proc/meminfo")) -> float:
    """Compute native Linux RAM utilization percentage from /proc/meminfo."""
    if not meminfo_path.is_file():
        return 0.0
    vals = _parse_meminfo_kb(meminfo_path)
    total_kb = vals.get("MemTotal", 0)
    if total_kb <= 0:
        return 0.0
    avail_kb = vals.get("MemAvailable", total_kb)
    return round((total_kb - avail_kb) * 100.0 / float(total_kb), 2)


def read_tmp_free_gb(tmp_dir: Path = Path("/tmp")) -> float:
    """Compute free disk capacity in GiB on tmp_dir via statvfs."""
    st = os.statvfs(str(tmp_dir))
    free_bytes = float(st.f_bavail) * float(st.f_frsize)
    return round(free_bytes / (1024.0 ** 3), 3)


def _resolve_thermal_json_path(host_thermal_json: Optional[Path]) -> Optional[Path]:
    """Return explicit or environment-configured host thermal JSON path if readable."""
    if host_thermal_json is not None:
        return host_thermal_json if host_thermal_json.is_file() else None
    env_override = os.environ.get("VMAX_HOST_THERMAL_JSON", "")
    if not env_override:
        return None
    cand = Path(env_override)
    return cand if cand.is_file() else None


def read_cpu_temp_optional(
    host_thermal_json: Optional[Path] = None,
    sys_thermal_root: Path = Path("/sys/class/thermal"),
) -> Tuple[Optional[float], str]:
    """Read CPU temperature in C if available, else return (None, 'N/A') cleanly on WSL2."""
    json_p = _resolve_thermal_json_path(host_thermal_json)
    if json_p is not None:
        return _parse_host_thermal_file(json_p)
    if not sys_thermal_root.is_dir():
        return None, "N/A"
    temps = _collect_sysfs_temps(sys_thermal_root)
    return (round(max(temps), 2), "SYSFS_THERMAL") if temps else (None, "N/A")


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
        val = _read_single_sysfs_temp(zdir / "temp")
        if val is not None:
            out.append(val)
    return out


def _read_single_sysfs_temp(tfile: Path) -> Optional[float]:
    """Convert millidegree sysfs integer to Celsius float if plausible."""
    if not tfile.is_file():
        return None
    try:
        raw = int(tfile.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    deg_c = raw / 1000.0 if raw > 250 else float(raw)
    return deg_c if 0.0 < deg_c < 150.0 else None


def _first_match_token(pattern: re.Pattern[str], text: str) -> str:
    """Return first matched non-empty capture group or '0'."""
    match = pattern.search(text)
    if not match:
        return "0"
    return match.group(1) or match.group(2) or "0"


def _read_lock_holder_meta(lock_path: Path) -> Tuple[int, float]:
    """Extract (holder_pid, ts_epoch) from JSON or key-value write.lock payload."""
    try:
        raw = lock_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return 0, 0.0
    pid_s = _first_match_token(LOCK_PID_RE, raw)
    ts_s = _first_match_token(LOCK_TS_RE, raw)
    return int(pid_s), float(ts_s)


def _is_lock_stale(holder_pid: int, ts_epoch: float, max_stale_s: float) -> bool:
    """Return True iff lock belongs to a dead PID or exceeds max_stale_s age ceiling."""
    if holder_pid > 0 and not is_pid_alive(holder_pid):
        return True
    if ts_epoch > 0.0 and (time.time() - ts_epoch) > max_stale_s:
        return True
    return False


def reclaim_stale_write_lock(
    lock_path: Path,
    max_stale_s: float = DEFAULT_STALE_LOCK_S,
) -> bool:
    """Remove orphaned write.lock left by a crashed PID or expired age; return True if reclaimed."""
    if not lock_path.exists():
        return False
    holder_pid, ts_epoch = _read_lock_holder_meta(lock_path)
    if not _is_lock_stale(holder_pid, ts_epoch, max_stale_s):
        return False
    lock_path.unlink(missing_ok=True)
    return True


@contextlib.contextmanager
def exclusive_write_lock(
    lock_path: Path,
    max_stale_s: float = DEFAULT_STALE_LOCK_S,
) -> Iterator[Path]:
    """Acquire kernel-exclusive O_CREAT|O_EXCL write.lock with automatic stale-crash recovery."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    reclaim_stale_write_lock(lock_path, max_stale_s=max_stale_s)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    fd = os.open(str(lock_path), flags, 0o644)
    meta = json.dumps({"pid": os.getpid(), "ts_epoch": round(time.time(), 3)}) + "\n"
    os.write(fd, meta.encode("utf-8"))
    os.close(fd)
    try:
        yield lock_path
    finally:
        lock_path.unlink(missing_ok=True)


def wait_for_write_lock_clear(
    lock_path: Optional[Path],
    max_wait_s: float = 120.0,
    poll_s: float = 0.05,
    max_stale_s: float = DEFAULT_STALE_LOCK_S,
) -> Tuple[bool, float, bool]:
    """Defer signal delivery while a live write.lock is held, reclaiming dead-PID locks immediately."""
    if lock_path is None or not lock_path.exists():
        return False, 0.0, False
    if reclaim_stale_write_lock(lock_path, max_stale_s=max_stale_s):
        return False, 0.0, True
    return _poll_live_write_lock(lock_path, max_wait_s, poll_s, max_stale_s)


def _poll_live_write_lock(
    lock_path: Path,
    max_wait_s: float,
    poll_s: float,
    max_stale_s: float,
) -> Tuple[bool, float, bool]:
    """Wait up to max_wait_s for live writer completion or dead-holder crash recovery."""
    t0 = time.monotonic()
    deadline = t0 + max(0.0, max_wait_s)
    stale_recovered = False
    while lock_path.exists() and time.monotonic() < deadline:
        if reclaim_stale_write_lock(lock_path, max_stale_s=max_stale_s):
            stale_recovered = True
            break
        time.sleep(poll_s)
    return True, round(time.monotonic() - t0, 4), stale_recovered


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
        if event_path.stat().st_mtime_ns <= since_mtime_ns:
            return None
        return json.loads(event_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _load_manifest_hashes(manifest_p: Path) -> Dict[str, str]:
    """Load non-empty artifacts_sha256 mapping from SHA256_MANIFEST.json."""
    if not manifest_p.is_file():
        raise FileNotFoundError(f"Missing Gold-Archive manifest: {manifest_p}")
    expected = json.loads(manifest_p.read_text(encoding="utf-8")).get("artifacts_sha256", {})
    if not isinstance(expected, dict) or not expected:
        raise ValueError(f"Empty artifacts_sha256 in {manifest_p}")
    return expected


def verify_gold_archive_readonly(gold_dir: Path) -> Dict[str, object]:
    """Verify SHA256_MANIFEST.json integrity on an existing protected Gold-Archive."""
    expected = _load_manifest_hashes(gold_dir / "SHA256_MANIFEST.json")
    for fname, exp_sha in expected.items():
        actual = sha256_file(gold_dir / fname)
        if actual != exp_sha:
            raise RuntimeError(f"Gold-Archive tamper/mismatch on {fname}: {actual} != {exp_sha}")
    return {"gold_dir": str(gold_dir), "verified_artifacts": len(expected), "intact": True}


def _validate_persistent_gold_dst(dst_gold_dir: Path) -> Path:
    """Enforce NEVER-/tmp-ONLY location and non-overwrite invariant on dst_gold_dir."""
    resolved_dst = dst_gold_dir.resolve()
    s_dst = str(resolved_dst)
    if s_dst == "/tmp" or s_dst.startswith("/tmp/"):
        raise ValueError(f"NEVER /tmp ONLY policy violation: {resolved_dst}")
    if resolved_dst.exists():
        raise FileExistsError(f"Refusing to overwrite existing Gold-Archive: {resolved_dst}")
    return resolved_dst


def seal_persistent_gold_archive(
    src_archive_dir: Path,
    raw_provenance_files: Sequence[Path],
    dst_gold_dir: Path,
) -> Dict[str, object]:
    """Enforce NEVER-/tmp-ONLY persistence, include provenance_raw_reports/, verify SHA-256, and chmod -R a-w."""
    resolved_dst = _validate_persistent_gold_dst(dst_gold_dir)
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
    subprocess.run(["sha256sum", "-c", "SHA256SUMS.txt"], cwd=str(dst_dir), check=True, stdout=subprocess.DEVNULL)
    return len(lines)


def _read_new_log_text(log_path: Path, state: SentinelWatchState, now_ts: float) -> Optional[str]:
    """Read newly appended UTF-8 text chunk from log_path and advance offset."""
    if not log_path.is_file():
        return None
    raw = log_path.read_bytes()
    if len(raw) <= state.log_offset:
        return None
    chunk = raw[state.log_offset :].decode("utf-8", errors="replace")
    state.log_offset = len(raw)
    state.last_log_growth_ts = now_ts
    return chunk


def _ingest_log_chunk(
    log_path: Path,
    state: SentinelWatchState,
    profile: Dict[str, object],
    now_ts: float,
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Process newly appended lines from log_path and evaluate mode/DRT triggers."""
    chunk = _read_new_log_text(log_path, state, now_ts)
    if chunk is None:
        return None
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


def _check_gate_b_iter0(
    cur_it: int,
    cur_v: int,
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Gate B: Immediate early abort when Iter 0 exceeds gate_b_iter0_max (30,000)."""
    gb_max = int(profile.get("gate_b_iter0_max", 0))
    if cur_it != 0 or gb_max <= 0:
        return None
    if cur_v > gb_max:
        return "GATE_B_ABORT", {"iter": 0, "violations": cur_v, "limit": gb_max}
    return None


def _is_gate_c_eligible(cur_it: int, cur_v: int, profile: Dict[str, object]) -> bool:
    """Return True iff Gate C early-abort thresholds are active for (cur_it, cur_v)."""
    gc_min_v = int(profile.get("gate_c_min_violations", 0))
    if gc_min_v <= 0:
        return False
    return cur_it >= int(profile.get("gate_c_min_iter", 3)) and cur_v > gc_min_v


def _check_gate_c_drop(
    history: List[Tuple[int, int]],
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Gate C (drop): Abort at Iter >= 3 if violations > 3,000 and round drop < 15%."""
    cur_it, cur_v = history[-1]
    if not _is_gate_c_eligible(cur_it, cur_v, profile) or len(history) < 2:
        return None
    prev_v = history[-2][1]
    drop = (float(prev_v) - float(cur_v)) / float(max(1, prev_v))
    if drop >= float(profile.get("gate_c_min_drop_ratio", 0.15)):
        return None
    return "GATE_C_ABORT", {
        "trigger": "DROP_BELOW_15PCT",
        "iter": cur_it,
        "prev_violations": prev_v,
        "violations": cur_v,
        "drop_ratio": round(drop, 4),
    }


def _check_drt_elapsed_line(
    line: str,
    state: SentinelWatchState,
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Gate C (elapsed): Abort at Iter >= 3 if violations > 3,000 and DRT-0267 elapsed > 10 min."""
    m_el = DRT_ELAPSED_RE.search(line)
    if not m_el or state.last_drt_iter is None:
        return None
    state.active_drt_iter = None
    el_s = int(m_el.group(1)) * 3600 + int(m_el.group(2)) * 60 + int(m_el.group(3))
    if not _is_gate_c_eligible(state.last_drt_iter, state.last_drt_violations, profile):
        return None
    if el_s > float(profile.get("gate_c_max_iter_s", 600.0)):
        return "GATE_C_ABORT", {
            "trigger": "ITER_ELAPSED_GT_10MIN",
            "iter": state.last_drt_iter,
            "violations": state.last_drt_violations,
            "iter_elapsed_s": el_s,
        }
    return None


def _record_drt_init(v0: int, state: SentinelWatchState, profile: Dict[str, object]) -> Optional[Tuple[str, Dict[str, object]]]:
    """Record Iter-0 violation count and check Gate B / drt_iter0_max ceiling."""
    state.drt_history = [(0, v0)]
    state.last_drt_iter = 0
    state.last_drt_violations = v0
    gb_hit = _check_gate_b_iter0(0, v0, profile)
    if gb_hit is not None:
        return gb_hit
    limit = int(profile.get("drt_iter0_max", 120000))
    if v0 > limit:
        return "DRT_WALL", {"iter": 0, "violations": v0, "limit": limit}
    return None


def _start_drt_iter_tracking(it_idx: int, state: SentinelWatchState) -> None:
    """Reset history on 0th iteration start and arm live round timer."""
    if it_idx == 0:
        state.drt_history = []
        state.last_drt_iter = None
        state.last_drt_violations = 0
    state.pending_drt_iter = it_idx
    state.active_drt_iter = it_idx
    state.active_drt_start_ts = time.monotonic()


def _capture_gate_a_banner(line: str, state: SentinelWatchState) -> None:
    """Record V7_GATE_A summary line if present in stream."""
    m_ga = GATE_A_LINE_RE.search(line)
    if m_ga:
        state.gate_a_summary = m_ga.group(1).strip()


def _check_drt_progress_line(
    line: str,
    state: SentinelWatchState,
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Track Gate A banner, DRT-0195/0199/0267 lines, Gate B/C early aborts, and plateaus."""
    _capture_gate_a_banner(line, state)
    m_init = DRT_INIT_RE.search(line)
    if m_init:
        return _record_drt_init(int(m_init.group(1)), state, profile)
    m_it = DRT_ITER_RE.search(line)
    if m_it:
        _start_drt_iter_tracking(int(m_it.group(1)), state)
        return None
    el_hit = _check_drt_elapsed_line(line, state, profile)
    if el_hit is not None:
        return el_hit
    return _consume_pending_drt_num(line, state, profile)


def _consume_pending_drt_num(
    line: str,
    state: SentinelWatchState,
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Match 'Number of violations = N' following an iteration header and evaluate Gate B/C & plateau."""
    if state.pending_drt_iter is None:
        return None
    m_num = DRT_NUM_RE.search(line)
    if not m_num:
        return None
    it_idx = state.pending_drt_iter
    cur_v = int(m_num.group(1))
    state.pending_drt_iter = None
    state.last_drt_iter = it_idx
    state.last_drt_violations = cur_v
    state.drt_history.append((it_idx, cur_v))
    return _evaluate_all_drt_gates(state.drt_history, profile)


def _evaluate_all_drt_gates(
    history: List[Tuple[int, int]],
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Evaluate Gate B (Iter 0), Gate C (Iter >= 3 drop), and sliding plateau."""
    cur_it, cur_v = history[-1]
    gb_hit = _check_gate_b_iter0(cur_it, cur_v, profile)
    if gb_hit is not None:
        return gb_hit
    gc_hit = _check_gate_c_drop(history, profile)
    if gc_hit is not None:
        return gc_hit
    return _evaluate_drt_history(history, profile)


def _check_sliding_plateau(
    history: List[Tuple[int, int]],
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Check whether violation reduction across drt_plateau_window steps fell below 2%."""
    win = int(profile.get("drt_plateau_window", 3))
    if len(history) < win + 1:
        return None
    start_v = history[-(win + 1)][1]
    cur_v = history[-1][1]
    if cur_v <= int(profile.get("drt_plateau_min_violations", 0)):
        return None
    drop_ratio = (float(start_v) - float(cur_v)) / float(max(1, start_v))
    min_drop = float(profile.get("drt_min_drop_ratio", 0.02))
    if drop_ratio >= min_drop:
        return None
    return "DRT_PLATEAU", {
        "window_iters": win,
        "start_violations": start_v,
        "end_violations": cur_v,
        "drop_ratio": round(drop_ratio, 5),
        "required_drop_ratio": min_drop,
    }


def _evaluate_drt_history(
    history: List[Tuple[int, int]],
    profile: Dict[str, object],
) -> Optional[Tuple[str, Dict[str, object]]]:
    """Check Iter-4 ceiling and sliding N-interval (<2% reduction) plateau condition."""
    cur_it, cur_v = history[-1]
    if cur_v <= 0:
        return None
    limit4 = int(profile.get("drt_iter4_max", 35000))
    if cur_it == 4 and cur_v > limit4:
        return "DRT_WALL", {"iter": 4, "violations": cur_v, "limit": limit4}
    return _check_sliding_plateau(history, profile)


def _check_live_gate_c_walltime(
    state: SentinelWatchState,
    profile: Dict[str, object],
    metrics: Dict[str, object],
    now_ts: float,
) -> Tuple[Optional[str], Dict[str, object]]:
    """Abort mid-iteration if Iter >= 3 with >3,000 prior violations exceeds 10 min wall-clock."""
    act_it = state.active_drt_iter
    if act_it is None or not _is_gate_c_eligible(act_it, state.last_drt_violations, profile):
        return None, metrics
    live_s = now_ts - state.active_drt_start_ts
    if live_s <= float(profile.get("gate_c_max_iter_s", 600.0)):
        return None, metrics
    out = dict(metrics)
    out.update({"trigger": "LIVE_ITER_WALLTIME_GT_10MIN", "iter": act_it, "prev_violations": state.last_drt_violations, "live_iter_s": round(live_s, 1)})
    return "GATE_C_ABORT", out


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
    return _check_live_gate_c_walltime(state, profile, metrics, now_ts)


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
    floor = float(profile.get("stall_cpu_floor_pct", 5.0))
    if write_lock_active or cpu_pct >= floor:
        state.last_log_growth_ts = now_ts
        return False
    return (now_ts - state.last_log_growth_ts) >= float(profile.get("stall_timeout_s", 600.0))


def _is_lock_present(lock_path: Optional[Path]) -> bool:
    """Return True iff optional lock_path is set and exists on disk."""
    if lock_path is None:
        return False
    return lock_path.exists()


def _initial_log_offset(log_path: Path) -> int:
    """Seek to the latest CHIP-CTL run banner when present so stale aborted runs are ignored."""
    if not log_path.is_file():
        return 0
    raw = log_path.read_bytes()
    pos = raw.rfind(b"=== [V-MAX-12 CHIP-CTL")
    return pos if pos >= 0 else 0


def _init_watch_session(
    pgid: int,
    log_path: Path,
    profile_name: str,
    profile_overrides: Optional[Dict[str, object]],
) -> Tuple[Dict[str, object], SentinelWatchState]:
    """Load profile with optional overrides and initialize watch state counters."""
    profile = load_sentinel_profile(profile_name)
    if profile_overrides:
        profile.update(profile_overrides)
    now0 = time.monotonic()
    state = SentinelWatchState(
        log_offset=_initial_log_offset(log_path),
        last_log_growth_ts=now0,
        last_cpu_ticks=read_pgid_cpu_ticks(pgid),
        last_cpu_sample_ts=now0,
    )
    return profile, state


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
    profile, state = _init_watch_session(pgid, log_path, profile_name, profile_overrides)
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


def _deliver_anomaly_signal(reason: str, pgid: int) -> str:
    """Cleanly terminate on MODE_VIOLATION / GATE_B_ABORT / GATE_C_ABORT, else freeze via SIGSTOP."""
    if reason == "MODE_VIOLATION":
        terminate_group_fast(pgid)
        return "HARD_STOP_BEFORE_WRITE_DB"
    if reason in ("GATE_B_ABORT", "GATE_C_ABORT"):
        terminate_group_fast(pgid)
        return "CLEAN_TERMINATE_EARLY_ABORT"
    signal_group_safe(pgid, signal.SIGSTOP)
    return "SIGSTOP_FROZEN"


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
    """Respect live write.lock up to 120s (recovering dead locks), then HARD_STOP or SIGSTOP."""
    max_wait = float(profile.get("write_lock_max_wait_s", 120.0))
    waited_flag, waited_s, stale_rec = wait_for_write_lock_clear(write_lock_path, max_wait_s=max_wait)
    merged = dict(detail_metrics)
    merged["write_lock_respected"] = waited_flag
    merged["write_lock_waited_s"] = waited_s
    merged["stale_write_lock_recovered"] = stale_rec
    action = _deliver_anomaly_signal(reason, pgid)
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
    enriched = dict(metrics)
    if state.gate_a_summary:
        enriched["gate_a"] = state.gate_a_summary
    if state.drt_history:
        enriched["drt_curve"] = [f"iter{it}:{v}" for it, v in state.drt_history[-12:]]
    payload: Dict[str, object] = {
        "schema": "WO_TELEMETRY_SENTINEL_V1",
        "event_utc": utc_now_iso(),
        "reason": reason,
        "action": action,
        "profile": profile_name.upper(),
        "pid": pid,
        "pgid": pgid,
        "checkpoint_sha256": checkpoint_sha256,
        "metrics": enriched,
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
            "import time\n"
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
    """Test B: Sentinel waits cleanly while exclusive O_EXCL write.lock is held by live worker."""
    with tempfile.TemporaryDirectory(prefix="vmax_sent_testB_") as td:
        base = Path(td)
        log_p = base / "worker_b.log"
        lock_p = base / "write.lock"
        odb_p = base / "out.odb"
        ev_p = base / "event_b.json"
        lock_p.write_text(json.dumps({"pid": os.getpid(), "ts_epoch": round(time.time(), 3)}) + "\n", encoding="utf-8")
        code = (
            f"import os, pathlib, time\n"
            f"lock_p = pathlib.Path({str(lock_p)!r})\n"
            f"odb_p = pathlib.Path({str(odb_p)!r})\n"
            "for v in [(1,300),(2,299),(3,298),(4,297)]:\n"
            "  print(f'dirty_nets=8\\nEnd of {v[0]}th optimization iteration\\nNumber of violations = {v[1]}', flush=True)\n"
            "time.sleep(0.35)\n"
            "tmp_p = odb_p.with_suffix('.odb.tmp')\n"
            "tmp_p.write_bytes(b'VMAX_ATOMIC_ODB_PAYLOAD_' * 4096)\n"
            "os.replace(str(tmp_p), str(odb_p))\n"
            "lock_p.unlink(missing_ok=True)\n"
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
        gold_p.write_bytes(b"GOLD_QUAD_ZERO_IMMUTABLE_ODB_V1")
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
