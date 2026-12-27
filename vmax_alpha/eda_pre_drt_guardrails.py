#!/usr/bin/env python3
"""
vmax_alpha/eda_pre_drt_guardrails.py

Canonical Pre-Flight, Fast-Fail, Pre-DRT 3-Corner Timing Gate, and O(1) Hardlink
Snapshot Protection Module for V-MAX-12 / QMK IHP SG13G2 (EC6+) ASIC Pipelines.

Enforces four structural silicon guardrails before multi-hour TritonRoute (DRT):
1. O(1) `cp -al` Hardlink Snapshot Protection (`create_hardlink_snapshot`,
   `prune_stages_with_snapshot`) preserving `.json`, `.odb`, `.v`, `.def`, `.spef`,
   and `.gds` checkpoints at zero extra disk cost before `--fresh` or sub-stage prune.
2. `GPL-0302` Padded-Utilization Density Pre-Flight (`verify_density_preflight`)
   computing cell-pad inflation and SRAM macro keepout prior to `global_placement`.
3. Four Hard Pre-DRT Timing Rules:
   - Stage 03 SPEF degradation reserve (`typ` setup >= +0.45 ns, `-40 C` hold >= +0.22 ns)
   - Stage `04a_grt` post-global-route parasitic repair (`render_04a_grt_repair_tcl`)
   - 60 s 3-Corner Fast-Fail Gate (`verify_04a_grt_fast_fail_gate`: GRT overflow == 0,
     `typ` setup >= +0.30 ns, `fast -40 C` hold >= +0.18 ns, `slow +125 C` setup >= +0.30 ns)
   - Generous SRAM `A_ADDR[*]` / `A_DIN[*]` Hold ECO Cushion (`>= +0.200 ns` = `+80 ps`
     above `+0.120 ns` signoff floor via `verify_sram_eco_hold_cushion`).
4. Atomic `04a / 04b / 04c` Sub-Checkpoint Builder (`build_stage04_atomic_subcheckpoints`)
   decoupling `04a_grt`, `04b_drt`, and `04c_spef` in `StageCheckpointRunner`.

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (max McCabe CC <= 5).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
from typing import Callable, Dict, List, Mapping, Sequence

from vmax_alpha.synth_runner import DEFAULT_MANIFEST_NAME, StageSpec, atomic_write_json

PROTECTED_BUILD_SUFFIXES = (".v", ".odb", ".def", ".spef", ".gds", ".lyrdb", ".out", ".sdc")


class PreFlightGateError(RuntimeError):
    """Raised when an EDA pre-flight or pre-DRT fast-fail timing gate trips."""


def _utc_stamp() -> str:
    """Return compact UTC timestamp for snapshot folder names."""
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")


def _link_or_copy_file(src: Path, dst: Path) -> int:
    """Create O(1) POSIX hardlink (falling back to copy2 across filesystems)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)
    return src.stat().st_size


def _snapshot_json_files(work_dir: Path, snap_dir: Path) -> List[str]:
    """Hardlink top-level verified stage JSON checkpoints into snap_dir."""
    linked: List[str] = []
    if not work_dir.is_dir():
        return linked
    for item in sorted(work_dir.glob("*.json")):
        if item.is_file():
            _link_or_copy_file(item, snap_dir / item.name)
            linked.append(item.name)
    return linked


def _snapshot_build_artifacts(build_dir: Path, snap_build_dir: Path) -> List[str]:
    """Hardlink heavy `.odb/.v/.def/.spef/.gds` build artifacts at O(1) disk cost."""
    linked: List[str] = []
    if not build_dir.is_dir():
        return linked
    for item in sorted(build_dir.iterdir()):
        if item.is_file() and item.suffix in PROTECTED_BUILD_SUFFIXES:
            _link_or_copy_file(item, snap_build_dir / item.name)
            linked.append(f"build/{item.name}")
    return linked


