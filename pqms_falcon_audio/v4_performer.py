"""
pqms_falcon_audio/v4_performer.py

Layer 2 (PQMS-ODOS-MTSC-AUDIO-V4.0):
- Real Open-Source Neural Full-Song & Vocal Generator Pipeline on RTX 4060 Ti 16 GB:
  ACE-Step 1.5 (text2music, cover/remaster, time-window bar repaint) ->
  htdemucs_6s 6->8 True-Stereo Stem Unpacker ->
  faster-whisper + PhoneticLyricAuditor vocal lyric verification ->
  100% VRAM-STAGE-LOCK ephemeral subprocess exit (0 MiB GPU retained in studio).
- Fast deterministic CPU CI test synthesizer retained strictly for rapid <35 s unit tests.

Every function strictly obeys OP02: McCabe CC <= 5, 0 semicolons, 0 tabs.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
from scipy import signal

from pqms_falcon_audio.v4_arranger import (
    SectionSpecV4,
    SongBlueprintV4,
    TRACK_NAMES_V4,
    build_acestep_conditioning,
)
from pqms_falcon_audio.wav_io import read_wav, write_wav

CONTRACTION_MAP: Dict[str, str] = {
    "don't": "do not",
    "doesn't": "do not",
    "ain't": "am not",
    "can't": "cannot",
    "won't": "will not",
    "it's": "it is",
    "there's": "there is",
    "you're": "you are",
    "let's": "let us",
    "darlin'": "darling",
    "darlin": "darling",
}

FILLER_BLACKLIST: Tuple[str, ...] = (
    "ah ah ah",
    "oh yeah yeah",
    "la la la",
    "ooh ooh ooh",
    "na na na",
)

MINOR_SCALE_OFFSETS: Tuple[int, ...] = (0, 2, 3, 5, 7, 8, 10, 12)


@dataclass(frozen=True)
class PhoneticAuditReceipt:
    """Result of normalized phonetic lyric check and bounded bar-ECO retry loop."""

    passed: bool
    phonetic_similarity: float
    filler_detected: bool
    retries_used: int
    amber_review: bool
    status: str


def _semitone_hz(root_hz: float, semitones: float) -> float:
    """Convert semitone offset above root_hz to frequency in Hz."""
    return float(root_hz * (2.0 ** (float(semitones) / 12.0)))


def _stereo_pair(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    """Stack 1-D left and right channels into (N, 2) float64 stereo array."""
    return np.column_stack([left.astype(np.float64), right.astype(np.float64)])


def _ensure_stereo(pcm: np.ndarray) -> np.ndarray:
    """Convert mono (N,) or (N, 1) or stereo (N, 2) array to (N, 2) float64."""
    arr = np.asarray(pcm, dtype=np.float64)
    if arr.ndim == 1:
        return np.column_stack([arr, arr])
    if arr.shape[1] == 1:
        return np.column_stack([arr[:, 0], arr[:, 0]])
    return arr[:, :2].copy()


def _synth_bar_drums(t_bar: np.ndarray, bpm: float, variant: int, is_pickup: bool) -> np.ndarray:
    """CI test fixture: synthesize stereo drum kit bar."""
    beat_hz = bpm / 60.0
    b_idx = np.floor(t_bar * beat_hz).astype(int) % 4
    b_phase = np.mod(t_bar * beat_hz, 1.0)
    kick_mask = np.where((b_idx == 0) | (b_idx == 2), 1.0, 0.0)
    kick_env = kick_mask * np.exp(-b_phase * 15.0)
    kick = 0.56 * kick_env * np.sin(2.0 * np.pi * (52.0 + 36.0 * kick_env) * t_bar)
    rng = np.random.RandomState(1000 + variant * 17)
    noise = rng.randn(t_bar.size)
    snare_mask = np.where((b_idx == 1) | (b_idx == 3), 1.0, 0.0)
    snare_decay = 28.0 if is_pickup else 13.0
    snare_env = snare_mask * np.exp(-b_phase * snare_decay)
    snare_body = (0.18 * np.sin(2.0 * np.pi * 188.0 * t_bar) + 0.30 * noise) * snare_env
    hat_phase = np.mod(t_bar * beat_hz * 2.0, 1.0)
    hat = 0.10 * noise * np.exp(-hat_phase * 34.0)
    fill = (0.16 * noise * np.exp(-np.mod(t_bar * beat_hz * 4.0, 1.0) * 18.0)) if (variant % 4 == 3) else 0.0
    left = kick + snare_body + 1.15 * hat + fill
    right = kick + 0.96 * snare_body + 0.72 * np.roll(hat, 14) + 0.85 * fill
    return _stereo_pair(left, right)


def _synth_bar_bass(t_bar: np.ndarray, bpm: float, f_root: float, variant: int) -> np.ndarray:
    """CI test fixture: synthesize warm sub-bass & fifth pulse."""
    beat_hz = bpm / 60.0
    b_phase = np.mod(t_bar * beat_hz, 1.0)
    b_idx = np.floor(t_bar * beat_hz).astype(int) % 4
    fifth = f_root * 1.4983 if (variant % 2 == 1) else f_root
    f_seq = np.where(b_idx == 3, fifth, f_root)
    pluck_env = (1.0 - np.exp(-b_phase * 90.0)) * np.exp(-b_phase * 2.6)
    fund = np.sin(2.0 * np.pi * f_seq * t_bar)
    harm2 = 0.38 * np.sin(4.0 * np.pi * f_seq * t_bar + 0.2)
    harm3 = 0.16 * np.sin(6.0 * np.pi * f_seq * t_bar)
    mono = 0.52 * pluck_env * (fund + harm2 + harm3)
    return _stereo_pair(mono, mono)


def _synth_bar_keys(t_bar: np.ndarray, f_chord: float, variant: int) -> np.ndarray:
    """CI test fixture: synthesize rotary organ stereo chord bed."""
    f_base = f_chord * 4.0
    f_third = _semitone_hz(f_base, 3.0)
    f_fifth = _semitone_hz(f_base, 7.0)
    rotary_l = 0.78 + 0.22 * np.sin(2.0 * np.pi * (1.8 + 0.3 * (variant % 2)) * t_bar)
    rotary_r = 0.78 + 0.22 * np.cos(2.0 * np.pi * (1.8 + 0.3 * (variant % 2)) * t_bar)
    triad = (
        0.34 * np.sin(2.0 * np.pi * f_base * t_bar)
        + 0.26 * np.sin(2.0 * np.pi * f_third * t_bar)
        + 0.24 * np.sin(2.0 * np.pi * f_fifth * t_bar)
        + 0.12 * np.sin(4.0 * np.pi * f_base * t_bar)
    )
    edge = np.sin(np.pi * np.linspace(0.01, 0.99, t_bar.size)) ** 0.25
    return _stereo_pair(triad * rotary_l * edge * 0.48, triad * rotary_r * edge * 0.48)


def _synth_bar_rhythm_guitar(t_bar: np.ndarray, bpm: float, f_chord: float, sr: int) -> np.ndarray:
    """CI test fixture: synthesize stereo rhythm guitar chord pulses."""
    beat_hz = bpm / 60.0
    strum_phase = np.mod(t_bar * beat_hz * 2.0, 1.0)
    strum_env = (1.0 - np.exp(-strum_phase * 140.0)) * np.exp(-strum_phase * 5.2)
    f_g = f_chord * 2.0
    raw = (
        0.50 * np.sin(2.0 * np.pi * f_g * t_bar)
        + 0.38 * np.sin(2.0 * np.pi * _semitone_hz(f_g, 7.0) * t_bar)
        + 0.28 * np.sin(2.0 * np.pi * _semitone_hz(f_g, 12.0) * t_bar)
        + 0.22 * np.sin(2.0 * np.pi * _semitone_hz(f_g, 15.0) * t_bar)
    )
    driven = np.tanh(raw * 1.9) * strum_env * 0.42
    haas = max(1, int(0.009 * sr))
    return _stereo_pair(driven, np.roll(driven * 0.94, haas))


def _synth_bar_lead_guitar(
    t_bar: np.ndarray,
    bpm: float,
    f_chord: float,
    is_heavy: bool,
    variant: int,
) -> np.ndarray:
    """CI test fixture: synthesize tube lead guitar motif."""
    beat_hz = bpm / 60.0
    step_idx = np.floor(t_bar * beat_hz).astype(int) % 4
    pent = np.array([0.0, 3.0, 5.0, 7.0, 10.0, 12.0])
    chosen = pent[(step_idx + variant) % pent.size]
    f_note = _semitone_hz(f_chord * 8.0, 0.0) * (2.0 ** (chosen / 12.0))
    vib = 1.0 + 0.007 * np.sin(2.0 * np.pi * 5.1 * t_bar)
    note_phase = np.mod(t_bar * beat_hz, 1.0)
    env = (1.0 - np.exp(-note_phase * 85.0)) * np.exp(-note_phase * 2.4)
    drive = 3.1 if is_heavy else 1.8
    tone = np.sin(2.0 * np.pi * f_note * vib * t_bar) + 0.45 * np.sin(4.0 * np.pi * f_note * vib * t_bar)
    sig = np.tanh(tone * drive) * env * 0.36
    return _stereo_pair(sig * 1.04, np.roll(sig * 0.88, 9))


def _synth_bar_brass_strings(t_bar: np.ndarray, f_chord: float, variant: int) -> np.ndarray:
    """CI test fixture: synthesize strings & brass formant swells."""
    swell = np.sin(np.pi * np.linspace(0.02, 0.98, t_bar.size)) ** 0.7
    f_hi = f_chord * 4.0
    partials = [
        (f_hi, 0.22),
        (_semitone_hz(f_hi, 7.0), 0.20),
        (1760.0 + 30.0 * (variant % 3), 0.24),
        (2380.0, 0.26),
        (3120.0, 0.18),
    ]
    sig_l = np.zeros_like(t_bar)
    sig_r = np.zeros_like(t_bar)
    for freq, amp in partials:
        sig_l += amp * np.sin(2.0 * np.pi * freq * t_bar + 0.15)
        sig_r += amp * np.sin(2.0 * np.pi * (freq * 1.0015) * t_bar + 0.65)
    return _stereo_pair(sig_l * swell * 0.46, sig_r * swell * 0.46)


def _synth_bar_contralto_vocal(t_bar: np.ndarray, bpm: float, f_root: float, variant: int) -> np.ndarray:
    """CI test fixture: synthesize vocal formant test signal."""
    beat_hz = bpm / 60.0
    syl_idx = np.floor(t_bar * beat_hz * 1.5).astype(int)
    deg_table = np.array([0, 3, 5, 7, 8, 7, 5, 3], dtype=np.float64)
    semi = deg_table[(syl_idx + variant) % 8]
    f_base = _semitone_hz(f_root * 4.0, 0.0) * (2.0 ** (semi / 12.0))
    vib = 1.0 + 0.011 * np.sin(2.0 * np.pi * 5.4 * t_bar)
    dt = float(t_bar[1] - t_bar[0]) if t_bar.size > 1 else (1.0 / 48000.0)
    inst_phase = 2.0 * np.pi * np.cumsum(f_base * vib) * dt
    syl_env = 0.42 + 0.58 * (np.sin(np.pi * np.mod(t_bar * beat_hz * 1.5, 1.0)) ** 0.6)
    glottal = np.zeros_like(t_bar)
    for h in (1, 2, 3, 5, 8, 10, 12, 14, 16):
        formant_peak = 0.30 / (1.0 + 0.16 * abs(h - 11))
        glottal += formant_peak * np.sin(h * inst_phase)
    mono = glottal * syl_env * 0.54
    return _stereo_pair(mono, mono)


def _synth_bar_backing_resonance(t_bar: np.ndarray, f_root: float, is_outro: bool) -> np.ndarray:
    """CI test fixture: synthesize Track-8 backing harmony test signal."""
    f_fifth = _semitone_hz(f_root * 8.0, 7.0)
    f_ninth = _semitone_hz(f_root * 8.0, 14.0)
    shimmer = 0.72 + 0.28 * np.sin(2.0 * np.pi * 0.45 * t_bar)
    bell_env = np.exp(-np.linspace(0.0, 1.4 if is_outro else 0.4, t_bar.size))
    left = (0.28 * np.sin(2.0 * np.pi * f_fifth * t_bar) + 0.20 * np.sin(2.0 * np.pi * f_ninth * t_bar)) * shimmer * bell_env
    right = (0.28 * np.sin(2.0 * np.pi * (f_fifth * 1.001) * t_bar + 0.5) + 0.20 * np.sin(2.0 * np.pi * f_ninth * t_bar)) * shimmer * bell_env
    return _stereo_pair(left, right)


def _outro_xyz_scale(track: str, rel_pos: float) -> float:
    """Compute progressive x -> y -> z dimensional dissolve factor across Outro bars."""
    if track in ("DRUMS", "BASS"):
        return float(max(0.0, 1.0 - rel_pos * 2.6))
    if track in ("KEYS", "RHYTHM_GTR"):
        return float(max(0.0, 1.0 - max(0.0, rel_pos - 0.25) * 2.2))
    if track in ("LEAD_GTR", "BRASS_STRINGS"):
        return float(max(0.0, 1.0 - max(0.0, rel_pos - 0.50) * 2.2))
    return 1.0


def _bar_track_gain(sec: SectionSpecV4, track: str, bar_num: int, pickup_bars: int) -> float:
    """Compute deterministic per-bar gain envelope including pickup shunt and x-y-z outro dissolve."""
    base_w = float(sec.track_weights.get(track, 0.0))
    if (bar_num <= pickup_bars) & (track == "LEAD_VOCAL"):
        return 0.0
    if not sec.dissolve_xyz:
        return base_w
    span = max(1, sec.end_bar - sec.start_bar + 1)
    rel = float(bar_num - sec.start_bar) / float(span)
    return base_w * _outro_xyz_scale(track, rel)


def _render_one_bar_8tracks(
    t_bar: np.ndarray,
    bp: SongBlueprintV4,
    sec: SectionSpecV4,
    bar_num: int,
) -> Dict[str, np.ndarray]:
    """Synthesize all 8 pre-room stereo tracks for a single CI test bar."""
    rel_idx = bar_num - sec.start_bar
    chord_semi = sec.chord_semitones[rel_idx % len(sec.chord_semitones)]
    f_root = bp.root_hz_sub1()
    f_chord = _semitone_hz(f_root, float(chord_semi))
    is_pickup = bar_num <= bp.pickup_bars
    is_heavy = sec.role == "CLIMAX_HEAVY"
    raw = {
        "DRUMS": _synth_bar_drums(t_bar, bp.bpm, bar_num, is_pickup),
        "BASS": _synth_bar_bass(t_bar, bp.bpm, f_chord, bar_num),
        "KEYS": _synth_bar_keys(t_bar, f_chord, bar_num),
        "RHYTHM_GTR": _synth_bar_rhythm_guitar(t_bar, bp.bpm, f_chord, bp.sample_rate),
        "LEAD_GTR": _synth_bar_lead_guitar(t_bar, bp.bpm, f_chord, is_heavy, bar_num),
        "BRASS_STRINGS": _synth_bar_brass_strings(t_bar, f_chord, bar_num),
        "LEAD_VOCAL": _synth_bar_contralto_vocal(t_bar, bp.bpm, f_root, bar_num),
        "BACKING_RESONANCE": _synth_bar_backing_resonance(t_bar, f_root, sec.dissolve_xyz),
    }
    return {k: v * _bar_track_gain(sec, k, bar_num, bp.pickup_bars) for k, v in raw.items()}


def _build_bar_section_map(sections: List[SectionSpecV4]) -> Dict[int, SectionSpecV4]:
    """Map 1-based bar index directly to its owning SectionSpecV4."""
    mapping: Dict[int, SectionSpecV4] = {}
    for sec in sections:
        for b_idx in range(sec.start_bar, sec.end_bar + 1):
            mapping[b_idx] = sec
    return mapping


def _write_bar_into_stems(
    stems: Dict[str, np.ndarray],
    bar_audio: Dict[str, np.ndarray],
    s0: int,
    s1: int,
) -> None:
    """Copy rendered bar slice into pre-allocated full-song stem buffers."""
    for name in TRACK_NAMES_V4:
        stems[name][s0:s1] = bar_audio[name]


def synthesize_8track_band_stems(
    blueprint: SongBlueprintV4,
    max_bars: Optional[int] = None,
) -> Dict[str, np.ndarray]:
    """Fast 0-MiB-VRAM deterministic 8-track test synthesizer for CI & rapid unit verification."""
    n_bars = min(blueprint.total_bars(), max_bars) if max_bars else blueprint.total_bars()
    bar_n = blueprint.bar_duration_samples()
    total_n = n_bars * bar_n
    stems = {k: np.zeros((total_n, 2), dtype=np.float64) for k in TRACK_NAMES_V4}
    t_bar = np.arange(bar_n, dtype=np.float64) / float(blueprint.sample_rate)
    sec_by_bar = _build_bar_section_map(blueprint.sections)
    fallback_sec = blueprint.sections[0]
    for b_num in range(1, n_bars + 1):
        bar_audio = _render_one_bar_8tracks(t_bar, blueprint, sec_by_bar.get(b_num, fallback_sec), b_num)
        _write_bar_into_stems(stems, bar_audio, (b_num - 1) * bar_n, b_num * bar_n)
    return stems


def cache_8stems_to_disk(
    stems: Dict[str, np.ndarray],
    cache_dir: Path,
    sample_rate: int = 48000,
) -> Dict[str, str]:
    """Write all 8 pre-room stereo stems as 24-bit WAVs and return SHA-256 map."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    hashes: Dict[str, str] = {}
    for idx, name in enumerate(TRACK_NAMES_V4, start=1):
        p = cache_dir / f"{idx:02d}_{name.lower()}.wav"
        hashes[name] = write_wav(p, stems[name], sample_rate=sample_rate, bits=24)
    return hashes


