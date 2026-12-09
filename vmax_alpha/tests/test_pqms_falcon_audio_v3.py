"""
vmax_alpha/tests/test_pqms_falcon_audio_v3.py

Comprehensive unit, DSP, RTL Q2.30 parity, and OP02 AST complexity test suite for
PQMS-ODOS-MTSC-AUDIO-V3.0 (`pqms_falcon_audio` Open-Source Virtual Studio Layers).

Every test and helper function satisfies McCabe CC <= 5, 0 semicolons, 0 tabs.
"""

from __future__ import annotations

import ast
from pathlib import Path
import tempfile
import tokenize
import unittest

import numpy as np

from pqms_falcon_audio.acog_arranger import AcogArranger, SongBlueprint
from pqms_falcon_audio.apll_lyric_grid import ApllLyricGrid, compute_apll_gamma
from pqms_falcon_audio.crossover_sanctuary import FourBusCrossoverSanctuary
from pqms_falcon_audio.falcon_v7_hal import (
    FROZEN_FALCON_V702_PAPER_SHA256,
    FalconV7VirtualHal,
    hw_scout_norm_acc72,
    hw_split_square_s32,
    verify_rtl_reducer_parity,
)
from pqms_falcon_audio.studio_synth_bench import run_full_audio_v3_benchmark
from pqms_falcon_audio.surgical_bar_eco import OpenSourceAiStemAdapter, SurgicalBarEcoEngine
from pqms_falcon_audio.wav_io import read_wav, write_wav
from pqms_falcon_audio.web_console import StudioConsoleState


def _repo_root() -> Path:
    """Return repository root directory."""
    return Path(__file__).resolve().parents[2]


def _branch_weight(node: ast.AST) -> int:
    """Return McCabe decision-point increment for a single AST child node."""
    if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.comprehension)):
        return 1
    if isinstance(node, ast.BoolOp):
        return len(node.values) - 1
    return 0


def _func_cc(fn_node: ast.AST) -> int:
    """Compute McCabe cyclomatic complexity of a function AST node."""
    return 1 + sum(_branch_weight(child) for child in ast.walk(fn_node))


def _check_no_semicolons(py_path: Path) -> None:
    """Assert zero semicolon operator tokens in py_path."""
    with py_path.open("rb") as fh:
        for tok in tokenize.tokenize(fh.readline):
            if (tok.type == tokenize.OP) & (tok.string == ";"):
                raise AssertionError(f"Semicolon token in {py_path}:{tok.start[0]}")


def _check_max_cc5(py_path: Path, src: str) -> None:
    """Assert every function in py_path has McCabe CC <= 5."""
    tree = ast.parse(src, filename=str(py_path))
    fns = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    for node in fns:
        cc = _func_cc(node)
        if cc > 5:
            raise AssertionError(f"{py_path.name}:{node.name} McCabe CC={cc} > 5")


def _audit_py_file(py_path: Path) -> None:
    """Assert 0 tabs, 0 semicolons, and McCabe CC <= 5 on every function in py_path."""
    src = py_path.read_text(encoding="utf-8")
    if "\t" in src:
        raise AssertionError(f"Tab found in {py_path}")
    _check_no_semicolons(py_path)
    _check_max_cc5(py_path, src)