def create_hardlink_snapshot(work_dir: Path, label: str = "pre_op") -> str:
    """Create an O(1) hardlink snapshot (`cp -al` semantics) of checkpoints and build DBs."""
    clean_lbl = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in label)
    snap_dir = work_dir / "snapshots" / f"snap_{_utc_stamp()}_{clean_lbl}"
    snap_dir.mkdir(parents=True, exist_ok=True)
    files = _snapshot_json_files(work_dir, snap_dir)
    files.extend(_snapshot_build_artifacts(work_dir / "build", snap_dir / "build"))
    atomic_write_json(
        snap_dir / "snapshot_receipt.json",
        {
            "label": clean_lbl,
            "file_count": len(files),
            "files": files,
            "snapshot_dir": str(snap_dir),
        },
    )
    return str(snap_dir)


def prune_stages_with_snapshot(
    work_dir: Path,
    stage_ids: Sequence[str],
    label: str = "substage_prune",
) -> Dict[str, object]:
    """Take a hardlink snapshot first, then atomically prune selected stage IDs."""
    snap_dir = create_hardlink_snapshot(work_dir, label=label)
    removed: List[str] = []
    for st_id in stage_ids:
        art = work_dir / f"{st_id}.json"
        if art.is_file():
            art.unlink()
            removed.append(art.name)
    manifest_p = work_dir / DEFAULT_MANIFEST_NAME
    if manifest_p.is_file():
        data = json.loads(manifest_p.read_text(encoding="utf-8"))
        stages_map = data.get("stages", {})
        if isinstance(stages_map, dict):
            for st_id in stage_ids:
                stages_map.pop(st_id, None)
        atomic_write_json(manifest_p, data)
    return {"snapshot_dir": snap_dir, "pruned_stage_ids": list(stage_ids), "removed_files": removed}


def verify_density_preflight(
    core_area_um2: float,
    macro_keepout_area_um2: float,
    stdcell_area_um2: float,
    target_density: float,
    pad_left_sites: int = 2,
    pad_right_sites: int = 2,
    avg_cell_sites: float = 8.5,
) -> Dict[str, float]:
    """Fail-fast (<1 ms) if OpenROAD `-density` is below padded utilization + 5% headroom."""
    placeable_um2 = core_area_um2 - macro_keepout_area_um2
    if placeable_um2 <= 0.0:
        raise PreFlightGateError("Non-positive placeable core area after SRAM macro halos")
    pad_factor = 1.0 + float(max(0, pad_left_sites) + max(0, pad_right_sites)) / max(2.0, avg_cell_sites)
    raw_util = stdcell_area_um2 / placeable_um2
    padded_util = raw_util * pad_factor
    min_safe_density = round(padded_util + 0.05, 4)
    if target_density < min_safe_density or target_density > 0.88:
        raise PreFlightGateError(
            f"GPL-0302 Density Pre-Flight VETO: target_density={target_density:.4f} "
            f"vs padded_util={padded_util:.4f} (use >= {min_safe_density:.4f} and <= 0.88)"
        )
    return {
        "raw_utilization": round(raw_util, 4),
        "padded_utilization": round(padded_util, 4),
        "min_safe_density": min_safe_density,
        "target_density": round(target_density, 4),
    }


def verify_stage03_cts_reserve(
    typ_setup_slack_ns: float,
    fast_m40c_hold_slack_ns: float,
    min_typ_setup_ns: float = 0.45,
    min_fast_hold_ns: float = 0.22,
) -> Dict[str, float]:
    """Rule 1: Enforce SPEF degradation reserve (+0.45 ns setup, +0.22 ns -40C hold) in Stage 03."""
    if typ_setup_slack_ns < min_typ_setup_ns or fast_m40c_hold_slack_ns < min_fast_hold_ns:
        raise PreFlightGateError(
            f"Stage 03 CTS Reserve VETO: typ_setup={typ_setup_slack_ns:.4f}ns (need >={min_typ_setup_ns:.2f}ns), "
            f"fast_m40c_hold={fast_m40c_hold_slack_ns:.4f}ns (need >={min_fast_hold_ns:.2f}ns)"
        )
    return {
        "typ_setup_slack_ns": round(typ_setup_slack_ns, 4),
        "fast_m40c_hold_slack_ns": round(fast_m40c_hold_slack_ns, 4),
    }