def load_cached_8stems_from_disk(cache_dir: Path) -> Tuple[Dict[str, np.ndarray], int]:
    """Reload cached 8 pre-room stereo stems from disk without GPU re-computation."""
    stems: Dict[str, np.ndarray] = {}
    sr = 48000
    for idx, name in enumerate(TRACK_NAMES_V4, start=1):
        pcm, sr = read_wav(cache_dir / f"{idx:02d}_{name.lower()}.wav")
        stems[name] = _ensure_stereo(pcm)
    return stems, int(sr)


def _split_guitar_rhythm_and_lead(guitar_st: np.ndarray, sample_rate: int) -> Tuple[np.ndarray, np.ndarray]:
    """Split htdemucs_6s guitar stem adaptively into Rhythm Mid Body (Track 4) & Lead Transients (Track 5)."""
    sos_lp = signal.butter(4, 2100.0, btype="lowpass", fs=sample_rate, output="sos")
    low_mid = signal.sosfiltfilt(sos_lp, guitar_st, axis=0)
    high_bite = guitar_st - low_mid
    env_fast = np.abs(high_bite)
    sos_env = signal.butter(2, 6.0, btype="lowpass", fs=sample_rate, output="sos")
    crest_mask = np.clip(signal.sosfiltfilt(sos_env, env_fast, axis=0) * 6.0, 0.0, 1.0)
    lead = high_bite * crest_mask + 0.35 * low_mid * crest_mask
    rhythm = guitar_st - 0.75 * lead
    return rhythm.astype(np.float64), lead.astype(np.float64)


