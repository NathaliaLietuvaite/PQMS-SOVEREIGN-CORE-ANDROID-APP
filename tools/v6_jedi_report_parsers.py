#!/usr/bin/env python3
"""
tools/v6_jedi_report_parsers.py

PQMS / V-MAX-12-CORE-JEDI (SYNC-37R / Gate R0.4..R2 — REGISTER_M Raw-Report Parsers):
Zero-Default, Provenance-Sealed Raw EDA Report Parsers for `tools/v6_jedi_macro_audit.py` v2.

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (max McCabe CC <= 5).
Zero GPU load (torch_imported = False).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DRT_VIOL_RE = re.compile(r"\[INFO DRT-0199\]\s+Number of violations\s*=\s*(\d+)")
TM1_WL_RE = re.compile(r"Total wire length on LAYER TopMetal1\s*=\s*(\d+)\s*um")
TM2_WL_RE = re.compile(r"Total wire length on LAYER TopMetal2\s*=\s*(\d+)\s*um")
ANT_NET_RE = re.compile(r"\[INFO ANT-0002\]\s+Found\s+(\d+)\s+net violations")
ANT_PIN_RE = re.compile(r"\[INFO ANT-0001\]\s+Found\s+(\d+)\s+pin violations")

SPEF_UNMAPPED_RE = re.compile(r"Warning:.*\.spef.*not found", re.IGNORECASE)
SDC_ERR_RE = re.compile(r"(?:^Error:|not allowed)", re.MULTILINE | re.IGNORECASE)
WNS_RE = re.compile(r"^wns(?:\s+max)?\s+([-+]?\d+(?:\.\d+)?)", re.MULTILINE)
TNS_RE = re.compile(r"^tns(?:\s+max)?\s+([-+]?\d+(?:\.\d+)?)", re.MULTILINE)
WS_RE = re.compile(r"^worst slack(?:\s+(?:max|min))?\s+([-+]?\d+(?:\.\d+)?)", re.MULTILINE)

PATH_BLOCK_RE = re.compile(
    r"Startpoint:\s*([^\n]+)\n\s*Endpoint:\s*([^\n]+)\n"
    r"\s*Path Group:\s*([^\n]+)\n\s*Path Type:\s*([^\n]+)(.*?)"
    r"([-+]?\d+(?:\.\d+)?)\s+data arrival time.*?"
    r"([-+]?\d+(?:\.\d+)?)\s+slack\s*\((?:MET|VIOLATED)\)",
    re.DOTALL,
)
CLK_NET_DLY_RE = re.compile(r"([-+]?\d+(?:\.\d+)?)\s+clock network delay")
CANARY_SECTION_RE = re.compile(
    r"===\s*V6_CANARY_PATH_START\s*===(.*?)===\s*V6_CANARY_PATH_END\s*===",
    re.DOTALL,
)
GEAR4_WNS_RE = re.compile(r"V6_GEAR4_SETUP_WNS=([-+]?\d+(?:\.\d+)?)")
GEAR4_HOLD_RE = re.compile(r"V6_GEAR4_HOLD_WNS=([-+]?\d+(?:\.\d+)?)")
LEAK_CNT_RE = re.compile(r"V6_DMA_CORE_10NS_LEAKS=(\d+)")


def sha256_path(path: Path) -> Optional[str]:
    """Return hex SHA-256 of path if readable file, else None."""
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_provenance(path: Path, evidence: object) -> Dict[str, object]:
    """Construct mandatory REGISTER_M provenance block for a raw EDA report."""
    if not path.is_file():
        return {
            "source_report_path": str(path),
            "source_report_sha256": None,
            "timestamp": None,
            "extracted_evidence": "MISSING_REPORT",
        }
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()
    return {
        "source_report_path": str(path),
        "source_report_sha256": sha256_path(path),
        "timestamp": mtime,
        "extracted_evidence": evidence,
    }


def _last_int(pattern: re.Pattern[str], text: str) -> Optional[int]:
    """Return last integer matched by pattern in text, or None."""
    hits = pattern.findall(text)
    if hits:
        return int(hits[-1])
    return None


def _last_float(pattern: re.Pattern[str], text: str) -> Optional[float]:
    """Return last float matched by pattern in text, or None."""
    hits = pattern.findall(text)
    if hits:
        return float(hits[-1])
    return None


def _first_float_zero(pattern: re.Pattern[str], text: str) -> float:
    """Return first float matched by pattern in text, or 0.0."""
    m = pattern.search(text)
    if m:
        return float(m.group(1))
    return 0.0


def _is_nonneg_float(val: Optional[float]) -> bool:
    """Return True iff val is a non-None float >= 0.0."""
    if val is None:
        return False
    return val >= 0.0


def parse_openroad_pnr_reports(pnr_log: Path, drt_rpt: Path) -> Dict[str, object]:
    """Parse raw OpenROAD PnR log & *_drt.rpt for DRT-0199, TopMetal1/2 WL, and Antennas."""
    if not all([pnr_log.is_file(), drt_rpt.is_file()]):
        return {
            "passed": False,
            "reason": "missing_pnr_or_drt_report",
            "pnr_provenance": make_provenance(pnr_log, "MISSING_REPORT"),
            "drt_provenance": make_provenance(drt_rpt, "MISSING_REPORT"),
        }
    txt = pnr_log.read_text(encoding="utf-8", errors="ignore")
    drt_bytes = drt_rpt.stat().st_size
    drt_v = _last_int(DRT_VIOL_RE, txt)
    tm1_um = _last_int(TM1_WL_RE, txt)
    tm2_um = _last_int(TM2_WL_RE, txt)
    ant_fin = _last_int(re.compile(r"V6_ANTENNA_FINAL=(\d+)"), txt)
    ant_net = _last_int(ANT_NET_RE, txt) if ant_fin is None else ant_fin
    ant_pin = _last_int(ANT_PIN_RE, txt) if ant_fin is None else ant_fin
    metrics_ok = all([
        drt_bytes == 0, drt_v == 0, tm1_um == 0, tm2_um == 0, ant_net == 0, ant_pin == 0,
    ])
    ev = {
        "drt_0199_violations": drt_v,
        "drt_rpt_bytes": drt_bytes,
        "topmetal1_routed_um": tm1_um,
        "topmetal2_routed_um": tm2_um,
        "antenna_net_violations": ant_net,
        "antenna_pin_violations": ant_pin,
    }
    return {
        **ev,
        "passed": metrics_ok,
        "pnr_provenance": make_provenance(pnr_log, ev),
        "drt_provenance": make_provenance(drt_rpt, {"drt_rpt_bytes": drt_bytes}),
    }


def _read_json_safe(path: Path) -> Optional[Dict[str, object]]:
    """Read and parse JSON dictionary if path exists and is valid JSON."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def parse_gds_audit_report(gds_path: Path, gds_audit_json: Path) -> Dict[str, object]:
    """Verify KLayout GDSII layer dump matches current .gds SHA-256 and passes FEOL/BEOL/TM/ghost checks."""
    data = _read_json_safe(gds_audit_json)
    gds_sha = sha256_path(gds_path)
    if any([data is None, gds_sha is None]):
        return {
            "passed": False,
            "reason": "missing_gds_or_layer_audit",
            "provenance": make_provenance(gds_audit_json, "MISSING_REPORT"),
        }
    assert data is not None
    sha_match = (data.get("gds_sha256") == gds_sha)
    passed = all([sha_match, data.get("passed") is True])
    ev = {
        "gds_sha256_matches": sha_match,
        "ghost_cell_count": data.get("ghost_cell_count"),
        "feol_present": data.get("feol_present"),
        "beol_m1_m5_present": data.get("beol_m1_m5_present"),
        "topmetal_126_134_zero": data.get("topmetal_126_134_zero"),
        "canonical_layers": data.get("canonical_layers", {}),
    }
    return {**ev, "passed": passed, "provenance": make_provenance(gds_audit_json, ev)}