def render_04a_grt_repair_tcl(
    setup_margin_ns: float = 0.35,
    hold_margin_ns: float = 0.20,
    congestion_iters: int = 50,
) -> str:
    """Rule 2: Emit mandatory post-Global-Route parasitic timing repair Tcl block before DRT."""
    lines = [
        f"global_route -congestion_iterations {int(congestion_iters)} -allow_congestion -verbose",
        "estimate_parasitics -global_routing",
        f"repair_timing -setup -hold -setup_margin {setup_margin_ns:.2f} -hold_margin {hold_margin_ns:.2f}",
        "detailed_placement",
        "check_placement -verbose",
        "global_connect",
        f"global_route -congestion_iterations {int(congestion_iters) * 2} -verbose",
    ]
    return "\n".join(lines) + "\n"


def verify_04a_grt_fast_fail_gate(
    grt_overflow: int,
    typ_setup_slack_ns: float,
    fast_m40c_hold_slack_ns: float,
    slow_125c_setup_slack_ns: float,
) -> Dict[str, object]:
    """Rule 3: Hard 60 s Pre-DRT 3-Corner & Congestion Fast-Fail Gate prior to TritonRoute."""
    reasons: List[str] = []
    if grt_overflow > 0:
        reasons.append(f"grt_overflow={grt_overflow} (>0)")
    if typ_setup_slack_ns < 0.30:
        reasons.append(f"typ_setup={typ_setup_slack_ns:.4f}ns (<+0.30ns)")
    if fast_m40c_hold_slack_ns < 0.18:
        reasons.append(f"fast_m40c_hold={fast_m40c_hold_slack_ns:.4f}ns (<+0.18ns)")
    if slow_125c_setup_slack_ns < 0.30:
        reasons.append(f"slow_125c_setup={slow_125c_setup_slack_ns:.4f}ns (<+0.30ns)")
    if reasons:
        raise PreFlightGateError("04a_grt Pre-DRT Fast-Fail VETO: " + ", ".join(reasons))
    return {
        "gate": "04a_grt_3corner_fast_fail",
        "passed": True,
        "grt_overflow": grt_overflow,
        "typ_setup_slack_ns": round(typ_setup_slack_ns, 4),
        "fast_m40c_hold_slack_ns": round(fast_m40c_hold_slack_ns, 4),
        "slow_125c_setup_slack_ns": round(slow_125c_setup_slack_ns, 4),
    }


def verify_sram_eco_hold_cushion(
    endpoint_hold_slacks_ns: Mapping[str, float],
    signoff_floor_ns: float = 0.120,
    min_extra_cushion_ns: float = 0.080,
) -> Dict[str, object]:
    """Rule 4: Require >= +0.200 ns (+80 ps cushion) on all ECO-repaired SRAM/DFF hold pins."""
    required_ns = round(signoff_floor_ns + min_extra_cushion_ns, 4)
    tight = {
        ep: round(val, 4)
        for ep, val in endpoint_hold_slacks_ns.items()
        if val < required_ns
    }
    if tight:
        raise PreFlightGateError(
            f"SRAM/Hold ECO Cushion VETO (need >= +{required_ns:.4f}ns): {tight}"
        )
    return {
        "required_min_hold_ns": required_ns,
        "verified_endpoints": len(endpoint_hold_slacks_ns),
        "passed": True,
    }


def build_stage04_atomic_subcheckpoints(
    run_04a_grt_gate: Callable[[Path], Dict[str, object]],
    run_04b_drt_route: Callable[[Path], Dict[str, object]],
    run_04c_spef_extract: Callable[[Path], Dict[str, object]],
) -> List[StageSpec]:
    """Split monolithic Stage 04 into atomic `04a_grt`, `04b_drt`, and `04c_spef` checkpoints."""
    return [
        StageSpec(
            "04a_grt_repair_and_3corner_gate",
            "Global Route, GRT Parasitic Timing Repair & 60s 3-Corner Fast-Fail Gate",
            "04a_grt_repair_and_3corner_gate.json",
            run_04a_grt_gate,
        ),
        StageSpec(
            "04b_detailed_route_drt",
            "TritonRoute Detailed Routing (0 DRT Violations, Gated on 04a)",
            "04b_detailed_route_drt.json",
            run_04b_drt_route,
        ),
        StageSpec(
            "04c_openrcx_spef_extract",
            "OpenRCX Detailed SPEF Parasitic Extraction (Decoupled from DRT)",
            "04c_openrcx_spef_extract.json",
            run_04c_spef_extract,
        ),
    ]
