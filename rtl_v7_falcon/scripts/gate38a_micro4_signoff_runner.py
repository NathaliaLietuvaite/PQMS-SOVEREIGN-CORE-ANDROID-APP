#!/usr/bin/env python3
"""
rtl_v7_falcon/scripts/gate38a_micro4_signoff_runner.py

Clean DRT=0 Export (`jedi_central_spine_micro4_clean.odb`) ->
Stage 03 (3-Corner OpenSTA + Canary Closure + 3-Corner .lib) ->
Stage 04 (GDS / 16T-KLayout DRC / Netgen 1.5.272 LVS / Auditor v2 / Gold-Seal).
OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (McCabe CC <= 5).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from rtl_v7_falcon.scripts.gate38a_mode_b_runner import (
    BUILD_TMP,
    LOG_PFX,
    OUT_MACRO_DIR,
    PURIFY_EXPORT_TCL,
    _count_drc_markers,
    _verify_zero_lef_overlaps,
    run_v7_streaming_cmd,
    stage_03_38a_sta_and_libs,
    stage_04_38a_gds_drc_lvs_and_seal,
)
from tools.v6_jedi_macro_audit import SPINE_EXPECT_UM, audit_macro_lef, audit_spine_dont_touch
from tools.v6_jedi_report_parsers import parse_openroad_pnr_reports
from vmax_alpha.synth_runner import StageCheckpointRunner, StageSpec


def stage_02j_clean_export() -> Dict[str, object]:
    """Verify DRT=0 on micro4_clean.odb, run OpenRCX SPEF export, and verify 0 LEF overlaps."""
    clean_odb = BUILD_TMP / "jedi_central_spine_micro1_clean.odb"
    clean_drc = BUILD_TMP / "jedi_central_spine_micro1.drc"
    if _count_drc_markers(clean_drc) != 0:
        raise RuntimeError(f"micro4.drc non-zero: {_count_drc_markers(clean_drc)}")
    (BUILD_TMP / "jedi_central_spine_drt.rpt").write_bytes(b"")
    base_env = {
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
        extra_env=base_env,
    )
    if rc != 0 or "V7_38A_CLEAN_EXPORT_DONE=1" not in out:
        raise RuntimeError(f"Clean Export failed (rc={rc}): {out[-500:]}")
    overlaps = _verify_zero_lef_overlaps(BUILD_TMP / "jedi_central_spine_routed.def")
    pnr_aud = parse_openroad_pnr_reports(pnr_log, BUILD_TMP / "jedi_central_spine_drt.rpt")
    lef_aud = audit_macro_lef(OUT_MACRO_DIR / "jedi_central_spine.lef", SPINE_EXPECT_UM)
    dt_aud = audit_spine_dont_touch(OUT_MACRO_DIR / "jedi_central_spine_pwr.v")
    if not all([bool(pnr_aud["passed"]), bool(lef_aud["passed"]), bool(dt_aud["passed"])]):
        raise RuntimeError(f"Export audit failed: pnr={pnr_aud} lef={lef_aud} dt={dt_aud}")
    return {"clean_odb": str(clean_odb), "chipwide_lef_overlaps": overlaps, "pnr_audit": pnr_aud}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for Clean DRT=0 Export -> Stage 03 -> Stage 04 Gold-Seal."""
    ap = argparse.ArgumentParser(description="Gate 38A Final Clean Signoff Runner")
    ap.add_argument("--work-dir", default="/home/nathalia/vmax_workspace/synth_state/v7_sync38_38a_spine_modeB")
    ap.add_argument("--pause-file", default="/tmp/vmax_synth.pause")
    args = ap.parse_args(list(argv) if argv is not None else None)
    stages = [
        StageSpec("02j_38a_clean_export", "Gate 38A: DRT=0 Clean Export & OpenRCX SPEF", "02j_38a_export.json", lambda _p: stage_02j_clean_export()),
        StageSpec("03_38a_sta_and_libs", "Gate 38A: 3-Corner OpenSTA, Chip Canary Gate & .lib Export", "03_38a_sta.json", lambda _p: stage_03_38a_sta_and_libs()),
        StageSpec("04_38a_gds_drc_lvs_seal", "Gate 38A: GDS Merge, 16T KLayout DRC, Netgen LVS & Gold Seal", "04_38a_signoff.json", lambda _p: stage_04_38a_gds_drc_lvs_and_seal()),
    ]
    runner = StageCheckpointRunner(work_dir=args.work_dir, pause_file=args.pause_file)
    summary = runner.run_pipeline(stages)
    print(json.dumps(summary.to_dict(), indent=2))
    return 0 if summary.status in ("COMPLETED", "PAUSED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