class TestPqmsFalconAudioV3(unittest.TestCase):
    """Verification suite for pqms_falcon_audio VL-0..VL-4 & Web Mixing Console."""

    def test_01_op02_ast_complexity_and_frozen_paper_guard(self) -> None:
        root = _repo_root()
        pkg_dir = root / "pqms_falcon_audio"
        py_files = sorted(pkg_dir.glob("*.py")) + [Path(__file__).resolve()]
        self.assertGreaterEqual(len(py_files), 9)
        for p in py_files:
            _audit_py_file(p)
        paper = root / "PQMS-ODOS-MTSC-V-MAX-12-JEDI-MASTER-FALCON-V7.0.md"
        import hashlib
        self.assertEqual(hashlib.sha256(paper.read_bytes()).hexdigest(), FROZEN_FALCON_V702_PAPER_SHA256)

    def test_02_pcm24_wav_roundtrip_snr_above_130db(self) -> None:
        t = np.arange(4800, dtype=np.float64) / 48000.0
        sig = 0.75 * np.sin(2.0 * np.pi * 440.0 * t)
        with tempfile.TemporaryDirectory() as td:
            wp = Path(td) / "test24.wav"
            sha = write_wav(wp, sig, sample_rate=48000, bits=24)
            self.assertEqual(len(sha), 64)
            rec, sr = read_wav(wp)
        self.assertEqual(sr, 48000)
        err = float(np.sqrt(np.mean((sig - rec[:, 0]) ** 2)))
        snr_db = 20.0 * np.log10(float(np.sqrt(np.mean(sig**2))) / (err + 1e-18))
        self.assertGreater(snr_db, 130.0)

    def test_03_vl0_hal_time_multiplex_and_iverilog_rtl_parity(self) -> None:
        hal = FalconV7VirtualHal(frame_ms=10.0)
        self.assertEqual(hal.slots_per_frame_budget, 4784)
        self.assertEqual(hw_split_square_s32(-0x8000_0000), 1 << 62)
        self.assertEqual(hw_scout_norm_acc72([1024] * 64), 64 * 1024 * 1024)
        rng = np.random.RandomState(702)
        u = rng.randn(768)
        u /= np.linalg.norm(u)
        res = verify_rtl_reducer_parity(_repo_root(), u, u, mask12=0xFFF)
        self.assertTrue(res["bit_exact_match"])
        self.assertEqual(res["lsb_diff"], 0)
        res_bus3 = verify_rtl_reducer_parity(_repo_root(), u, u, mask12=0x1C0)
        self.assertTrue(res_bus3["bit_exact_match"])

    def test_04_vl1_apll_groove_window_and_26s_eos_veto(self) -> None:
        g_in = compute_apll_gamma(0.20, 0.0, 0.50, jitter_ms=5.0)
        g_late = compute_apll_gamma(0.53, 0.0, 0.50, jitter_ms=5.0)
        self.assertGreater(g_in, 0.99)
        self.assertLess(g_late, 0.01)
        apll = ApllLyricGrid(["You", "walk", "in", "to", "my", "circle"], bpm=120.0)
        hal = FalconV7VirtualHal()
        ok = apll.evaluate_vocal_slot(hal, 0, 0.05, apll.slots[0].ref_vec_192d)
        self.assertTrue(ok["passed"])
        veto = apll.check_eos_proposal(completed_syllables=2, t_sec=26.0)
        self.assertFalse(veto["eos_permitted"])
        done = apll.check_eos_proposal(completed_syllables=6, t_sec=30.0)
        self.assertTrue(done["eos_permitted"])

    def test_05_vl2_lr4_unity_reconstruction_and_vocal_sanctuary(self) -> None:
        t = np.arange(48000, dtype=np.float64) / 48000.0
        mix = 0.3 * np.sin(2 * np.pi * 90 * t) + 0.3 * np.sin(2 * np.pi * 800 * t) + 0.3 * np.sin(2 * np.pi * 2600 * t)
        sanc = FourBusCrossoverSanctuary(sample_rate=48000)
        buses = sanc.split_stereo_or_mono_to_4buses(mix)
        summed = buses["BASS"] + buses["MID"] + buses["VOCAL"] + buses["BRASS"]
        trim = slice(2048, 45952)
        err = float(np.sqrt(np.mean((mix[trim] - summed[trim]) ** 2)))
        snr_db = 20.0 * np.log10(float(np.sqrt(np.mean(mix[trim] ** 2))) / (err + 1e-18))
        self.assertGreater(snr_db, 110.0)

    def test_06_vl3_zero_intro_shunt_acog_loop_veto_and_seam_bridge(self) -> None:
        bp = SongBlueprint(bpm=140.0, sample_rate=48000, no_intro_shunt=True)
        arr = AcogArranger(bp, window_bars=3)
        bar_n = bp.bar_duration_samples()
        t_bar = np.arange(bar_n, dtype=np.float64) / 48000.0
        one_bar = 0.4 * np.sin(2 * np.pi * 220 * t_bar)
        loop_track = np.tile(one_bar, 6)
        hal = FalconV7VirtualHal()
        audit = arr.audit_bars_acog(hal, loop_track)
        self.assertTrue(any(r["acog_loop_veto"] for r in audit))
        stems = {
            "BASS": np.tile(one_bar, 4),
            "MID": np.tile(one_bar, 4),
            "VOCAL": np.concatenate([np.zeros(2 * bar_n), np.tile(one_bar, 2)]),
            "BRASS": np.tile(one_bar, 4),
        }
        trimmed, info = arr.apply_zero_intro_shunt(stems)
        self.assertTrue(info["shunt_applied"])
        self.assertEqual(info["trimmed_bars"], 2)
        self.assertEqual(trimmed["VOCAL"].shape[0], 2 * bar_n)

    def test_07_vl4_surgical_bar_eco_firm_invariance_and_quarantine(self) -> None:
        bp = SongBlueprint(bpm=140.0, sample_rate=48000)
        bar_n = bp.bar_duration_samples()
        t = np.arange(8 * bar_n, dtype=np.float64) / 48000.0
        horn = 0.5 * np.sin(2 * np.pi * 1760 * t) + 0.3 * np.sin(2 * np.pi * 2420 * t)
        stems = {k: horn.copy() for k in ["BASS", "MID", "VOCAL", "BRASS"]}
        hal = FalconV7VirtualHal()
        eco = SurgicalBarEcoEngine(bp, min_seam_rcf=0.80)
        good_patch = 0.7 * horn[4 * bar_n : 6 * bar_n]
        patched, rec = eco.apply_bar_eco(hal, stems, "BRASS", 5, 6, good_patch)
        self.assertTrue(rec.committed)
        self.assertTrue(rec.untouched_samples_bit_identical)
        self.assertGreaterEqual(rec.frozen_backbone_ratio, 0.93)
        self.assertTrue(np.array_equal(patched["VOCAL"], stems["VOCAL"]))

        rng = np.random.RandomState(99)
        bad_patch = rng.randn(2 * bar_n)
        rolled, bad_rec = eco.apply_bar_eco(hal, stems, "BRASS", 5, 6, bad_patch)
        self.assertFalse(bad_rec.committed)
        self.assertTrue(bad_rec.quarantine_triggered)
        self.assertTrue(np.array_equal(rolled["BRASS"], stems["BRASS"]))

    def test_08_full_benchmark_console_state_and_ai_adapter_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_p = Path(td)
            rep = run_full_audio_v3_benchmark(out_p, repo_root=_repo_root())
            self.assertGreater(rep["vl2_crossover_vocal_sanctuary"]["bleed_reduction_db"], 40.0)
            self.assertTrue(rep["rtl_iverilog_q230_parity"]["master_12tile"]["bit_exact_match"])
            adapter = OpenSourceAiStemAdapter(sample_rate=48000)
            buses, backend = adapter.separate_wav_to_4buses(out_p / "02_falcon_audio_v3_sanctuary_master.wav")
            self.assertEqual(backend, "VL2_LR4_ZERO_PHASE_FALLBACK")
            self.assertEqual(set(buses.keys()), {"BASS", "MID", "VOCAL", "BRASS"})
            cstate = StudioConsoleState(out_p / "console")
            eco_res = cstate.apply_eco({"target_bus": "BRASS", "start_bar": 5, "end_bar": 6, "scale": 0.75})
            self.assertTrue(eco_res["bar_eco_receipt"]["committed"])


if __name__ == "__main__":
    unittest.main()