def _derive_stereo_side_backing(vocals_st: np.ndarray, other_st: np.ndarray, sample_rate: int) -> np.ndarray:
    """Extract stereo vocal doubling/choir side-channel + upper harmonic shimmer onto Track 8."""
    side_voc = 0.5 * (vocals_st[:, 0] - vocals_st[:, 1])
    sos_bp = signal.butter(3, [220.0, 8500.0], btype="bandpass", fs=sample_rate, output="sos")
    harm_side = signal.sosfiltfilt(sos_bp, side_voc)
    sos_hi = signal.butter(3, 1400.0, btype="highpass", fs=sample_rate, output="sos")
    shimmer = signal.sosfiltfilt(sos_hi, other_st, axis=0) * 0.22
    haas = max(1, int(0.012 * sample_rate))
    wide_l = harm_side * 1.15 + shimmer[:, 0]
    wide_r = np.roll(-harm_side * 1.15, haas) + shimmer[:, 1]
    return _stereo_pair(wide_l, wide_r)


def upmix_demucs_6s_to_8tracks(
    demucs_6stems: Dict[str, np.ndarray],
    sample_rate: int = 48000,
    backing_harmony: Optional[np.ndarray] = None,
    derive_stereo_backing: bool = False,
) -> Dict[str, np.ndarray]:
    """Deterministic 6 -> 8 Stem Up-Mix Matrix mapping htdemucs_6s stems onto the 8 console lanes."""
    s6 = {k: _ensure_stereo(v) for k, v in demucs_6stems.items()}
    n_len = min(v.shape[0] for v in s6.values())
    rhy_g, lead_g = _split_guitar_rhythm_and_lead(s6["guitar"][:n_len], sample_rate)
    if backing_harmony is not None:
        back = _ensure_stereo(backing_harmony)[:n_len]
    elif derive_stereo_backing:
        back = _derive_stereo_side_backing(s6["vocals"][:n_len], s6["other"][:n_len], sample_rate)
    else:
        back = np.zeros((n_len, 2), dtype=np.float64)
    return {
        "DRUMS": s6["drums"][:n_len],
        "BASS": s6["bass"][:n_len],
        "KEYS": s6["piano"][:n_len],
        "RHYTHM_GTR": rhy_g,
        "LEAD_GTR": lead_g,
        "BRASS_STRINGS": s6["other"][:n_len],
        "LEAD_VOCAL": s6["vocals"][:n_len],
        "BACKING_RESONANCE": back,
    }


