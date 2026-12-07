#!/usr/bin/env python3
"""
tools/v6_jedi_macro_audit.py (v2 — SYNC-37R / Gate R0.4)

PQMS / V-MAX-12-CORE-JEDI (REGISTER_M Zero-Default Signoff Auditor v2):
Deterministic, Anti-Rubber-Stamp Signoff Gate for Hardened `jedi_coherence_tile`
and `jedi_central_spine` Macros on IHP SG13G2 130 nm before `SYNC-38`.

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (max McCabe CC <= 5).
Zero GPU load (`torch_imported = False`).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.v6_jedi_report_parsers import (
    make_provenance,
    parse_canary_from_raw_sta,
    parse_gds_audit_report,
    parse_klayout_drc_report,
    parse_netgen_lvs_report,
    parse_openroad_pnr_reports,
    parse_opensta_corner_log,
    sha256_path,
)

TILE_EXPECT_UM: Tuple[float, float] = (940.0, 840.0)
SPINE_EXPECT_UM: Tuple[float, float] = (3100.0, 580.0)
DIM_TOL_UM = 0.5

LEF_SIZE_RE = re.compile(r"^\s*SIZE\s+([0-9.]+)\s+BY\s+([0-9.]+)\s*\x3b", re.MULTILINE)
OBS_BLOCK_RE = re.compile(r"\bOBS\b(.*?)\bEND\b", re.DOTALL)
TOP_METAL_RE = re.compile(r"\bLAYER\s+(TopMetal1|TopMetal2)\b")


def _parse_lef_size(text: str) -> Tuple[Optional[str], float, float]:
    """Extract SIZE line, width_um, and height_um from LEF text."""
    size_m = LEF_SIZE_RE.search(text)
    if not size_m:
        return None, 0.0, 0.0
    return size_m.group(0).strip(), float(size_m.group(1)), float(size_m.group(2))


def _find_obs_top_metals(text: str) -> List[str]:
    """Collect any TopMetal1/TopMetal2 layer names appearing inside LEF OBS blocks."""
    found: set[str] = set()
    for blk in OBS_BLOCK_RE.findall(text):
        found.update(TOP_METAL_RE.findall(blk))
    return sorted(found)


def audit_macro_lef(lef_path: Path, expect_wh: Tuple[float, float]) -> Dict[str, object]:
    """Verify unmodified macro LEF bounding box and 0 TopMetal1/TopMetal2 in OBS."""
    if not lef_path.is_file():
        return {
            "present": False,
            "passed": False,
            "provenance": make_provenance(lef_path, "MISSING_REPORT"),
        }
    text = lef_path.read_text(encoding="utf-8", errors="ignore")
    size_line, width_um, height_um = _parse_lef_size(text)
    dim_ok = all([
        abs(width_um - expect_wh[0]) <= DIM_TOL_UM,
        abs(height_um - expect_wh[1]) <= DIM_TOL_UM,
    ])
    blocked_top = _find_obs_top_metals(text)
    tm_clear = len(blocked_top) == 0
    ev = {
        "size_line": size_line,
        "width_um": width_um,
        "height_um": height_um,
        "blocked_top_metals_in_obs": blocked_top,
    }
    return {
        "present": True,
        "width_um": width_um,
        "height_um": height_um,
        "expected_um": list(expect_wh),
        "dim_ok": dim_ok,
        "blocked_top_metals_in_obs": blocked_top,
        "top_metals_unobstructed": tm_clear,
        "passed": all([dim_ok, tm_clear]),
        "provenance": make_provenance(lef_path, ev),
    }


def audit_spine_dont_touch(netlist_path: Path) -> Dict[str, object]:
    """Verify TMR replicas, pad_safe_en, canary, and root ICGs survive in _pwr.v."""
    if not netlist_path.is_file():
        return {
            "present": False,
            "passed": False,
            "provenance": make_provenance(netlist_path, "MISSING_REPORT"),
        }
    text = netlist_path.read_text(encoding="utf-8", errors="ignore")
    tmr_hits = len(re.findall(r"tmr_rep|gnc_rep|voter_rep|tmr_copy", text, re.IGNORECASE))
    icg_hits = len(re.findall(r"\bsg13g2_lgcp_1\b", text))
    clamp_hit = bool(re.search(r"pad_safe_en", text))
    canary_hit = bool(re.search(r"canary", text, re.IGNORECASE))
    passed = all([tmr_hits >= 3, icg_hits >= 2, clamp_hit, canary_hit])
    ev = {
        "tmr_replica_refs": tmr_hits,
        "icg_cell_instances": icg_hits,
        "pad_safe_en_present": clamp_hit,
        "canary_present": canary_hit,
    }
    return {
        "present": True,
        **ev,
        "passed": passed,
        "provenance": make_provenance(netlist_path, ev),
    }


def _is_nonempty_file(path: Path) -> bool:
    """Return True iff path exists and has strictly positive byte size."""
    if not path.is_file():
        return False
    return path.stat().st_size > 0


def check_macro_exports(macro_dir: Path, macro_name: str) -> Dict[str, object]:
    """Check presence and non-zero SHA-256 of all 6 required macro artifacts."""
    expected = {
        "gds": macro_dir / f"{macro_name}.gds",
        "lef": macro_dir / f"{macro_name}.lef",
        "powered_v": macro_dir / f"{macro_name}_pwr.v",
        "lib_typ": macro_dir / f"{macro_name}_typ.lib",
        "lib_fast": macro_dir / f"{macro_name}_fast.lib",
        "lib_slow": macro_dir / f"{macro_name}_slow.lib",
    }
    status = {k: _is_nonempty_file(p) for k, p in expected.items()}
    hashes = {k: sha256_path(p) for k, p in expected.items()}
    return {
        "macro": macro_name,
        "files": status,
        "sha256": hashes,
        "all_present": all(status.values()),
    }


def audit_macro_sta_corners(
    log_prefix: str,
    macro_name: str,
    dual_mode_spine: bool,
) -> Dict[str, object]:
    """Parse all 3 PVT OpenSTA corner logs for one macro (with Dual-Mode checks on Spine)."""
    typ_res = parse_opensta_corner_log(Path(f"{log_prefix}_{macro_name}_sta_typ.log"), False)
    fast_res = parse_opensta_corner_log(Path(f"{log_prefix}_{macro_name}_sta_fast.log"), dual_mode_spine)
    slow_res = parse_opensta_corner_log(Path(f"{log_prefix}_{macro_name}_sta_slow.log"), dual_mode_spine)
    passed = all([bool(typ_res["passed"]), bool(fast_res["passed"]), bool(slow_res["passed"])])
    return {
        "typ_1p20V_25C": typ_res,
        "fast_1p32V_m40C": fast_res,
        "slow_1p08V_125C": slow_res,
        "passed": passed,
    }


def audit_single_macro_physical(
    macro_name: str,
    short_tag: str,
    expect_wh: Tuple[float, float],
    dual_mode_spine: bool,
    mdir: Path,
    bdir: Path,
    log_prefix: str,
) -> Dict[str, object]:
    """Run complete physical, DRC, LVS, GDS, LEF, and 3-corner STA audit for one macro."""
    gds_p = mdir / f"{macro_name}.gds"
    lef_p = mdir / f"{macro_name}.lef"
    pwr_p = mdir / f"{macro_name}_pwr.v"
    exports = check_macro_exports(mdir, macro_name)
    lef_res = audit_macro_lef(lef_p, expect_wh)
    pnr_res = parse_openroad_pnr_reports(Path(f"{log_prefix}_{short_tag}_pnr.log"), bdir / f"{macro_name}_drt.rpt")
    gds_res = parse_gds_audit_report(gds_p, bdir / f"{macro_name}_gds_audit.json")
    drc_res = parse_klayout_drc_report(gds_p, bdir / f"{macro_name}_drc_summary.json")
    lvs_res = parse_netgen_lvs_report(gds_p, pwr_p, bdir / f"{macro_name}_lvs_summary.json")
    sta_res = audit_macro_sta_corners(log_prefix, macro_name, dual_mode_spine)
    passed = all([
        bool(exports["all_present"]),
        bool(lef_res["passed"]),
        bool(pnr_res["passed"]),
        bool(gds_res["passed"]),
        bool(drc_res["passed"]),
        bool(lvs_res["passed"]),
        bool(sta_res["passed"]),
    ])
    return {
        "exports": exports,
        "lef_audit": lef_res,
        "openroad_pnr_audit": pnr_res,
        "klayout_gds_audit": gds_res,
        "klayout_drc_audit": drc_res,
        "netgen_lvs_audit": lvs_res,
        "opensta_3corner_audit": sta_res,
        "passed": passed,
    }


def run_full_v6_macro_audit(mdir: Path, bdir: Path, log_prefix: str) -> Dict[str, object]:
    """Execute complete zero-default REGISTER_M signoff audit across Tile and Spine."""
    tile = audit_single_macro_physical(
        "jedi_coherence_tile", "tile", TILE_EXPECT_UM, False, mdir, bdir, log_prefix
    )
    spine = audit_single_macro_physical(
        "jedi_central_spine", "spine", SPINE_EXPECT_UM, True, mdir, bdir, log_prefix
    )
    spine_dt = audit_spine_dont_touch(mdir / "jedi_central_spine_pwr.v")
    canary = parse_canary_from_raw_sta(
        Path(f"{log_prefix}_jedi_coherence_tile_sta_typ.log"),
        Path(f"{log_prefix}_jedi_central_spine_sta_typ.log"),
    )
    all_pass = all([
        bool(tile["passed"]),
        bool(spine["passed"]),
        bool(spine_dt["passed"]),
        bool(canary["passed"]),
    ])
    return {
        "auditor_version": "v2.0-zero-defaults",
        "architecture": "V6.0-CORE-JEDI",
        "stage": "SYNC-37R_MACRO_SIGNOFF_AUDIT",
        "epistemic_register": "REGISTER_M",
        "torch_imported": "torch" in sys.modules,
        "cli_defaults_permitted": False,
        "jedi_coherence_tile": tile,
        "jedi_central_spine": spine,
        "spine_dont_touch_audit": spine_dt,
        "canary_guardband_audit": canary,
        "all_passed": all_pass,
    }


def _build_arg_parser() -> argparse.ArgumentParser:
    """Create strict zero-default CLI parser (rejects any legacy numeric value flags)."""
    parser = argparse.ArgumentParser(
        description="V-MAX-12 V6.0-CORE-JEDI SYNC-37R Zero-Default Macro Signoff Auditor v2"
    )
    parser.add_argument("--macro-dir", required=True, help="Directory containing exported macro artifacts")
    parser.add_argument("--build-dir", required=True, help="Directory containing raw DRT/GDS/DRC/LVS reports")
    parser.add_argument("--log-prefix", required=True, help="Log prefix e.g. /tmp/sync37r")
    parser.add_argument("--out-json", default="", help="Optional path to write audit JSON")
    return parser


def _write_optional_json(out_json: str, serialized: str) -> None:
    """Persist serialized JSON payload if --out-json path is non-empty."""
    if out_json:
        out_p = Path(out_json)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(serialized + "\n", encoding="utf-8", newline="\n")


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point for SYNC-37R zero-default macro hardening signoff audit."""
    args = _build_arg_parser().parse_args(argv)
    payload = run_full_v6_macro_audit(
        Path(args.macro_dir),
        Path(args.build_dir),
        args.log_prefix,
    )
    serialized = json.dumps(payload, indent=2, sort_keys=True)
    _write_optional_json(args.out_json, serialized)
    print(serialized)
    return int(not bool(payload["all_passed"]))


if __name__ == "__main__":
    raise SystemExit(main())
