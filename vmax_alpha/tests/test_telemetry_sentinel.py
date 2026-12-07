#!/usr/bin/env python3
"""
vmax_alpha/tests/test_telemetry_sentinel.py

PQMS / V-MAX-12 (FALCON V7.0 / WO_TELEMETRY_SENTINEL_V1):
Unit & integration test suite verifying:
- Dry-Run Test A (DRT plateau -> SIGSTOP Freeze-First + <=4KB atomic event JSON)
- Dry-Run Test B (write.lock respected -> 0 data corruption before freeze)
- Dry-Run Test C (MODE_VIOLATION -> immediate stop BEFORE write_db, gold ODB untouched)
- B.4 WSL2 CPU thermal graceful N/A fallback + host thermal JSON >88C trigger
- B.2 NEVER-/tmp-ONLY persistent Gold-Archive sealer with provenance_raw_reports/ + chmod -R a-w
- B.3 Tcl helper v6_with_write_lock & run_v6_cmd stdbuf -oL -eL wiring
- ChipFabController wait-event CLI (./chip_v6.sh wait-event) & zero torch import.

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (max McCabe CC <= 5).
"""

from __future__ import annotations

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
            art = src_dir / "demo.gds"
            art.write_bytes(b"DEMO_GDS_BYTES")
            import hashlib

            art_sha = hashlib.sha256(b"DEMO_GDS_BYTES").hexdigest()
            (src_dir / "SHA256_MANIFEST.json").write_text(
                json.dumps({"artifacts_sha256": {"demo.gds": art_sha}}), encoding="utf-8"
            )
            raw_log = Path(tmp_src_str) / "raw_sta.log"
            raw_log.write_text("wns 0.0000\n", encoding="utf-8")

            with self.assertRaises(ValueError):
                seal_persistent_gold_archive(src_dir, [raw_log], Path(tmp_src_str) / "illegal_in_tmp")

            safe_parent = Path.home() / "vmax_workspace" / "synth_state" / "_test_gold_seal_tmp"
            if safe_parent.exists():
                subprocess.run(["chmod", "-R", "u+w", str(safe_parent)], check=True)
                shutil.rmtree(safe_parent)
            dst_gold = safe_parent / "sealed_v1"
            try:
                res = seal_persistent_gold_archive(src_dir, [raw_log], dst_gold)
                self.assertTrue(bool(res["readonly_locked"]))
                self.assertEqual(int(res["verified_files"]), 3)
                self.assertTrue((dst_gold / "provenance_raw_reports" / "raw_sta.log").is_file())
                chk = verify_gold_archive_readonly(dst_gold)
                self.assertTrue(bool(chk["intact"]))
                if os.geteuid() != 0:
                    self.assertFalse(os.access(dst_gold / "demo.gds", os.W_OK))
            finally:
                if safe_parent.exists():
                    subprocess.run(["chmod", "-R", "u+w", str(safe_parent)], check=True)
                    shutil.rmtree(safe_parent)

    def test_06_chip_fab_controller_wait_event_cli(self) -> None:
        from vmax_alpha.telemetry_sentinel import atomic_write_event_json

        with tempfile.TemporaryDirectory() as td:
            ev_p = Path(td) / "ev.json"
            atomic_write_event_json(ev_p, {"reason": "OLD", "action": "NONE", "log_tail": []})

            def _delayed_emit() -> None:
                time.sleep(0.25)
                atomic_write_event_json(
                    ev_p,
                    {"reason": "DRT_PLATEAU", "action": "SIGSTOP_FROZEN", "pid": 42, "log_tail": ["iter4=415"]},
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

    def test_07_stdbuf_and_tcl_write_lock_invariants(self) -> None:
        root = _repo_root()
        helpers_txt = (root / "rtl_v6" / "scripts" / "v6_macro_signoff_helpers.py").read_text(encoding="utf-8")
        tcl_txt = (root / "rtl_v6" / "scripts" / "openroad_v6_inc_finalizer.tcl").read_text(encoding="utf-8")
        self.assertIn("stdbuf", helpers_txt)
        self.assertIn("-oL", helpers_txt)
        self.assertIn("proc v6_with_write_lock", tcl_txt)
        self.assertIn("write.lock", tcl_txt)


if __name__ == "__main__":
    unittest.main()