def _canonicalize_contractions(text: str) -> str:
    """Normalize punctuation, curly apostrophes, and English blues contractions."""
    clean = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    for src, dst in CONTRACTION_MAP.items():
        clean = re.sub(rf"\b{re.escape(src)}\b", dst, clean)
    return " ".join(re.findall(r"[a-z0-9\u00e0-\u017f]+", clean))


def _phonetic_digest(norm_text: str) -> str:
    """Convert normalized words into vowel-cluster & consonant-class phonetic skeleton."""
    s = re.sub(r"ough\b", "uf", norm_text)
    s = re.sub(r"gh", "", s)
    s = re.sub(r"ph", "f", s)
    s = re.sub(r"[dt]+", "t", s)
    s = re.sub(r"[szc]+", "s", s)
    s = re.sub(r"[aeiouy]+", "a", s)
    return s


def _has_unscripted_filler(ref_norm: str, hyp_norm: str) -> bool:
    """Detect hallucinated 'ah ah ah' / 'oh yeah' filler phrases absent from reference lyrics."""
    for phrase in FILLER_BLACKLIST:
        if (phrase in hyp_norm) & (phrase not in ref_norm):
            return True
    return False


class PhoneticLyricAuditor:
    """Normalized phonetic Whisper gate with filler blacklist and max_retries=3 cap."""

    def __init__(self, min_similarity: float = 0.82, max_bar_eco_retries: int = 3) -> None:
        self.min_similarity = float(min_similarity)
        self.max_bar_eco_retries = int(max_bar_eco_retries)

    def evaluate_transcript(self, reference_text: str, recognized_text: str) -> Tuple[bool, float, bool]:
        """Compare recognized vocals phonetically against reference text + filler blacklist."""
        ref_n = _canonicalize_contractions(reference_text)
        hyp_n = _canonicalize_contractions(recognized_text)
        filler = _has_unscripted_filler(ref_n, hyp_n)
        sim = SequenceMatcher(None, _phonetic_digest(ref_n), _phonetic_digest(hyp_n), autojunk=False).ratio()
        passed = (not filler) & (sim >= self.min_similarity)
        return bool(passed), round(float(sim), 4), filler

    def run_bounded_audit_loop(
        self,
        reference_text: str,
        transcribe_attempt_fn: Callable[[int], str],
    ) -> PhoneticAuditReceipt:
        """Execute at most max_bar_eco_retries repaints; mark AMBER_REVIEW instead of infinite loop."""
        best_sim = 0.0
        last_filler = False
        for attempt in range(self.max_bar_eco_retries + 1):
            hyp = transcribe_attempt_fn(attempt)
            ok, sim, filler = self.evaluate_transcript(reference_text, hyp)
            best_sim = max(best_sim, sim)
            last_filler = filler
            if ok:
                return PhoneticAuditReceipt(True, sim, False, attempt, False, "PHONETIC_LYRIC_VERIFIED")
        return PhoneticAuditReceipt(
            passed=False,
            phonetic_similarity=best_sim,
            filler_detected=last_filler,
            retries_used=self.max_bar_eco_retries,
            amber_review=True,
            status="AMBER_REVIEW_MAX_RETRIES_REACHED",
        )


