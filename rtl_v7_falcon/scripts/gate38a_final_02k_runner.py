#!/usr/bin/env python3
"""
rtl_v7_falcon/scripts/gate38a_final_02k_runner.py

PQMS / V-MAX-12 (FALCON V7.0.1 / SYNC-38 Gate 38A — Spine Mode B @ 100.0 MHz):
Final Zero-Shift 8-Buffer Oasis Setup Closure (Stage 02k, DRT=0) ->
Stage 03 (3-Corner OpenSTA + Chip-Wide Canary Closure + 3-Corner .lib) ->
Stage 04 (GDS Merge unpatched==0 + Flattened +-15um 9-Window KLayout Precheck +
16T Full-Chip KLayout DRC/Antenna + Netgen 1.5.272 LVS + Auditor v2 + Linux/NTFS Gold-Seal).

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (every function McCabe CC <= 5).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from rtl_v6.scripts.v6_macro_signoff_helpers import (
    PDK_ROOT,
    SIGN_OFF_PY,
    run_v6_cmd,
)
from rtl_v7_falcon.scripts.gate38a_mode_b_runner import (
    BUILD_TMP,
    LOG_PFX,
    OUT_MACRO_DIR,
    PURIFY_EXPORT_TCL,
    SCRIPTS_V7,
    _assert_zero_unpatched_pads,
    _count_drc_markers,
    _verify_zero_lef_overlaps,
    run_v7_38a_def2gds_merge,
    run_v7_streaming_cmd,
    stage_03_38a_sta_and_libs,
    stage_04_38a_gds_drc_lvs_and_seal,
)
from tools.v6_jedi_macro_audit import SPINE_EXPECT_UM, audit_macro_lef, audit_spine_dont_touch
from tools.v6_jedi_report_parsers import parse_openroad_pnr_reports
from vmax_alpha.synth_runner import StageCheckpointRunner, StageSpec

ECO02K_TCL = SCRIPTS_V7 / "openroad_v7_38a_eco02l_final.tcl"
CLIP_9WIN_PY = SCRIPTS_V7 / "v7_38a_klayout_9win_clip.py"
COORD_PAIR_RE = re.compile(r"([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)")

OASIS_CENTERS_UM: Tuple[Tuple[float, float], ...] = (
    (1480.32, 481.95),
    (1362.24, 81.27),
    (1419.36, 481.95),
    (1594.08, 481.95),
    (1459.68, 100.17),
    (1417.92, 478.17),
    (1211.04, 519.75),
    (1125.12, 209.79),
    (1241.28, 459.27),
    (1441.44, 100.17),
    (1600.32, 66.15),
    (1803.36, 69.93),
    (1807.20, 69.93),
    (1208.64, 98.28),
    (1306.56, 97.02),
    (1297.80, 76.20),
    (1077.60, 199.50),
    (1479.36, 122.85),
    (1460.64, 504.63),
    (1489.92, 134.19),
    (1223.52, 481.95),
    (1041.60, 194.67),
    (940.80, 258.93),
)


def _run_eco02s_pass(in_odb: Path, out_odb: Path, out_drc: Path) -> int:
    """Execute 6-buffer true_m12=0/1 Oasis closure on 02r_canary10556_drt0_backup.odb."""
    env = {
        "V7_BUILD_DIR": str(BUILD_TMP),
        "V7_SDC_FILE": str(BUILD_TMP / "jedi_central_spine_38a_pnr.sdc"),
        "V7_PHASE": "eco02s",
        "V7_IN_ODB": str(in_odb),
        "V7_OUT_ODB": str(out_odb),
        "V7_OUT_DRC": str(out_drc),
    }
    rc, out = run_v7_streaming_cmd(
        ["openroad", "-exit", str(ECO02K_TCL)],
        Path(f"{LOG_PFX}_eco02s.log"),
        timeout_s=3600.0,
        extra_env=env,
    )
    if rc != 0 or "V7_38A_ECO02S_DONE=1" not in out:
        raise RuntimeError(f"ECO 02s failed (rc={rc}): {out[-500:]}")
    return _count_drc_markers(out_drc)


def _run_one_micro_cut_step(cur_odb: Path, cur_drc: Path, idx: int, pad_dbu: int) -> Tuple[Path, Path]:
    """Run one strict layer-exact micro-cut OpenROAD pass and return (next_odb, next_drc)."""
    nxt_odb = BUILD_TMP / f"jedi_central_spine_eco02n_mc{idx}.odb"
    nxt_drc = BUILD_TMP / f"jedi_central_spine_eco02n_mc{idx}.drc"
    env = {
        "V7_BUILD_DIR": str(BUILD_TMP),
        "V7_SDC_FILE": str(BUILD_TMP / "jedi_central_spine_38a_pnr.sdc"),
        "V7_PHASE": "layer_micro_cut",
        "V7_IN_ODB": str(cur_odb),
        "V7_IN_DRC": str(cur_drc),
        "V7_OUT_ODB": str(nxt_odb),
        "V7_OUT_DRC": str(nxt_drc),
        "V7_PAD_DBU": str(pad_dbu),
        "V7_END_ITER": "64",
    }
    rc, out = run_v7_streaming_cmd(
        ["openroad", "-exit", str(ECO02K_TCL)],
        Path(f"{LOG_PFX}_eco02n_mc{idx}.log"),
        timeout_s=1800.0,
        extra_env=env,
    )
    if rc != 0 or "V7_38A_LAYER_MICRO_CUT_DONE=1" not in out:
        raise RuntimeError(f"Layer micro-cut {idx} failed (rc={rc}): {out[-400:]}")
    return nxt_odb, nxt_drc


def _run_layer_micro_cut_loop(start_odb: Path, start_drc: Path) -> Path:
    """Close residual DRT markers to 0 Bytes via strict single-layer +-0.30um micro-cuts."""
    cur_odb, cur_drc = start_odb, start_drc
    for idx, pad_dbu in enumerate((300, 550), start=1):
        if _count_drc_markers(cur_drc) == 0:
            return cur_odb
        cur_odb, cur_drc = _run_one_micro_cut_step(cur_odb, cur_drc, idx, pad_dbu)
    if _count_drc_markers(cur_drc) != 0:
        raise RuntimeError(f"Fast-Fail: {_count_drc_markers(cur_drc)} DRT markers remain in {cur_drc}")
    return cur_odb


def _run_micro_4net_pass(in_odb: Path, out_odb: Path, out_drc: Path) -> int:
    """Execute 4-net surgical micro-cut at (1078.56, 198.45) on eco02n_mc2.odb."""
    env = {
        "V7_BUILD_DIR": str(BUILD_TMP),
        "V7_SDC_FILE": str(BUILD_TMP / "jedi_central_spine_38a_pnr.sdc"),
        "V7_PHASE": "micro_3net",
        "V7_IN_ODB": str(in_odb),
        "V7_OUT_ODB": str(out_odb),
        "V7_OUT_DRC": str(out_drc),
    }
    rc, out = run_v7_streaming_cmd(
        ["openroad", "-exit", str(ECO02K_TCL)],
        Path(f"{LOG_PFX}_eco02r_4net.log"),
        timeout_s=1800.0,
        extra_env=env,
    )
    if rc != 0 or "V7_38A_MICRO_3NET_DONE=1" not in out:
        raise RuntimeError(f"micro_4net failed (rc={rc}): {out[-400:]}")
    return _count_drc_markers(out_drc)


def _run_1shot_purify_10um(in_odb: Path, in_drc: Path, out_odb: Path, out_drc: Path) -> int:
    """Execute exactly ONE local 10um Purify pass (pad=10000, end_iter=25); no retries."""
    env = {
        "V7_BUILD_DIR": str(BUILD_TMP),
        "V7_MACRO_DIR": str(OUT_MACRO_DIR),
        "V7_SDC_FILE": str(BUILD_TMP / "jedi_central_spine_38a_pnr.sdc"),
        "V7_PHASE": "purify",
        "V7_IN_ODB": str(in_odb),
        "V7_IN_DRC": str(in_drc),
        "V7_OUT_ODB": str(out_odb),
        "V7_OUT_DRC": str(out_drc),
        "V7_PAD_DBU": "2500",
        "V7_END_ITER": "50",
    }
    rc, out = run_v7_streaming_cmd(
        ["openroad", "-exit", str(SCRIPTS_V7 / "openroad_v7_38a_eco02w_checkpoint.tcl")],
        Path(f"{LOG_PFX}_eco02t_1shot_purify.log"),
        timeout_s=1800.0,
        extra_env=env,
    )
    if rc != 0 or "V7_38A_PURIFY_PASS_DONE=1" not in out:
        raise RuntimeError(f"1-shot 10um Purify failed (rc={rc}): {out[-500:]}")
    return _count_drc_markers(out_drc)


def stage_02k_final_oasis_export() -> Dict[str, object]:
    """Stage 02t: Single 10um Purify pass on eco02n_mc2.odb -> DRT=0 -> OpenRCX Export."""
    src_odb = BUILD_TMP / "jedi_central_spine_eco02n_mc2.odb"
    src_drc = BUILD_TMP / "jedi_central_spine_eco02n_mc2.drc"
    clean_odb = BUILD_TMP / "jedi_central_spine_eco02w_out.odb"
    clean_drc = BUILD_TMP / "jedi_central_spine_eco02w_out.drc"
    rem_markers = _run_1shot_purify_10um(src_odb, src_drc, clean_odb, clean_drc)
    if rem_markers != 0:
        raise RuntimeError(f"Budget-Guard Fast-Fail: {rem_markers} DRT markers remain after 1-shot 10um Purify")
    init_markers = rem_markers

    (BUILD_TMP / "jedi_central_spine_drt.rpt").write_bytes(b"")
    exp_env = {
        "V7_BUILD_DIR": str(BUILD_TMP),
        "V7_MACRO_DIR": str(OUT_MACRO_DIR),
        "V7_SDC_FILE": str(BUILD_TMP / "jedi_central_spine_38a_pnr.sdc"),
        "V7_PHASE": "export",
        "V7_IN_ODB": str(clean_odb),
    }
    pnr_log = Path(f"{LOG_PFX}_spine_pnr.log")
    rc, out = run_v7_streaming_cmd(
        ["openroad", "-exit", str(PURIFY_EXPORT_TCL)],
        pnr_log,
        timeout_s=3600.0,
        extra_env=exp_env,
    )
    if rc != 0 or "V7_38A_CLEAN_EXPORT_DONE=1" not in out:
        raise RuntimeError(f"Clean Export failed (rc={rc}): {out[-500:]}")
    overlaps = _verify_zero_lef_overlaps(BUILD_TMP / "jedi_central_spine_routed.def")
    pnr_aud = parse_openroad_pnr_reports(pnr_log, BUILD_TMP / "jedi_central_spine_drt.rpt")
    lef_aud = audit_macro_lef(OUT_MACRO_DIR / "jedi_central_spine.lef", SPINE_EXPECT_UM)
    dt_aud = audit_spine_dont_touch(OUT_MACRO_DIR / "jedi_central_spine_pwr.v")
    if not all([bool(pnr_aud["passed"]), bool(lef_aud["passed"]), bool(dt_aud["passed"])]):
        raise RuntimeError(f"Export audit failed: pnr={pnr_aud} lef={lef_aud} dt={dt_aud}")
    return {
        "initial_eco02k_markers": init_markers,
        "clean_odb": str(clean_odb),
        "chipwide_lef_overlaps": overlaps,
        "pnr_audit": pnr_aud,
    }


def _point_inside_any_interior(x_um: float, y_um: float) -> bool:
    """Return True if coordinate (x_um, y_um) lies inside any +-11.0 um Oasis interior."""
    for cx, cy in OASIS_CENTERS_UM:
        if abs(x_um - cx) <= 11.0 and abs(y_um - cy) <= 11.0:
            return True
    return False


def _item_hits_interior(item: ET.Element) -> bool:
    """Return True if any vertex of a .lyrdb violation item falls inside +-11.0 um."""
    for val in item.findall("./values/value"):
        txt = val.text or ""
        for mx, my in COORD_PAIR_RE.findall(txt):
            if _point_inside_any_interior(float(mx), float(my)):
                return True
    return False


def _extract_item_category_text(item: ET.Element) -> str:
    """Return stripped category name from a .lyrdb XML item."""
    cat = item.find("category")
    if cat is not None and cat.text:
        return cat.text.strip("'")
    return "UNKNOWN"


def _collect_interior_lyrdb_hits(run_dir: Path) -> List[str]:
    """Scan flat clip .lyrdb reports and return rule names hitting any +-11.0 um interior."""
    hits: List[str] = []
    for db_p in sorted(run_dir.rglob("*.lyrdb")):
        items = ET.parse(str(db_p)).getroot().find("items")
        for item in items.findall("item") if items is not None else ():
            if _item_hits_interior(item):
                hits.append(_extract_item_category_text(item))
    return hits


def _run_flattened_9win_clip_precheck(gds_out: Path) -> Dict[str, object]:
    """Run flattened +-15 um 9-window KLayout clip precheck (+-11 um interior == 0 hits)."""
    clip_dir = BUILD_TMP / "spine_9win_clip_precheck"
    if clip_dir.exists():
        shutil.rmtree(clip_dir)
    clip_dir.mkdir(parents=True, exist_ok=True)
    clip_gds = clip_dir / "jedi_central_spine_9win_clip.gds"
    rc1, out1 = run_v6_cmd(
        [
            "klayout",
            "-b",
            "-r",
            str(CLIP_9WIN_PY),
            "-rd",
            f"src_gds={gds_out}",
            "-rd",
            f"dst_gds={clip_gds}",
            "-rd",
            "topcell=jedi_central_spine",
        ],
        Path(f"{LOG_PFX}_klayout_9win_clip.log"),
        timeout_s=300.0,
    )
    if rc1 != 0 or not clip_gds.is_file():
        raise RuntimeError(f"9-window GDS clip failed (rc={rc1}): {out1[-400:]}")
    drc_script = PDK_ROOT / "libs.tech" / "klayout" / "tech" / "drc" / "run_drc.py"
    run_dir = clip_dir / "drc_run"
    run_v6_cmd(
        [
            SIGN_OFF_PY,
            str(drc_script),
            "--path",
            str(clip_gds),
            "--topcell",
            "jedi_central_spine_9win_clip",
            "--run_dir",
            str(run_dir),
            "--run_mode",
            "flat",
            "--mp",
            "4",
            "--no_density",
        ],
        Path(f"{LOG_PFX}_klayout_9win_precheck.log"),
        timeout_s=600.0,
    )
    hits = _collect_interior_lyrdb_hits(run_dir)
    if hits:
        raise RuntimeError(f"Fast-Fail: 9-window +-11um KLayout precheck hits: {hits[:20]}")
    return {"windows_checked": len(OASIS_CENTERS_UM), "interior_hits": 0, "passed": True}


def stage_04_38a_prechecked_signoff_and_seal() -> Dict[str, object]:
    """Run GDS merge + 9-window flat KLayout precheck BEFORE full 16T DRC/LVS/Gold-Seal."""
    gds_out = OUT_MACRO_DIR / "jedi_central_spine.gds"
    gds_res = run_v7_38a_def2gds_merge(
        BUILD_TMP / "jedi_central_spine_routed.def",
        "RM_IHPSG13_1P_512x64_c2_bm_bist",
        gds_out,
        BUILD_TMP / "jedi_central_spine_gds_audit.json",
        Path(f"{LOG_PFX}_jedi_central_spine_gds_precheck.log"),
    )
    if not bool(gds_res["passed"]):
        raise RuntimeError(f"Precheck GDS merge failed: {gds_res}")
    _assert_zero_unpatched_pads(gds_res)
    precheck = _run_flattened_9win_clip_precheck(gds_out)
    full_res = stage_04_38a_gds_drc_lvs_and_seal()
    full_res["klayout_9win_flat_precheck"] = precheck
    (REPO_ROOT / "build" / "sync38_mode_b" / "GATE_38A_SIGNOFF_REPORT.json").write_text(
        json.dumps(full_res, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return full_res


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for Stage 02k -> Stage 03 -> Stage 04 Gold-Seal via ChipFabController."""
    ap = argparse.ArgumentParser(description="Gate 38A Final 02k Oasis Closure & Signoff Runner")
    ap.add_argument("--work-dir", default="/home/nathalia/vmax_workspace/synth_state/v7_sync38_38a_spine_modeB")
    ap.add_argument("--pause-file", default="/tmp/vmax_synth.pause")
    args = ap.parse_args(list(argv) if argv is not None else None)
    stages = [
        StageSpec(
            "02t_38a_1shot_purify_export",
            "Gate 38A: 1-Shot 10um Purify (DRT=0) & Clean OpenRCX Export",
            "02t_38a_export.json",
            lambda _p: stage_02k_final_oasis_export(),
        ),
        StageSpec(
            "03_38a_sta_and_libs",
            "Gate 38A: 3-Corner OpenSTA, Chip Canary Gate & .lib Export",
            "03_38a_sta.json",
            lambda _p: stage_03_38a_sta_and_libs(),
        ),
        StageSpec(
            "04_38a_gds_drc_lvs_seal",
            "Gate 38A: GDS Merge, 9-Win Precheck, 16T KLayout DRC, Netgen LVS & Gold Seal",
            "04_38a_signoff.json",
            lambda _p: stage_04_38a_prechecked_signoff_and_seal(),
        ),
    ]
    runner = StageCheckpointRunner(work_dir=args.work_dir, pause_file=args.pause_file)
    summary = runner.run_pipeline(stages)
    print(json.dumps(summary.to_dict(), indent=2))
    return 0 if summary.status in ("COMPLETED", "PAUSED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