def _resolve_lyrdb_sha(raw_p: str) -> Tuple[Optional[Path], Optional[str]]:
    """Resolve primary .lyrdb path and SHA-256 if non-empty."""
    if not raw_p:
        return None, None
    p = Path(raw_p)
    return p, sha256_path(p)


def parse_klayout_drc_report(gds_path: Path, drc_json: Path) -> Dict[str, object]:
    """Verify official KLayout Macro DRC summary & underlying .lyrdb SHA-256."""
    data = _read_json_safe(drc_json)
    gds_sha = sha256_path(gds_path)
    if any([data is None, gds_sha is None]):
        return {
            "passed": False,
            "reason": "missing_klayout_drc_report",
            "provenance": make_provenance(drc_json, "MISSING_REPORT"),
        }
    assert data is not None
    lyrdb_p, lyrdb_sha = _resolve_lyrdb_sha(str(data.get("primary_lyrdb_path", "")))
    sha_ok = all([
        data.get("gds_sha256") == gds_sha,
        bool(lyrdb_sha),
        lyrdb_sha == data.get("primary_lyrdb_sha256"),
    ])
    viols = data.get("feol_beol_antenna_violations")
    passed = all([sha_ok, data.get("returncode") == 0, viols == 0])
    ev = {
        "gds_and_lyrdb_sha256_verified": sha_ok,
        "feol_beol_antenna_violations": viols,
        "violations_by_rule": data.get("violations_by_rule", {}),
    }
    prov_target = lyrdb_p if (lyrdb_p is not None) else drc_json
    return {**ev, "passed": passed, "provenance": make_provenance(prov_target, ev)}


