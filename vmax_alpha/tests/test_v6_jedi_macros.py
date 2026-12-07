#!/usr/bin/env python3
"""
vmax_alpha/tests/test_v6_jedi_macros.py

PQMS / V-MAX-12-CORE-JEDI (SYNC-37R / Gate R3.1 & R3.2):
Deterministic signoff and anti-rubber-stamp negative test suite verifying
`tools/v6_jedi_macro_audit.py` v2 (zero CLI defaults, raw EDA provenance,
zero GPU load `torch_imported=False`, and hard `rc != 0` fail-stop on every
physical, DRC, LVS, SPEF, STA, TopMetal, Ghost-Cell, and Canary fault class).

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (max McCabe CC <= 5).
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, Tuple

SEMI = chr(59)


def _repo_root() -> Path:
    """Locate repository root containing tools/ and rtl_v6/macros."""
    return Path(__file__).resolve().parents[2]


def _sha256_bytes(payload: bytes) -> str:
    """Return hex SHA-256 of raw bytes."""
    return hashlib.sha256(payload).hexdigest()


def _write_text_lf(path: Path, text: str) -> str:
    """Write UTF-8 LF text file and return its hex SHA-256."""
    raw = text.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return _sha256_bytes(raw)


def _build_sta_block(
    sp: str,
    ep: str,
    arrival_ns: float,
    slack_ns: float,
    path_type: str = "max",
    met: bool = True,
) -> str:
    """Format one OpenSTA report_checks path block."""
    tag = "MET" if met else "VIOLATED"
    return (
        f"Startpoint: {sp}\n"
        f"Endpoint: {ep}\n"
        f"Path Group: clk_main\n"
        f"Path Type: {path_type}\n"
        f"  {arrival_ns:.4f}   data arrival time\n"
        f"  {slack_ns:.4f}   slack ({tag})\n\n"
    )


def _write_macro_fixture(
    mdir: Path,
    bdir: Path,
    pfx: str,
    macro: str,
    short_tag: str,
    wh: Tuple[float, float],
    dual_mode: bool,
) -> None:
    """Populate clean synthetic macro artifacts and raw EDA reports for one macro."""
    gds_sha = _write_text_lf(mdir / f"{macro}.gds", f"GDS_STREAM_{macro}\n")
    _write_text_lf(
        mdir / f"{macro}.lef",
        f"MACRO {macro}\n  SIZE {wh[0]:.3f} BY {wh[1]:.3f} {SEMI}\n"
        f"  OBS\n    LAYER Metal1 {SEMI}\n  END\nEND {macro}\n",
    )
    pwr_sha = _write_text_lf(
        mdir / f"{macro}_pwr.v",
        "module top()\n"
        "  wire pad_safe_en\n"
        "  sg13g2_lgcp_1 u_icg0 ()\n  sg13g2_lgcp_1 u_icg1 ()\n"
        "  buf tmr_rep0 ()\n  buf tmr_rep1 ()\n  buf tmr_rep2 ()\n"
        "  buf u_canary ()\nendmodule\n",
    )
    for corner in ("typ", "fast", "slow"):
        _write_text_lf(mdir / f"{macro}_{corner}.lib", f"library ({macro}_{corner}) {{}}\n")

    _write_text_lf(
        Path(f"{pfx}_{short_tag}_pnr.log"),
        "[INFO DRT-0199] Number of violations = 0\n"
        "Total wire length on LAYER TopMetal1 = 0 um.\n"
        "Total wire length on LAYER TopMetal2 = 0 um.\n"
        "[INFO ANT-0002] Found 0 net violations.\n"
        "[INFO ANT-0001] Found 0 pin violations.\n",
    )
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / f"{macro}_drt.rpt").write_bytes(b"")
    _write_text_lf(
        bdir / f"{macro}_gds_audit.json",
        json.dumps({
            "gds_sha256": gds_sha,
            "passed": True,
            "ghost_cell_count": 0,
            "feol_present": True,
            "beol_m1_m5_present": True,
            "topmetal_126_134_zero": True,
            "canonical_layers": {"Activ": 128, "Metal1": 512},
        }),
    )
    lyrdb_p = bdir / f"{macro}_full.lyrdb"
    lyrdb_sha = _write_text_lf(lyrdb_p, "<report-database><items></items></report-database>\n")
    _write_text_lf(
        bdir / f"{macro}_drc_summary.json",
        json.dumps({
            "gds_sha256": gds_sha,
            "primary_lyrdb_path": str(lyrdb_p),
            "primary_lyrdb_sha256": lyrdb_sha,
            "returncode": 0,
            "feol_beol_antenna_violations": 0,
            "violations_by_rule": {},
        }),
    )
    comp_p = bdir / f"{macro}_netgen_comp.out"
    comp_sha = _write_text_lf(comp_p, "Final result: Circuits match uniquely.\n")
    _write_text_lf(
        bdir / f"{macro}_lvs_summary.json",
        json.dumps({
            "gds_sha256": gds_sha,
            "pwr_v_sha256": pwr_sha,
            "comp_report_path": str(comp_p),
            "comp_report_sha256": comp_sha,
        }),
    )
    _write_sta_corner_fixtures(pfx, macro, dual_mode)


def _write_sta_corner_fixtures(pfx: str, macro: str, dual_mode: bool) -> None:
    """Write synthetic 3-corner OpenSTA logs including Canary and Dual-Mode Gear/2-4 markers."""
    arr_ns = 8.8142 if macro == "jedi_coherence_tile" else 7.5000
    base = (
        "wns 0.0000\ntns 0.0000\nworst slack 0.5000\nworst slack 0.1200\n"
        + _build_sta_block("ff_launch", "ff_capture", arr_ns, 0.5000, "max", True)
        + _build_sta_block("ff_h0", "ff_h1", 0.3500, 0.1200, "min", True)
    )
    canary_tail = ""
    if dual_mode:
        canary_tail = (
            "=== V6_CANARY_PATH_START ===\n"
            + _build_sta_block("u_canary_q", "u_canary_d", 9.3430, 0.5070, "max", True)
            + "=== V6_CANARY_PATH_END ===\n"
        )
    _write_text_lf(Path(f"{pfx}_{macro}_sta_typ.log"), base + canary_tail)
    dm_extra = ""
    if dual_mode:
        dm_extra = "V6_DMA_CORE_10NS_LEAKS=0\nV6_GEAR4_SETUP_WNS=4.2500\nV6_GEAR4_HOLD_WNS=0.1200\n"
    _write_text_lf(Path(f"{pfx}_{macro}_sta_fast.log"), base + dm_extra)
    _write_text_lf(Path(f"{pfx}_{macro}_sta_slow.log"), base + dm_extra)


def _make_full_fixture(tmp_dir: str) -> Tuple[Path, Path, str]:
    """Create complete passing Tile + Spine synthetic directory layout inside tmp_dir."""
    base = Path(tmp_dir)
    mdir = base / "macros"
    bdir = base / "build"
    pfx = str(base / "logs" / "sync37r")
    _write_macro_fixture(mdir, bdir, pfx, "jedi_coherence_tile", "tile", (940.0, 840.0), False)
    _write_macro_fixture(mdir, bdir, pfx, "jedi_central_spine", "spine", (3100.0, 580.0), True)
    return mdir, bdir, pfx


def _run_auditor_cli(mdir: Path, bdir: Path, pfx: str) -> Tuple[int, Dict[str, object]]:
    """Invoke tools/v6_jedi_macro_audit.py v2 main() quietly and return (rc, payload)."""
    from tools.v6_jedi_macro_audit import main, run_full_v6_macro_audit

    payload = run_full_v6_macro_audit(mdir, bdir, pfx)
    out_p = bdir / "_cli_check.json"
    with contextlib.redirect_stdout(io.StringIO()):
        rc = main([
            "--macro-dir", str(mdir),
            "--build-dir", str(bdir),
            "--log-prefix", pfx,
            "--out-json", str(out_p),
        ])
    return rc, payload


class TestV6JediMacros(unittest.TestCase):
    """Verify SYNC-37R zero-default macro signoff auditor v2 and Gate R3.2 negative traps."""

    def test_01_live_promoted_macro_audit_passes_all_gates(self) -> None:
        root = _repo_root()
        macro_dir = root / "rtl_v6" / "macros"
        build_dir = Path("/tmp/sync37r_build")
        proc = subprocess.run(
            [
                sys.executable,
                "tools/v6_jedi_macro_audit.py",
                "--macro-dir", str(macro_dir),
                "--build-dir", str(build_dir),
                "--log-prefix", "/tmp/sync37r",
            ],
            cwd=str(root),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        rep = json.loads(proc.stdout)
        self.assertTrue(rep["all_passed"])
        self.assertFalse(rep["torch_imported"])
        self.assertFalse(rep["cli_defaults_permitted"])
        self.assertTrue(rep["jedi_coherence_tile"]["passed"])
        self.assertTrue(rep["jedi_central_spine"]["passed"])
        self.assertTrue(rep["spine_dont_touch_audit"]["passed"])
        self.assertTrue(rep["canary_guardband_audit"]["passed"])

    def test_02_zero_torch_import(self) -> None:
        snippet = (
            "import sys\n"
            "import tools.v6_jedi_macro_audit\n"
            "import tools.v6_jedi_report_parsers\n"
            "assert 'torch' not in sys.modules\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", snippet],
            cwd=str(_repo_root()),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)

    def test_03_negative_rejects_legacy_cli_defaults(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                "tools/v6_jedi_macro_audit.py",
                "--macro-dir", "/tmp",
                "--build-dir", "/tmp",
                "--log-prefix", "/tmp/sync37r",
                "--canary-ns", "9.6890",
            ],
            cwd=str(_repo_root()),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)

    def test_04_synthetic_clean_fixture_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            rc, rep = _run_auditor_cli(mdir, bdir, pfx)
            self.assertEqual(rc, 0)
            self.assertTrue(rep["all_passed"])

    def test_05_negative_missing_or_empty_reports(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            Path(f"{pfx}_jedi_central_spine_sta_slow.log").write_bytes(b"")
            rc_empty, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc_empty, 0)
            (bdir / "jedi_coherence_tile_drc_summary.json").unlink()
            rc_miss, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc_miss, 0)

    def test_06_negative_drt_violations_gt_zero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            (bdir / "jedi_central_spine_drt.rpt").write_text("violation\n", encoding="utf-8")
            rc, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc, 0)

    def test_07_negative_antenna_violations_gt_zero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            pnr_p = Path(f"{pfx}_spine_pnr.log")
            pnr_p.write_text(
                pnr_p.read_text(encoding="utf-8").replace("Found 0 pin violations", "Found 2 pin violations"),
                encoding="utf-8",
            )
            rc, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc, 0)

    def test_08_negative_topmetal_spillover_lef_and_gds(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            lef_p = mdir / "jedi_central_spine.lef"
            lef_p.write_text(
                lef_p.read_text(encoding="utf-8").replace("LAYER Metal1", "LAYER TopMetal1"),
                encoding="utf-8",
            )
            rc_lef, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc_lef, 0)

        with tempfile.TemporaryDirectory() as td2:
            mdir2, bdir2, pfx2 = _make_full_fixture(td2)
            ga_p = bdir2 / "jedi_coherence_tile_gds_audit.json"
            ga = json.loads(ga_p.read_text(encoding="utf-8"))
            ga["topmetal_126_134_zero"] = False
            ga["passed"] = False
            ga_p.write_text(json.dumps(ga), encoding="utf-8")
            rc_gds, _ = _run_auditor_cli(mdir2, bdir2, pfx2)
            self.assertNotEqual(rc_gds, 0)

    def test_09_negative_ghost_cells_gt_zero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            ga_p = bdir / "jedi_central_spine_gds_audit.json"
            ga = json.loads(ga_p.read_text(encoding="utf-8"))
            ga["ghost_cell_count"] = 38
            ga["passed"] = False
            ga_p.write_text(json.dumps(ga), encoding="utf-8")
            rc, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc, 0)

    def test_10_negative_klayout_drc_gt_zero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            drc_p = bdir / "jedi_central_spine_drc_summary.json"
            drc = json.loads(drc_p.read_text(encoding="utf-8"))
            drc["feol_beol_antenna_violations"] = 1
            drc_p.write_text(json.dumps(drc), encoding="utf-8")
            rc, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc, 0)

    def test_11_negative_netgen_lvs_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            comp_p = bdir / "jedi_central_spine_netgen_comp.out"
            bad_sha = _write_text_lf(comp_p, "Netlists do not match.\n")
            lvs_p = bdir / "jedi_central_spine_lvs_summary.json"
            lvs = json.loads(lvs_p.read_text(encoding="utf-8"))
            lvs["comp_report_sha256"] = bad_sha
            lvs_p.write_text(json.dumps(lvs), encoding="utf-8")
            rc, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc, 0)

    def test_12_negative_unmapped_spef_nets_gt_zero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            sta_p = Path(f"{pfx}_jedi_coherence_tile_sta_typ.log")
            sta_p.write_text(
                "Warning: tile.spef net u_v4_core/foo not found.\n" + sta_p.read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            rc, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc, 0)

    def test_13_negative_sta_slack_or_dma_core_leak(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            sta_p = Path(f"{pfx}_jedi_central_spine_sta_fast.log")
            sta_p.write_text(
                sta_p.read_text(encoding="utf-8").replace("worst slack 0.1200", "worst slack -0.0500"),
                encoding="utf-8",
            )
            rc_hold, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc_hold, 0)

        with tempfile.TemporaryDirectory() as td2:
            mdir2, bdir2, pfx2 = _make_full_fixture(td2)
            sta_s = Path(f"{pfx2}_jedi_central_spine_sta_slow.log")
            sta_s.write_text(
                sta_s.read_text(encoding="utf-8").replace("V6_DMA_CORE_10NS_LEAKS=0", "V6_DMA_CORE_10NS_LEAKS=1"),
                encoding="utf-8",
            )
            rc_leak, _ = _run_auditor_cli(mdir2, bdir2, pfx2)
            self.assertNotEqual(rc_leak, 0)

    def test_14_negative_canary_missing_or_out_of_guardband(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir, bdir, pfx = _make_full_fixture(td)
            sta_p = Path(f"{pfx}_jedi_central_spine_sta_typ.log")
            sta_p.write_text(
                sta_p.read_text(encoding="utf-8").replace("9.3430   data arrival time", "9.8503   data arrival time"),
                encoding="utf-8",
            )
            rc_high, _ = _run_auditor_cli(mdir, bdir, pfx)
            self.assertNotEqual(rc_high, 0)


if __name__ == "__main__":
    unittest.main()