class VramStageLockRunner:
    """Dispatches GPU stages strictly in short-lived child processes so studio VRAM == 0 MiB."""

    def __init__(self, log_dir: Path = Path("/tmp")) -> None:
        self.log_dir = Path(log_dir)

    def run_ephemeral_gpu_stage(self, stage: str, payload: Dict[str, Any], timeout_sec: int = 600) -> Dict[str, Any]:
        """Spawn isolated worker process for stage and return JSON receipt after process exit."""
        self.log_dir.mkdir(parents=True, exist_ok=True)
        in_json = self.log_dir / f"audio_v4_{stage}_in.json"
        out_json = self.log_dir / f"audio_v4_{stage}_out.json"
        log_file = self.log_dir / f"audio_v4_{stage}.log"
        in_json.write_text(json.dumps(payload), encoding="utf-8")
        cmd = [
            sys.executable,
            "-m",
            "pqms_falcon_audio.v4_gpu_worker",
            "--stage",
            stage,
            "--in-json",
            str(in_json),
            "--out-json",
            str(out_json),
        ]
        with log_file.open("w", encoding="utf-8") as lf:
            subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, timeout=timeout_sec, check=True)
        return json.loads(out_json.read_text(encoding="utf-8"))

    @staticmethod
    def current_process_has_cuda_context() -> bool:
        """Verify zero torch/CUDA context is loaded in the long-lived studio process."""
        if "torch" not in sys.modules:
            return False
        torch_mod = sys.modules["torch"]
        return bool(torch_mod.cuda.is_initialized())