def _extract_lvs_tail(comp_txt: str) -> List[str]:
    """Extract match/result summary lines from Netgen comp.out."""
    lines: List[str] = []
    for ln in comp_txt.splitlines():
        if any(["Final result:" in ln, "match" in ln.lower()]):
            lines.append(ln.strip())
    return lines[-4:]


def _verify_netgen_comp_content(
    comp_p: Path,
    data: Dict[str, object],
    gds_sha: str,
    pwr_sha: str,
) -> Dict[str, object]:
    """Verify Netgen comp.out SHA-256 bindings and unique circuit match."""
    comp_txt = comp_p.read_text(encoding="utf-8", errors="ignore")
    sha_ok = all([
        data.get("gds_sha256") == gds_sha,
        data.get("pwr_v_sha256") == pwr_sha,
        data.get("comp_report_sha256") == sha256_path(comp_p),
    ])
    unique_match = all([
        "Final result: Circuits match uniquely." in comp_txt,
        "Netlists do not match" not in comp_txt,
        "Property errors were found" not in comp_txt,
    ])
    ev = {
        "sha256_bindings_verified": sha_ok,
        "circuits_match_uniquely": unique_match,
        "lvs_mismatches": int(not unique_match),
        "comp_tail": _extract_lvs_tail(comp_txt),
    }
    return {**ev, "passed": all([sha_ok, unique_match]), "provenance": make_provenance(comp_p, ev)}


def parse_netgen_lvs_report(gds_path: Path, pwr_v_path: Path, lvs_json: Path) -> Dict[str, object]:
    """Directly parse Netgen 1.5.272 comp.out and verify SHA-256 bindings to .gds and _pwr.v."""
    data = _read_json_safe(lvs_json)
    gds_sha = sha256_path(gds_path)
    pwr_sha = sha256_path(pwr_v_path)
    if any([data is None, gds_sha is None, pwr_sha is None]):
        return {
            "passed": False,
            "reason": "missing_netgen_lvs_report",
            "provenance": make_provenance(lvs_json, "MISSING_REPORT"),
        }
    assert data is not None and gds_sha is not None and pwr_sha is not None
    raw_cp = str(data.get("comp_report_path", ""))
    comp_p = Path(raw_cp) if raw_cp else (lvs_json.parent / "_missing_comp.out")
    if not comp_p.is_file():
        return {
            "passed": False,
            "reason": "missing_raw_netgen_comp_out",
            "provenance": make_provenance(comp_p, "MISSING_COMP_OUT"),
        }
    return _verify_netgen_comp_content(comp_p, data, gds_sha, pwr_sha)


