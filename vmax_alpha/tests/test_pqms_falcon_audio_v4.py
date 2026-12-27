"""
vmax_alpha/tests/test_pqms_falcon_audio_v4.py

Complete 13-Gate Verification Suite (AUDIO4-GATE-01 .. AUDIO4-GATE-13) for
PQMS-ODOS-MTSC-AUDIO-V4.0 (`pqms_falcon_audio v4.0.0`).

Every test and helper strictly obeys OP02: McCabe CC <= 5, 0 semicolons, 0 tabs,
and 0 hardcoded host user paths.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

import numpy as np

from pqms_falcon_audio import __version__
from pqms_falcon_audio.falcon_v7_hal import FROZEN_FALCON_V702_PAPER_SHA256
from pqms_falcon_audio.v4_arranger import (
    GENRE_CARDS_V4,
    TRACK_NAMES_V4,
    build_acestep_conditioning,
    compile_lyrics_to_blueprint_v4,
)
from pqms_falcon_audio.v4_benchmark import resolve_gold_output_dir, run_full_audio_v4_production
from pqms_falcon_audio.v4_console_4chip import (
    FourChipFalconConsoleV4,
    SurgicalBarEcoV4,
    apply_aux_studio_room_reverb,
    apply_vl2_multistem_vocal_sanctuary,
    build_studio_room_ir,
)
from pqms_falcon_audio.v4_performer import (
    PhoneticLyricAuditor,
    VramStageLockRunner,
    synthesize_8track_band_stems,
    upmix_demucs_6s_to_8tracks,
)
from pqms_falcon_audio.v4_web_studio import StudioSessionV4
from vmax_alpha.tests.test_pqms_falcon_audio_v3 import _audit_py_file, _repo_root


def _check_zero_host_paths(py_path: Path) -> None:
    """Assert source file contains zero hardcoded host user paths or fixed /mnt/c archive roots."""
    txt = py_path.read_text(encoding="utf-8")
    forbidden = ("/mnt/c/" + "Users", "C:\\" + "Users", "/mnt/c/" + "vmax_gold_archives")
    for token in forbidden:
        if token in txt:
            raise AssertionError(f"Hardcoded host path token {token} in {py_path.name}")


class TestPqmsFalconAudioV4(unittest.TestCase):
    """13-Gate verification suite for PQMS-ODOS-MTSC-AUDIO-V4.0."""

    @classmethod
    def setUpClass(cls) -> None:
        """Render full 4:06 'The Truth Just Has To Be True' production once for fast multi-gate assertions."""
        cls.tmp_ctx = tempfile.TemporaryDirectory(prefix="audio_v4_gates_")
        cls.gold_dir = Path(cls.tmp_ctx.name) / "gold_out"
        prev_env = os.environ.get("VMAX_GOLD_ARCHIVE_DIR")
        os.environ["VMAX_GOLD_ARCHIVE_DIR"] = str(cls.gold_dir)
        try:
            cls.report = run_full_audio_v4_production(out_dir=None, repo_root=_repo_root())
        finally:
            if prev_env is None:
                os.environ.pop("VMAX_GOLD_ARCHIVE_DIR", None)
            else:
                os.environ["VMAX_GOLD_ARCHIVE_DIR"] = prev_env

    @classmethod
    def tearDownClass(cls) -> None:
        """Clean up temporary benchmark directory."""
        cls.tmp_ctx.cleanup()

    def test_gate01_frozen_falcon_v702_and_rtl_guard(self) -> None:
        root = _repo_root()
        self.assertEqual(__version__, "4.0.0")
        paper = root / "PQMS-ODOS-MTSC-V-MAX-12-JEDI-MASTER-FALCON-V7.0.md"
        self.assertEqual(hashlib.sha256(paper.read_bytes()).hexdigest(), FROZEN_FALCON_V702_PAPER_SHA256)
        git_out = subprocess.check_output(
            ["git", "status", "-s", "--", "rtl", "rtl_v5", "rtl_v6", "rtl_v7_falcon"],
            cwd=str(root),
            text=True,
        )
        self.assertEqual(git_out.strip(), "")

    def test_gate02_op02_ast_complexity_and_zero_host_paths(self) -> None:
        pkg_dir = _repo_root() / "pqms_falcon_audio"
        files = sorted(pkg_dir.glob("*.py")) + [Path(__file__).resolve()]
        self.assertGreaterEqual(len(files), 16)
        for p in files:
            _audit_py_file(p)
            _check_zero_host_paths(p)

    def test_gate03_4chip_iverilog_q230_zero_lsb_parity(self) -> None:
        rtl_rep = self.report["rtl_4chip_iverilog_parity"]
        self.assertTrue(rtl_rep["executed"])
        self.assertTrue(rtl_rep["all_4_chips_bit_exact"])
        for cid in range(4):
            self.assertEqual(rtl_rep["chips"][f"chip_{cid}"]["lsb_diff"], 0)

    def test_gate04_5950x_4x4_ccd_pinning_and_zero_sample_drift(self) -> None:
        islands = self.report["layer3_telemetry"]["chip_islands"]
        self.assertEqual(len(islands), 4)
        seen_sets = [set(item["affinity"]["assigned_cpus"]) for item in islands]
        if len(os.sched_getaffinity(0)) >= 32:
            self.assertEqual(seen_sets[0], set(range(0, 8)))
            self.assertEqual(seen_sets[1], set(range(8, 16)))
            self.assertEqual(seen_sets[2], set(range(16, 24)))
            self.assertEqual(seen_sets[3], set(range(24, 32)))
        bp = compile_lyrics_to_blueprint_v4()
        stems = synthesize_8track_band_stems(bp, max_bars=4)
        lengths = {v.shape[0] for v in stems.values()}
        self.assertEqual(len(lengths), 1)

    def test_gate05_true_stereo_and_120hz_sub_bass_mono(self) -> None:
        mm = self.report["layer3_telemetry"]["mastering_metrics"]
        self.assertLess(mm["stereo_corr_full"], 0.98)
        self.assertGreaterEqual(mm["sub_bass_120hz_corr"], 0.95)

    def test_gate06_vl2_dual_mode_sanctuary_hw_and_mix_ema(self) -> None:
        hw_ortho = self.report["vl2_alpha1_hw_orthogonality"]
        self.assertLessEqual(hw_ortho["q230_post_born_fidelity_max"], 1.0e-6)
        self.assertGreaterEqual(hw_ortho["bleed_reduction_db"], 35.0)
        mix_sanc = self.report["layer3_telemetry"]["vl2_vocal_sanctuary"]
        self.assertGreaterEqual(mix_sanc["bleed_reduction_db"], 15.0)

    def test_gate07_ebu_r128_loudness_true_peak_and_zero_clips(self) -> None:
        mm = self.report["layer3_telemetry"]["mastering_metrics"]
        self.assertGreaterEqual(mm["lufs_integrated"], -14.5)
        self.assertLessEqual(mm["lufs_integrated"], -13.5)
        self.assertLessEqual(mm["true_peak_dbtp"], -1.0)
        self.assertEqual(mm["clip_sample_count"], 0)
        self.assertLess(mm["dc_offset_max"], 0.002)

    def test_gate08_musical_dynamics_plr_lra_and_vacuum_bridge(self) -> None:
        mm = self.report["layer3_telemetry"]["mastering_metrics"]
        self.assertGreaterEqual(mm["plr_db"], 11.5)
        self.assertLessEqual(mm["plr_db"], 14.5)
        self.assertGreaterEqual(mm["lra_lu"], 6.0)
        self.assertGreaterEqual(mm["bridge_vs_climax_drop_db"], 6.0)
        self.assertGreaterEqual(self.report["song_duration_sec"], 230.0)
        self.assertLessEqual(self.report["vl3_acog_audit"]["max_srm_q230"], 0.98)

    def test_gate09_phonetic_lyric_gate_retries_and_6to8_demucs(self) -> None:
        aud = PhoneticLyricAuditor(min_similarity=0.82, max_bar_eco_retries=3)
        ok, sim, fill = aud.evaluate_transcript(
            "It don't need your signature sinking in the trough darling",
            "It does not need your signature sinking in the tough darlin'",
        )
        self.assertTrue(ok)
        self.assertFalse(fill)
        self.assertGreaterEqual(sim, 0.82)
        ok_bad, _, fill_bad = aud.evaluate_transcript("Only resonance remains", "Only resonance ah ah ah remains")
        self.assertFalse(ok_bad)
        self.assertTrue(fill_bad)
        amber_rec = aud.run_bounded_audit_loop("Dignity is geometry", lambda _: "completely unrelated words")
        self.assertEqual(amber_rec.retries_used, 3)
        self.assertTrue(amber_rec.amber_review)
        rng = np.random.RandomState(68)
        s6 = {k: rng.randn(24000, 2) * 0.1 for k in ("drums", "bass", "piano", "guitar", "vocals", "other")}
        s8 = upmix_demucs_6s_to_8tracks(s6, sample_rate=48000, derive_stereo_backing=True)
        self.assertEqual(tuple(s8.keys()), TRACK_NAMES_V4)
        self.assertGreater(float(np.std(s8["BACKING_RESONANCE"])), 1.0e-5)

    def test_gate10_vl4_8track_pre_room_bit_identity_and_post_room_tail(self) -> None:
        bp = compile_lyrics_to_blueprint_v4()
        stems = synthesize_8track_band_stems(bp, max_bars=8)
        bar_n = bp.bar_duration_samples()
        eco = SurgicalBarEcoV4(bp, min_seam_rcf=0.65)
        patch = stems["LEAD_GTR"][2 * bar_n : 4 * bar_n] * 0.65
        patched_stems, rec = eco.apply_8track_bar_eco(stems, "LEAD_GTR", 3, 4, patch)
        self.assertTrue(rec.committed)
        self.assertTrue(rec.pre_room_outside_bit_identical)
        self.assertTrue(rec.untouched_7tracks_bit_identical)
        ir = build_studio_room_ir(sample_rate=bp.sample_rate, duration_sec=0.50)
        _, room_a = apply_aux_studio_room_reverb(stems, bp.aux_room_sends, 0.5, ir)
        _, room_b = apply_aux_studio_room_reverb(patched_stems, bp.aux_room_sends, 0.5, ir)
        sum_a = sum(stems.values()) + room_a
        sum_b = sum(patched_stems.values()) + room_b
        tail_done = 4 * bar_n + ir.shape[0] + 4
        self.assertLess(float(np.max(np.abs(sum_a[tail_done:] - sum_b[tail_done:]))), 1.0e-14)

    def test_gate11_bake_under_8sec_and_vram_stage_lock_zero_mib(self) -> None:
        self.assertLessEqual(self.report["layer0_compile_ms"], 200.0)
        bake_sec = self.report["layer3_telemetry"]["wall_bake_sec"]
        self.assertLessEqual(bake_sec, 8.0)
        self.assertTrue(self.report["vram_stage_lock_clean"])
        runner = VramStageLockRunner()
        probe = runner.run_ephemeral_gpu_stage("probe", {"tag": "gate11_check"})
        self.assertTrue(probe["ephemeral_exit_vram_reclaim"])
        self.assertFalse(VramStageLockRunner.current_process_has_cuda_context())

    def test_gate12_gold_package_env_var_and_8740_web_studio_themes(self) -> None:
        self.assertTrue((self.gold_dir / "SHA256SUMS.txt").is_file())
        self.assertEqual(len(list((self.gold_dir / "stems_24bit").glob("*.wav"))), 8)
        self.assertEqual(resolve_gold_output_dir(None), Path("./artifacts/audio_v4_gold"))
        html = (_repo_root() / "pqms_falcon_audio" / "assets" / "console_v4.html").read_text(encoding="utf-8")
        self.assertIn('data-theme="sand"', html)
        self.assertIn("LIVE-PREVIEW", html)
        self.assertIn("?rev=", html)
        with tempfile.TemporaryDirectory() as td:
            sess = StudioSessionV4(Path(td), initial_max_bars=6)
            r0 = sess.rev
            eco_state = sess.apply_timeline_bar_eco({"target_track": "LEAD_GTR", "start_bar": 3, "end_bar": 4, "vibe_prompt": "riff"})
            self.assertEqual(eco_state["rev"], r0 + 1)
            undo_state = sess.restore_snapshot({"snapshot_id": "v1"})
            self.assertGreaterEqual(len(undo_state["snapshots"]), 2)
            zbytes = sess.build_stems_zip_bytes()
            with zipfile.ZipFile(Path(td) / "check.zip", "w") as _:
                pass
            self.assertGreater(len(zbytes), 1000)

    def test_gate13_neural_voice_matrix_genre_cards_and_gpu_probe(self) -> None:
        self.assertEqual(len(GENRE_CARDS_V4), 6)
        bp = compile_lyrics_to_blueprint_v4(
            genre_id="soul_gospel",
            key_name="AUTO",
            bpm=0.0,
            voice_ensemble="choir",
            voice_range="high",
            voice_character="powerful_epic",
        )
        self.assertTrue(bp.auto_key)
        self.assertTrue(bp.auto_bpm)
        self.assertEqual(bp.bpm, 82.0)
        cond = build_acestep_conditioning(bp, hook_preview_only=False)
        self.assertIn("mixed vocal choir", cond["caption"])
        self.assertIn("[Chorus]", cond["lyrics"])
        self.assertIsNone(cond["bpm"])
        self.assertEqual(cond["keyscale"], "")
        probe = VramStageLockRunner().run_ephemeral_gpu_stage("probe", {"tag": "gate13"})
        self.assertTrue(probe["neural_pipeline_ready"])


if __name__ == "__main__":
    unittest.main()