def _load_6stems_from_paths(stem_paths: Dict[str, str]) -> Tuple[Dict[str, np.ndarray], int]:
    """Read all 6 separated Demucs WAV files into float64 stereo numpy arrays."""
    out: Dict[str, np.ndarray] = {}
    sr = 48000
    for key in ("drums", "bass", "piano", "guitar", "vocals", "other"):
        pcm, sr = read_wav(Path(stem_paths[key]))
        out[key] = _ensure_stereo(pcm)
    return out, int(sr)


def align_blueprint_bars_to_audio(bp: SongBlueprintV4, num_samples: int, resolved_bpm: float = 0.0) -> None:
    """Scale blueprint section bar ranges proportionally to match exact generated neural song length."""
    if bp.auto_bpm & (resolved_bpm >= 45.0):
        bp.bpm = round(min(190.0, float(resolved_bpm)), 1)
    bar_n = max(1, bp.bar_duration_samples())
    actual_bars = max(len(bp.sections), int(round(float(num_samples) / float(bar_n))))
    orig_total = max(1, bp.total_bars())
    cur = 1
    for idx, sec in enumerate(bp.sections):
        orig_span = max(1, sec.end_bar - sec.start_bar + 1)
        scaled = max(2, int(round(float(orig_span * actual_bars) / float(orig_total))))
        sec.start_bar = cur
        is_last = idx == (len(bp.sections) - 1)
        sec.end_bar = max(cur, actual_bars) if is_last else (cur + scaled - 1)
        cur = sec.end_bar + 1