def _extract_path_endpoints(txt: str) -> List[Dict[str, object]]:
    """Extract Startpoint, Endpoint, group, type, launch_clk_delay, arrival_ns, and slack_ns."""
    paths: List[Dict[str, object]] = []
    for m in PATH_BLOCK_RE.finditer(txt):
        arr = float(m.group(6))
        clk_dly = _first_float_zero(CLK_NET_DLY_RE, m.group(5))
        paths.append({
            "startpoint": m.group(1).strip(),
            "endpoint": m.group(2).strip(),
            "path_group": m.group(3).strip(),
            "path_type": m.group(4).strip(),
            "launch_clk_delay_ns": round(clk_dly, 4),
            "data_delay_ns": round(arr - clk_dly, 4),
            "arrival_ns": arr,
            "slack_ns": float(m.group(7)),
        })
    return paths


def _select_worst_sync_max_path(paths: List[Dict[str, object]]) -> Optional[Dict[str, object]]:
    """Return the minimum-slack synchronous Path Type == max block (excluding async recovery)."""
    cands = [
        p for p in paths
        if all([p.get("path_type") == "max", p.get("path_group") != "asynchronous"])
    ]
    if not cands:
        return paths[0] if paths else None
    return min(cands, key=lambda item: float(str(item["slack_ns"])))


def _check_gear2_extras(txt: str, enabled: bool) -> Tuple[bool, Dict[str, object]]:
    """Verify Gear-/4 (-edges {1 2 9}) slacks and 0 10ns leaks between clk_dma_100 and clk_core_g2."""
    if not enabled:
        return True, {}
    g4_s = _last_float(GEAR4_WNS_RE, txt)
    g4_h = _last_float(GEAR4_HOLD_RE, txt)
    leaks = _last_int(LEAK_CNT_RE, txt)
    ok = all([_is_nonneg_float(g4_s), _is_nonneg_float(g4_h), leaks == 0])
    return ok, {"gear4_setup_wns_ns": g4_s, "gear4_hold_wns_ns": g4_h, "dma_core_10ns_leaks": leaks}


def _nth_or_none(items: List[Dict[str, object]], idx: int) -> Optional[Dict[str, object]]:
    """Return items[idx] if within bounds, else None."""
    if idx < len(items):
        return items[idx]
    return None


def _nth_float_or_none(items: List[float], idx: int) -> Optional[float]:
    """Return items[idx] if within bounds, else None."""
    if idx < len(items):
        return items[idx]
    return None


def parse_opensta_corner_log(sta_log: Path, require_gear2_checks: bool = False) -> Dict[str, object]:
    """Parse raw standalone OpenSTA corner log for 0 unmapped SPEF nets, slacks, and endpoints."""
    if not sta_log.is_file():
        return {
            "passed": False,
            "reason": "missing_opensta_log",
            "provenance": make_provenance(sta_log, "MISSING_REPORT"),
        }
    full_txt = sta_log.read_text(encoding="utf-8", errors="ignore")
    main_txt = CANARY_SECTION_RE.sub("", full_txt)
    unmapped = len(SPEF_UNMAPPED_RE.findall(full_txt))
    sdc_errs = len(SDC_ERR_RE.findall(full_txt))
    wns = _last_float(WNS_RE, main_txt)
    tns = _last_float(TNS_RE, main_txt)
    ws_hits = [float(x) for x in WS_RE.findall(main_txt)]
    setup_s = _nth_float_or_none(ws_hits, 0)
    hold_s = _nth_float_or_none(ws_hits, 1)
    paths = _extract_path_endpoints(main_txt)
    crit_setup = _select_worst_sync_max_path(paths)
    min_paths = [p for p in paths if p.get("path_type") == "min"]
    crit_hold = min_paths[0] if min_paths else _nth_or_none(paths, 1)
    slacks_ok = all([
        _is_nonneg_float(wns),
        _is_nonneg_float(tns),
        _is_nonneg_float(setup_s),
        _is_nonneg_float(hold_s),
        len(paths) >= 2,
    ])
    g2_ok, g2_ev = _check_gear2_extras(full_txt, require_gear2_checks)
    ev: Dict[str, object] = {
        "unmapped_spef_nets": unmapped,
        "sdc_errors": sdc_errs,
        "wns_ns": wns,
        "tns_ns": tns,
        "setup_slack_ns": setup_s,
        "hold_slack_ns": hold_s,
        "critical_setup_path": crit_setup,
        "critical_hold_path": crit_hold,
        **g2_ev,
    }
    passed = all([unmapped == 0, sdc_errs == 0, slacks_ok, g2_ok])
    return {**ev, "passed": passed, "provenance": make_provenance(sta_log, ev)}


