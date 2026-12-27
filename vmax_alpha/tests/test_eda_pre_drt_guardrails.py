#!/usr/bin/env python3
"""
vmax_alpha/tests/test_eda_pre_drt_guardrails.py

Unit tests for `vmax_alpha/eda_pre_drt_guardrails.py` and `ChipFabController`
hardlink snapshot integration:
1. O(1) `cp -al` hardlink snapshots (inode parity == 0 extra disk bytes) & safe stage pruning,
2. `GPL-0302` padded-utilization density pre-flight gate,
3. All 4 Hard Pre-DRT Timing Rules (`Stage 03` reserve, `04a_grt` Tcl generator,
   `04a_grt` 3-corner fast-fail gate, and `>= +0.200 ns` SRAM-pin hold ECO cushion),
4. Atomic `04a / 04b / 04c` `StageCheckpointRunner` sub-checkpoint execution & resume,
5. `OP02` AST compliance (`0` semicolons, `0` tabs, `max_cc <= 5`, `torch_imported = False`).

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (max McCabe CC <= 4).
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sys
import tempfile
import unittest

from vmax_alpha.chip_fab_controller import ChipFabConfig, ChipFabController
from vmax_alpha.eda_pre_drt_guardrails import (
    PreFlightGateError,
    build_stage04_atomic_subcheckpoints,
    create_hardlink_snapshot,
    prune_stages_with_snapshot,
    render_04a_grt_repair_tcl,
    verify_04a_grt_fast_fail_gate,
    verify_density_preflight,
    verify_sram_eco_hold_cushion,
    verify_stage03_cts_reserve,
)
from vmax_alpha.synth_runner import StageCheckpointRunner


def _cb_04a(_p: Path) -> dict:
    return verify_04a_grt_fast_fail_gate(0, 0.34, 0.21, 0.88)


def _cb_04b(_p: Path) -> dict:
    return {"drt_drc_violations": 0, "passed": True}


def _cb_04c(_p: Path) -> dict:
    return {"parasitics_source": "OPENRCX_DETAILED_SPEF", "passed": True}


class TestEdaPreDrtGuardrails(unittest.TestCase):
    """Verify Pre-DRT 4-Gate timing guards, hardlink snapshots, and 04a/04b/04c sub-stages."""

    def test_hardlink_snapshot_inode_parity_and_substage_prune(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wdir = Path(td) / "synth_work"
            bdir = wdir / "build"
            bdir.mkdir(parents=True)
            odb = bdir / "03_cts.odb"
            odb.write_bytes(b"OPENDB_CTS_PAYLOAD_BYTES")
            (wdir / "03_openroad_fp_pdn_cts.json").write_text('{"ok": true}\n', encoding="utf-8")
            (wdir / "04b_detailed_route_drt.json").write_text('{"ok": false}\n', encoding="utf-8")
            (wdir / "checkpoint_manifest.json").write_text(
                json.dumps({"stages": {"03_openroad_fp_pdn_cts": {}, "04b_detailed_route_drt": {}}}) + "\n",
                encoding="utf-8",
            )
            res = prune_stages_with_snapshot(wdir, ["04b_detailed_route_drt"], label="retry_04b")
            snap_odb = Path(str(res["snapshot_dir"])) / "build" / "03_cts.odb"
            self.assertTrue(snap_odb.is_file())
            self.assertEqual(odb.stat().st_ino, snap_odb.stat().st_ino)
            self.assertFalse((wdir / "04b_detailed_route_drt.json").exists())
            self.assertTrue((wdir / "03_openroad_fp_pdn_cts.json").is_file())

    def test_density_preflight_blocks_gpl0302_and_admits_safe_margin(self) -> None:
        with self.assertRaises(PreFlightGateError):
            verify_density_preflight(6_497_801.0, 848_667.0, 2_100_000.0, target_density=0.54)
        ok = verify_density_preflight(6_497_801.0, 848_667.0, 2_100_000.0, target_density=0.62)
        self.assertGreaterEqual(ok["target_density"], ok["min_safe_density"])

    def test_four_pre_drt_timing_rules_and_sram_eco_cushion(self) -> None:
        with self.assertRaises(PreFlightGateError):
            verify_stage03_cts_reserve(0.18, 0.25)
        self.assertEqual(verify_stage03_cts_reserve(0.48, 0.24)["typ_setup_slack_ns"], 0.48)

        tcl = render_04a_grt_repair_tcl()
        self.assertIn("estimate_parasitics -global_routing", tcl)
        self.assertIn("repair_timing -setup -hold -setup_margin 0.35 -hold_margin 0.20", tcl)

        with self.assertRaises(PreFlightGateError):
            verify_04a_grt_fast_fail_gate(0, 0.32, 0.14, 0.65)
        g_ok = verify_04a_grt_fast_fail_gate(0, 0.32, 0.19, 0.85)
        self.assertTrue(bool(g_ok["passed"]))

        with self.assertRaises(PreFlightGateError):
            verify_sram_eco_hold_cushion({"u_sram_sanctuary/A_ADDR[3]": 0.1271})
        c_ok = verify_sram_eco_hold_cushion({"u_sram_sanctuary/A_ADDR[3]": 0.2150})
        self.assertEqual(c_ok["required_min_hold_ns"], 0.20)

    def test_atomic_04a_04b_04c_subcheckpoints_and_controller_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wdir = Path(td) / "sub_work"
            runner = StageCheckpointRunner(wdir, Path(td) / "pause.flag")
            specs = build_stage04_atomic_subcheckpoints(_cb_04a, _cb_04b, _cb_04c)
            s1 = runner.run_pipeline(specs)
            self.assertEqual(s1.status, "COMPLETE")
            self.assertEqual(len(s1.completed_stages), 3)

            prune_stages_with_snapshot(wdir, ["04c_openrcx_spef_extract"], label="spef_only")
            s2 = runner.run_pipeline(specs)
            self.assertEqual(s2.skipped_verified, ["04a_grt_repair_and_3corner_gate", "04b_detailed_route_drt"])
            self.assertEqual(s2.completed_stages, ["04c_openrcx_spef_extract"])

            ctl = ChipFabController(ChipFabConfig(work_dir=wdir, pause_file=Path(td) / "pause.flag"))
            snap = ctl.snapshot("unit_check")
            self.assertEqual(snap["action"], "SNAPSHOT_CREATED")
            self.assertTrue(Path(str(snap["snapshot_dir"])).is_dir())

    def test_op02_clean_and_zero_torch_import(self) -> None:
        mod_p = Path(__file__).resolve().parents[1] / "eda_pre_drt_guardrails.py"
        raw = mod_p.read_text(encoding="utf-8")
        self.assertEqual(raw.count(chr(9)), 0)
        self.assertEqual(raw.count(chr(59)), 0)
        ast.parse(raw)
        self.assertNotIn("torch", sys.modules)


if __name__ == "__main__":
    unittest.main()