def _run_acestep_source_stage(
    runner: VramStageLockRunner,
    cond: Dict[str, Any],
    work_dir: Path,
    quality_mode: str,
    src_upload: Optional[Path],
    upload_mode: str,
    cover_strength: float,
    seed: int,
) -> Tuple[Path, Dict[str, Any]]:
    """Produce neural_full_mix.wav via ACE-Step 1.5 text2music/cover, or pass direct upload for demucs_only."""
    neural_mix = work_dir / "neural_full_mix.wav"
    if (src_upload is not None) & (upload_mode == "demucs_only"):
        return src_upload, {"status": "DIRECT_UPLOAD_DEMUCS", "dit_model": "uploaded_audio", "gen_sec": 0.0}
    task = "cover" if (src_upload is not None) else "text2music"
    stage_name = "acestep_cover" if (task == "cover") else "acestep_generate"
    req = dict(cond)
    req.update(
        {
            "task_type": task,
            "quality_mode": quality_mode,
            "src_audio": str(src_upload) if (src_upload is not None) else None,
            "audio_cover_strength": float(cover_strength),
            "out_wav": str(neural_mix),
            "seed": int(seed),
        }
    )
    ace_rec = runner.run_ephemeral_gpu_stage(stage_name, req, timeout_sec=600)
    return neural_mix, ace_rec