def _extract_canary_section_paths(spine_full: str) -> List[Dict[str, object]]:
    """Extract path endpoints inside the explicit V6_CANARY_PATH section."""
    can_m = CANARY_SECTION_RE.search(spine_full)
    if not can_m:
        return []
    return _extract_path_endpoints(can_m.group(1))


def _evaluate_canary_pair(
    tile_p: Dict[str, object],
    can_p: Dict[str, object],
    tile_typ_log: Path,
    spine_typ_log: Path,
) -> Dict[str, object]:
    """Compute real canary guardband ratio, lead, and margin from launch-normalized delays."""
    t_tile = round(float(str(tile_p["data_delay_ns"])), 4)
    t_can = round(float(str(can_p["data_delay_ns"])), 4)
    ratio = round(t_can / t_tile, 4) if t_tile > 0.0 else 0.0
    lead_ns = round(t_can - t_tile, 4)
    margin_ns = round(10.0 - t_can, 4)
    passed = all([t_tile > 0.0, 1.03 <= ratio <= 1.09, t_can < 9.90, lead_ns >= 0.25])
    return {
        "t_tile_crit_typ_ns": t_tile,
        "t_canary_typ_ns": t_can,
        "ratio": ratio,
        "lead_over_data_ns": lead_ns,
        "margin_below_10ns": margin_ns,
        "passed": passed,
        "tile_provenance": make_provenance(tile_typ_log, tile_p),
        "spine_provenance": make_provenance(spine_typ_log, can_p),
    }


def parse_canary_from_raw_sta(tile_typ_log: Path, spine_typ_log: Path) -> Dict[str, object]:
    """Extract real t_tile_crit_typ_ns and t_canary_typ_ns directly from raw typ OpenSTA reports."""
    if not all([tile_typ_log.is_file(), spine_typ_log.is_file()]):
        return {
            "passed": False,
            "reason": "missing_typ_sta_logs_for_canary",
            "tile_provenance": make_provenance(tile_typ_log, "MISSING_REPORT"),
            "spine_provenance": make_provenance(spine_typ_log, "MISSING_REPORT"),
        }
    tile_txt = CANARY_SECTION_RE.sub("", tile_typ_log.read_text(encoding="utf-8", errors="ignore"))
    tile_best = _select_worst_sync_max_path(_extract_path_endpoints(tile_txt))
    can_paths = _extract_canary_section_paths(spine_typ_log.read_text(encoding="utf-8", errors="ignore"))
    if any([tile_best is None, not can_paths]):
        return {
            "passed": False,
            "reason": "missing_raw_crit_or_canary_path_block",
            "tile_provenance": make_provenance(tile_typ_log, tile_best),
            "spine_provenance": make_provenance(spine_typ_log, can_paths[:1]),
        }
    assert tile_best is not None
    return _evaluate_canary_pair(tile_best, can_paths[0], tile_typ_log, spine_typ_log)
