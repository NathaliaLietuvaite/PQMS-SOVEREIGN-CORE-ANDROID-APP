#!/usr/bin/env python3
"""
vmax_alpha/tests/test_telemetry_sentinel.py

PQMS / V-MAX-12 (FALCON V7.0.1 / WO_TELEMETRY_SENTINEL_V1):
Unit & integration test suite verifying:
- Dry-Run Test A (DRT plateau -> SIGSTOP Freeze-First + <=4KB atomic event JSON)
- Dry-Run Test B (exclusive write.lock respected -> 0 data corruption before freeze)
- Dry-Run Test C (MODE_VIOLATION -> immediate stop BEFORE write_db, gold ODB untouched)
- Exclusive O_CREAT|O_EXCL write.lock mutual exclusion & dead-PID stale crash recovery (Python + Tcl)
- Strict AST McCabe cyclomatic complexity <= 5 across all functions in telemetry_sentinel.py
- B.4 WSL2 CPU thermal graceful N/A fallback + host thermal JSON >88C trigger
- B.2 NEVER-/tmp-ONLY persistent Gold-Archive sealer with provenance_raw_reports/ + chmod -R a-w
- B.3 Tcl helper v6_with_write_lock ({WRONLY CREAT EXCL} + try/finally) & stdbuf -oL -eL wiring
- ChipFabController wait-event CLI (./chip_v6.sh wait-event) & zero torch import.

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (every function McCabe CC <= 5).
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path


def _repo_root() -> Path:
    """Return repository root directory."""
    return Path(__file__).resolve().parents[2]


def _cleanup_chmod_tree(target: Path) -> None:
    """Restore write bits and remove temporary read-only test directory if present."""
    if target.exists():
        subprocess.run(["chmod", "-R", "u+w", str(target)], check=True)
        shutil.rmtree(target)


def _compute_function_cc(fn_node: ast.AST) -> int:
    """Compute McCabe cyclomatic complexity of one AST FunctionDef node."""
    cc = 1
    for sub in ast.walk(fn_node):
        if isinstance(sub, (ast.If, ast.For, ast.While, ast.ExceptHandler, ast.With, ast.IfExp)):
            cc += 1
        elif isinstance(sub, ast.BoolOp):
            cc += len(sub.values) - 1
    return cc


def _extract_tcl_lock_header(tcl_path: Path) -> str:
    """Extract the leading v6_reclaim_stale_write_lock and v6_with_write_lock Tcl procs."""
    txt = tcl_path.read_text(encoding="utf-8")
    marker = "proc v6_set_antenna_car"
    idx = txt.index(marker)
    return txt[:idx]


class TestTelemetrySentinelV1(unittest.TestCase):
    """Verify WO_TELEMETRY_SENTINEL_V1 0-token watcher, guards, and ChipFabController hooks."""

    def test_01_zero_torch_import(self) -> None:
        code = "import sys\nimport vmax_alpha.telemetry_sentinel\nassert 'torch' not in sys.modules\n"
        proc = subprocess.run([sys.executable, "-c", code], cwd=str(_repo_root()), capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)

    def test_02_profiles_eco_full_pnr_signoff(self) -> None:
        from vmax_alpha.telemetry_sentinel import load_sentinel_profile

        eco = load_sentinel_profile("ECO")
        full = load_sentinel_profile("FULL_PNR")
        sign = load_sentinel_profile("SIGNOFF")
        self.assertEqual(int(eco["max_dirty_nets"]), 100)
        self.assertTrue(bool(eco["forbid_full_global_route"]))
        self.assertFalse(bool(full["forbid_full_global_route"]))
        self.assertEqual(int(sign["max_dirty_nets"]), 0)

    def test_03_dry_run_abc_selftests_all_pass(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "vmax_alpha.telemetry_sentinel", "--self-test"],
            cwd=str(_repo_root()),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        rep = json.loads(proc.stdout)
        self.assertTrue(bool(rep["all_passed"]), msg=json.dumps(rep, indent=2))
        self.assertFalse(bool(rep["torch_imported"]))
        self.assertEqual(rep["test_a_plateau_sigstop"]["proc_state"], "T")
        self.assertTrue(bool(rep["test_b_write_lock_respect"]["odb_sha256_intact"]))
        self.assertTrue(bool(rep["test_c_mode_violation_hard_stop"]["gold_odb_untouched"]))

    def test_04_wsl2_thermal_graceful_na_and_host_json_override(self) -> None:
        from vmax_alpha.telemetry_sentinel import SentinelWatchState, _is_sustained_overtemp, read_cpu_temp_optional

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            temp_na, src_na = read_cpu_temp_optional(None, sys_thermal_root=base / "no_sysfs")
            self.assertIsNone(temp_na)
            self.assertEqual(src_na, "N/A")

            hot_json = base / "host_thermal.json"
            hot_json.write_text(json.dumps({"cpu_temp_c": 91.4}), encoding="utf-8")
            temp_hot, src_hot = read_cpu_temp_optional(hot_json, sys_thermal_root=base / "no_sysfs")
            self.assertEqual(temp_hot, 91.4)
            self.assertEqual(src_hot, "HOST_THERMAL_JSON")

            st = SentinelWatchState()
            prof = {"max_cpu_temp_c": 88.0, "temp_sustain_s": 1.0}
            self.assertFalse(_is_sustained_overtemp(temp_na, st, prof, 10.0))
            self.assertFalse(_is_sustained_overtemp(91.4, st, prof, 10.0))
            self.assertTrue(_is_sustained_overtemp(91.4, st, prof, 11.2))

    def test_05_never_tmp_only_gold_sealer_and_provenance(self) -> None:
        from vmax_alpha.telemetry_sentinel import seal_persistent_gold_archive, verify_gold_archive_readonly

        with tempfile.TemporaryDirectory() as tmp_src_str:
            src_dir = Path(tmp_src_str) / "src"
            src_dir.mkdir()
            (src_dir / "demo.gds").write_bytes(b"DEMO_GDS_BYTES")
            art_sha = hashlib.sha256(b"DEMO_GDS_BYTES").hexdigest()
            (src_dir / "SHA256_MANIFEST.json").write_text(
                json.dumps({"artifacts_sha256": {"demo.gds": art_sha}}), encoding="utf-8"
            )
            raw_log = Path(tmp_src_str) / "raw_sta.log"
            raw_log.write_text("wns 0.0000\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                seal_persistent_gold_archive(src_dir, [raw_log], Path(tmp_src_str) / "illegal_in_tmp")
            self._verify_safe_gold_seal(src_dir, raw_log, verify_gold_archive_readonly, seal_persistent_gold_archive)

    def _verify_safe_gold_seal(self, src_dir: Path, raw_log: Path, verify_fn: object, seal_fn: object) -> None:
        safe_parent = Path.home() / "vmax_workspace" / "synth_state" / "_test_gold_seal_tmp"
        _cleanup_chmod_tree(safe_parent)
        dst_gold = safe_parent / "sealed_v1"
        try:
            res = seal_fn(src_dir, [raw_log], dst_gold)  # type: ignore[operator]
            self.assertTrue(bool(res["readonly_locked"]))
            self.assertEqual(int(res["verified_files"]), 3)
            self.assertTrue((dst_gold / "provenance_raw_reports" / "raw_sta.log").is_file())
            chk = verify_fn(dst_gold)  # type: ignore[operator]
            self.assertTrue(bool(chk["intact"]))
            self.assertFalse(bool((dst_gold / "demo.gds").stat().st_mode & 0o222))
        finally:
            _cleanup_chmod_tree(safe_parent)

    def test_06_chip_fab_controller_wait_event_cli(self) -> None:
        from vmax_alpha.telemetry_sentinel import atomic_write_event_json

        with tempfile.TemporaryDirectory() as td:
            ev_p = Path(td) / "ev.json"
            atomic_write_event_json(ev_p, {"reason": "OLD", "action": "NONE", "log_tail": []})

            def _delayed_emit() -> None:
                for step in (1, 2, 3):
                    time.sleep(0.35)
                    atomic_write_event_json(
                        ev_p,
                        {"reason": "DRT_PLATEAU", "action": "SIGSTOP_FROZEN", "pid": 42, "log_tail": [f"iter4=415_{step}"]},
                    )

            writer = threading.Thread(target=_delayed_emit, daemon=True)
            writer.start()
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "vmax_alpha.chip_fab_controller",
                    "wait-event",
                    "--event-path",
                    str(ev_p),
                    "--timeout-s",
                    "5.0",
                ],
                cwd=str(_repo_root()),
                capture_output=True,
                text=True,
            )
            writer.join(timeout=2.0)
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["reason"], "DRT_PLATEAU")
            self.assertLessEqual(ev_p.stat().st_size, 4096)

    def test_07_stdbuf_and_tcl_exclusive_write_lock_invariants(self) -> None:
        root = _repo_root()
        helpers_txt = (root / "rtl_v6" / "scripts" / "v6_macro_signoff_helpers.py").read_text(encoding="utf-8")
        tcl_path = root / "rtl_v6" / "scripts" / "openroad_v6_inc_finalizer.tcl"
        tcl_txt = tcl_path.read_text(encoding="utf-8")
        self.assertIn("stdbuf", helpers_txt)
        self.assertIn("-oL", helpers_txt)
        self.assertIn("proc v6_reclaim_stale_write_lock", tcl_txt)
        self.assertIn("proc v6_with_write_lock", tcl_txt)
        self.assertIn("{WRONLY CREAT EXCL}", tcl_txt)
        self.assertIn("finally", tcl_txt)
        self._verify_tcl_runtime_exclusivity(tcl_path)

    def _verify_tcl_runtime_exclusivity(self, tcl_path: Path) -> None:
        tclsh = shutil.which("tclsh")
        if not tclsh:
            return
        with tempfile.TemporaryDirectory() as td:
            hdr = _extract_tcl_lock_header(tcl_path)
            lock_f = (Path(td) / "tcl_write.lock").as_posix()
            probe = (
                hdr
                + f'\nset lp "{lock_f}"\n'
                + 'set f [open $lp w]; puts $f "{\\"pid\\": 99999999, \\"ts_epoch\\": 100}"; close $f\n'
                + 'v6_with_write_lock $lp {\n'
                + '  if {![catch {v6_with_write_lock $lp {set x 1}}]} { error "NESTED_EXCL_FAILED" }\n'
                + '}\n'
                + 'if {[file exists $lp]} { error "CLEANUP_FAILED" }\n'
                + 'catch {v6_with_write_lock $lp { error "BOOM" }}\n'
                + 'if {[file exists $lp]} { error "FINALLY_CLEANUP_FAILED" }\n'
                + 'puts "TCL_EXCL_LOCK_OK"\n'
            )
            script_p = Path(td) / "probe.tcl"
            script_p.write_text(probe, encoding="utf-8")
            proc = subprocess.run([tclsh, str(script_p)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("TCL_EXCL_LOCK_OK", proc.stdout)

    def test_08_exclusive_write_lock_and_stale_crash_recovery(self) -> None:
        from vmax_alpha.telemetry_sentinel import exclusive_write_lock, wait_for_write_lock_clear

        with tempfile.TemporaryDirectory() as td:
            lock_p = Path(td) / "write.lock"
            with exclusive_write_lock(lock_p):
                self.assertTrue(lock_p.is_file())
                with self.assertRaises(FileExistsError):
                    with exclusive_write_lock(lock_p):
                        pass
            self.assertFalse(lock_p.exists())

            # Simulate crashed dead PID 99999999 leaving stale write.lock behind
            lock_p.write_text(json.dumps({"pid": 99999999, "ts_epoch": time.time()}) + "\n", encoding="utf-8")
            waited, waited_s, stale_rec = wait_for_write_lock_clear(lock_p, max_wait_s=5.0)
            self.assertFalse(waited)
            self.assertEqual(waited_s, 0.0)
            self.assertTrue(stale_rec)
            self.assertFalse(lock_p.exists())

    def test_09_sentinel_mccabe_cc_le_5_matches_docstring(self) -> None:
        root = _repo_root()
        for rel in ("vmax_alpha/telemetry_sentinel.py", "vmax_alpha/tests/test_telemetry_sentinel.py"):
            tree = ast.parse((root / rel).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    cc = _compute_function_cc(node)
                    self.assertLessEqual(cc, 5, msg=f"{rel}:{node.name} has CC={cc} > 5")


    def test_10_gate_b_and_gate_c_openroad_2024_drt_early_abort(self) -> None:
        from vmax_alpha.telemetry_sentinel import SentinelWatchState, _check_drt_progress_line, load_sentinel_profile

        prof = load_sentinel_profile("FULL_PNR")
        st_b = SentinelWatchState()
        self.assertIsNone(_check_drt_progress_line("V7_GATE_A: raw_util=47.20% max_100um_bin=78.4% at_bin=10_2 bins_over_85=0", st_b, prof))
        self.assertIn("max_100um_bin=78.4%", st_b.gate_a_summary)
        self.assertIsNone(_check_drt_progress_line("[INFO DRT-0195] Start 0th optimization iteration.", st_b, prof))
        hit_b = _check_drt_progress_line("[INFO DRT-0199]   Number of violations = 64500.", st_b, prof)
        self.assertEqual(hit_b[0], "GATE_B_ABORT")

        st_c = SentinelWatchState()
        for it, v in ((0, 22000), (1, 15000), (2, 12000)):
            _check_drt_progress_line(f"[INFO DRT-0195] Start {it}th optimization iteration.", st_c, prof)
            self.assertIsNone(_check_drt_progress_line(f"[INFO DRT-0199]   Number of violations = {v}.", st_c, prof))
        _check_drt_progress_line("[INFO DRT-0195] Start 3rd optimization iteration.", st_c, prof)
        hit_c1 = _check_drt_progress_line("[INFO DRT-0199]   Number of violations = 11200.", st_c, prof)
        self.assertEqual(hit_c1[0], "GATE_C_ABORT")

        st_t = SentinelWatchState()
        for it, v in ((0, 24000), (1, 16000), (2, 10000), (3, 7000)):
            _check_drt_progress_line(f"[INFO DRT-0195] Start {it}th optimization iteration.", st_t, prof)
            self.assertIsNone(_check_drt_progress_line(f"[INFO DRT-0199]   Number of violations = {v}.", st_t, prof))
        hit_c2 = _check_drt_progress_line("[INFO DRT-0267] cpu time = 02:10:00, elapsed time = 00:11:05, memory = 4500.0 (MB)", st_t, prof)
        self.assertEqual(hit_c2[0], "GATE_C_ABORT")


if __name__ == "__main__":
    unittest.main()