def generate_neural_8track_song(
    blueprint: SongBlueprintV4,
    work_dir: Path,
    quality_mode: str = "sft",
    hook_preview_only: bool = False,
    uploaded_audio_path: Optional[Path] = None,
    upload_mode: str = "cover",
    cover_strength: float = 0.65,
    seed: int = -1,
) -> Tuple[Dict[str, np.ndarray], Dict[str, Any]]:
    """Generate real sung full-band song via ACE-Step 1.5, unpack 6->8 Demucs stems, and audit vocals."""
    work_dir.mkdir(parents=True, exist_ok=True)
    runner = VramStageLockRunner(log_dir=Path("/tmp"))
    cond = build_acestep_conditioning(blueprint, hook_preview_only=hook_preview_only)
    mix_path, ace_rec = _run_acestep_source_stage(
        runner,
        cond,
        work_dir,
        quality_mode,
        uploaded_audio_path,
        upload_mode,
        cover_strength,
        seed,
    )
    dw_rec = runner.run_ephemeral_gpu_stage(
        "demucs_and_whisper",
        {
            "audio_path": str(mix_path),
            "stems_dir": str(work_dir / "demucs_6s"),
            "vocal_language": cond["vocal_language"],
            "run_whisper": True,
        },
        timeout_sec=600,
    )
    s6, sr = _load_6stems_from_paths(dw_rec["stem_paths"])
    blueprint.sample_rate = sr
    stems8 = upmix_demucs_6s_to_8tracks(s6, sample_rate=sr, derive_stereo_backing=True)
    align_blueprint_bars_to_audio(blueprint, int(dw_rec["num_samples"]), float(ace_rec.get("resolved_bpm", 0.0)))
    auditor = PhoneticLyricAuditor(min_similarity=0.80, max_bar_eco_retries=3)
    ref_txt = " ".join(blueprint.lyrics_words)
    ok, sim, filler = auditor.evaluate_transcript(ref_txt, str(dw_rec.get("whisper_transcript", "")))
    receipt = {
        "engine": "ACE-Step-1.5 + htdemucs_6s + faster-whisper",
        "dit_model": ace_rec.get("dit_model", quality_mode),
        "acestep_gen_sec": ace_rec.get("gen_sec", 0.0),
        "acestep_init_sec": ace_rec.get("init_sec", 0.0),
        "demucs_sec": dw_rec.get("demucs_sec", 0.0),
        "whisper_sec": dw_rec.get("whisper_sec", 0.0),
        "whisper_transcript": dw_rec.get("whisper_transcript", ""),
        "phonetic_similarity": sim,
        "phonetic_passed": ok,
        "filler_detected": filler,
        "hook_preview_only": hook_preview_only,
        "producer_caption": cond["caption"],
        "vram_zero_after_exit": not VramStageLockRunner.current_process_has_cuda_context(),
    }
    return stems8, receipt


def repaint_neural_window_to_8stems(
    blueprint: SongBlueprintV4,
    work_dir: Path,
    start_bar: int,
    end_bar: int,
    vibe_prompt: str,
    seed: int = -1,
) -> Tuple[Dict[str, np.ndarray], Dict[str, Any]]:
    """Run native ACE-Step 1.5 SFT audio repainting on [start_bar..end_bar] and unpack fresh 8 stems."""
    neural_mix = work_dir / "neural_full_mix.wav"
    runner = VramStageLockRunner(log_dir=Path("/tmp"))
    cond = build_acestep_conditioning(blueprint, hook_preview_only=False, extra_vibe=vibe_prompt)
    bar_sec = blueprint.bar_duration_sec()
    t_start = max(0.0, float(start_bar - 1) * bar_sec)
    t_end = max(t_start + 2.0, float(end_bar) * bar_sec)
    rep_rec = runner.run_ephemeral_gpu_stage(
        "acestep_repaint",
        {
            "task_type": "repaint",
            "quality_mode": "sft",
            "src_audio": str(neural_mix),
            "out_wav": str(neural_mix),
            "repainting_start": round(t_start, 3),
            "repainting_end": round(t_end, 3),
            "caption": cond["caption"],
            "lyrics": cond["lyrics"],
            "bpm": int(round(blueprint.bpm)),
            "keyscale": cond["keyscale"],
            "vocal_language": cond["vocal_language"],
            "seed": int(seed),
        },
        timeout_sec=600,
    )
    dw_rec = runner.run_ephemeral_gpu_stage(
        "demucs_and_whisper",
        {
            "audio_path": str(neural_mix),
            "stems_dir": str(work_dir / "demucs_6s"),
            "vocal_language": cond["vocal_language"],
            "run_whisper": True,
        },
        timeout_sec=600,
    )
    s6, sr = _load_6stems_from_paths(dw_rec["stem_paths"])
    stems8 = upmix_demucs_6s_to_8tracks(s6, sample_rate=sr, derive_stereo_backing=True)
    return stems8, {"repaint": rep_rec, "demucs_whisper": dw_rec}

