"""
pqms_falcon_audio/v4_web_studio.py

3-Level Progressive-Disclosure Web Studio (:8740 / :8000) for PQMS-ODOS-MTSC-AUDIO-V4.0:
- Level 1 ("Erstellen"): Lyrics + 6 Genre Cards + Song Idea + 3D Voice Matrix
  (Frau/Mann/Duett/Chor x Tief/Mittel/Hoch x Klangfarbe) + Auto Key/Tempo +
  25s Hook-Schnelltest & Full Neural Song Generation (ACE-Step 1.5 + htdemucs_6s + Whisper)
  + Drag & Drop WAV/MP3/FLAC AI Studio-Cover/Remaster or Direct 6->8 Stem Rescue.
- Level 2 ("Tunen"): 8-Track Band Console (0 ms Web Audio API live faders + <= 8 s
  5950X 4-Chip Master Bake), 4 Global Macros, Loudness-Matched A/B, Snapshots/Undo,
  and Click-to-Select VL-4 Bar-ECO (with native ACE-Step 1.5 SFT neural repainting!).
- Level 3 ("Experten-Rack"): Panning, AUX_STUDIO_ROOM Sends, SongBlueprintV4 YAML,
  5950X 4x4 Core Telemetry, Whisper Transcript & SHA-256 Receipt.

Every function strictly obeys OP02: McCabe CC <= 5, 0 semicolons, 0 tabs.
"""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse
import zipfile

import numpy as np

from pqms_falcon_audio.v4_arranger import (
    GENRE_CARDS_V4,
    SongBlueprintV4,
    THE_TRUTH_DEFAULT_LYRICS,
    TRACK_NAMES_V4,
    compile_lyrics_to_blueprint_v4,
)
from pqms_falcon_audio.v4_console_4chip import FourChipFalconConsoleV4, SurgicalBarEcoV4
from pqms_falcon_audio.v4_performer import (
    cache_8stems_to_disk,
    generate_neural_8track_song,
    load_cached_8stems_from_disk,
    repaint_neural_window_to_8stems,
    synthesize_8track_band_stems,
    upmix_demucs_6s_to_8tracks,
)
from pqms_falcon_audio.wav_io import read_wav, write_wav


def _rescue_single_wav_to_8tracks(wav_bytes: bytes, temp_dir: Path) -> Tuple[Dict[str, np.ndarray], int]:
    """Fallback CPU 6->8 band-split rescue when neural GPU mode is disabled in unit tests."""
    from scipy import signal

    src_p = temp_dir / "uploaded_guide_input.wav"
    src_p.write_bytes(wav_bytes)
    pcm, sr = read_wav(src_p)
    st = np.column_stack([pcm, pcm]) if pcm.ndim == 1 else pcm[:, :2].astype(np.float64)
    sos_sub = signal.butter(4, 150.0, btype="lowpass", fs=sr, output="sos")
    sos_voc = signal.butter(4, [260.0, 4200.0], btype="bandpass", fs=sr, output="sos")
    sos_hi = signal.butter(4, 4200.0, btype="highpass", fs=sr, output="sos")
    bass = signal.sosfiltfilt(sos_sub, st, axis=0)
    mid = 0.5 * (st[:, 0] + st[:, 1])
    side = 0.5 * (st[:, 0] - st[:, 1])
    voc_m = signal.sosfiltfilt(sos_voc, mid)
    voc_st = np.column_stack([voc_m, voc_m])
    air = signal.sosfiltfilt(sos_hi, st, axis=0)
    gtr_side = np.column_stack([side, -side])
    s6 = {"drums": air * 0.7, "bass": bass, "piano": (st - bass - voc_st) * 0.5, "guitar": gtr_side, "vocals": voc_st, "other": air * 0.4}
    return upmix_demucs_6s_to_8tracks(s6, sample_rate=sr, derive_stereo_backing=True), sr


def _shape_patch_by_vibe(segment: np.ndarray, vibe_prompt: str) -> np.ndarray:
    """Apply musical vibe shaping to CPU test Bar-ECO patch when no neural mix is active."""
    v = vibe_prompt.lower()
    if ("vakuum" in v) | ("out" in v) | ("stille" in v) | ("aus" in v):
        return segment * 0.04
    if ("schwer" in v) | ("heavy" in v) | ("riff" in v) | ("rau" in v):
        return np.tanh(segment * 1.65) * 0.85
    return np.tanh(segment * 1.22) * 0.94


def _update_dict_floats(dst: Dict[str, float], incoming: Optional[Dict[str, Any]]) -> None:
    """Merge incoming numeric dictionary updates in-place."""
    if not incoming:
        return
    for k, val in incoming.items():
        if k in dst:
            dst[k] = float(val)


def _update_dict_bools(dst: Dict[str, bool], incoming: Optional[Dict[str, Any]]) -> None:
    """Merge incoming boolean dictionary updates in-place."""
    if not incoming:
        return
    for k, val in incoming.items():
        if k in dst:
            dst[k] = bool(val)


def _write_uploaded_file(work_dir: Path, b64_audio: str, filename: str) -> Optional[Path]:
    """Decode optional base64 uploaded audio (.wav/.mp3/.flac/.m4a) onto work_dir."""
    if not b64_audio:
        return None
    ext = Path(filename or "upload.wav").suffix.lower()
    safe_ext = ext if ext in (".wav", ".mp3", ".flac", ".m4a", ".ogg") else ".wav"
    dst = work_dir / f"uploaded_reference{safe_ext}"
    dst.write_bytes(base64.b64decode(b64_audio))
    return dst


def _weld_neural_repaint_stems(
    blueprint: SongBlueprintV4,
    old_stems: Dict[str, np.ndarray],
    new_stems: Dict[str, np.ndarray],
    target_track: str,
    b0: int,
    b1: int,
) -> Tuple[Dict[str, np.ndarray], Dict[str, Any]]:
    """Weld either ALL 8 tracks or a single track across [b0..b1] via VL-4 SurgicalBarEcoV4."""
    eco = SurgicalBarEcoV4(blueprint, min_seam_rcf=0.35)
    bar_n = blueprint.bar_duration_samples()
    s0, s1 = (b0 - 1) * bar_n, b1 * bar_n
    tracks_to_weld = list(TRACK_NAMES_V4) if (target_track == "ALL") else [target_track]
    cur = dict(old_stems)
    last_rec = None
    for trk in tracks_to_weld:
        n_avail = min(cur[trk].shape[0], new_stems[trk].shape[0])
        s1_safe = min(s1, n_avail)
        patch = new_stems[trk][s0:s1_safe]
        if patch.shape[0] < (s1 - s0):
            pad = np.zeros((s1 - s0 - patch.shape[0], 2), dtype=np.float64)
            patch = np.vstack([patch, pad])
        cur, last_rec = eco.apply_8track_bar_eco(cur, trk, b0, b1, patch)
    return cur, (last_rec.__dict__ if last_rec else {"committed": True})


def _find_ffmpeg_exe() -> Optional[str]:
    """Locate ffmpeg on PATH or ~/.local/bin/ffmpeg for zero-config example unpacking."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    alt = Path.home() / ".local" / "bin" / "ffmpeg"
    return str(alt) if alt.is_file() else None


def _unpack_bundled_example_song(work_dir: Path, stems_dir: Path) -> bool:
    """Unpack bundled real sung 'The Truth Just Has To Be True' 8-stem example on fresh studio boot."""
    ex_dir = Path(__file__).resolve().parent / "examples" / "the_truth_just_has_to_be_true"
    ff_exe = _find_ffmpeg_exe()
    if (not (ex_dir / "SongBlueprint_V4.yaml").is_file()) | (ff_exe is None):
        return False
    stems_dir.mkdir(parents=True, exist_ok=True)
    for mp3_p in sorted((ex_dir / "stems_48k").glob("*.mp3")):
        dst_wav = stems_dir / f"{mp3_p.stem}.wav"
        cmd = [str(ff_exe), "-nostdin", "-y", "-i", str(mp3_p), "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(dst_wav)]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    shutil.copyfile(ex_dir / "SongBlueprint_V4.yaml", work_dir / "SongBlueprint_V4.yaml")
    shutil.copyfile(ex_dir / "neural_receipt.json", work_dir / "neural_receipt.json")
    return (stems_dir / "07_lead_vocal.wav").is_file()


class StudioSessionV4:
    """Thread-safe stateful studio session enforcing strict Layer-2 / Layer-3 cache boundary."""

    def __init__(self, work_dir: Path, initial_max_bars: Optional[int] = 16) -> None:
        self.work_dir = Path(work_dir)
        self.stems_dir = self.work_dir / "stems_cache"
        self.preview_dir = self.work_dir / "preview_16bit"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.rev = 1
        self.snapshots: List[Dict[str, Any]] = []
        self.latest_telemetry: Dict[str, Any] = {}
        self.neural_receipt: Dict[str, Any] = {}
        self.is_neural_song: bool = False
        self.master_sha256: str = ""
        self.orig_master_sha256: str = ""
        self.stem_hashes: Dict[str, str] = {}
        self._boot_or_restore_session(initial_max_bars)

    def _restore_disk_session(self, saved_bp: Path) -> None:
        """Load cached 8 stems + blueprint + neural receipt from work_dir and bake initial master."""
        self.blueprint = SongBlueprintV4.from_yaml_text(saved_bp.read_text(encoding="utf-8"))
        self.stems, sr = load_cached_8stems_from_disk(self.stems_dir)
        self.blueprint.sample_rate = sr
        rec_p = self.work_dir / "neural_receipt.json"
        self.neural_receipt = json.loads(rec_p.read_text(encoding="utf-8")) if rec_p.is_file() else {}
        self.is_neural_song = bool(self.neural_receipt) | (self.work_dir / "neural_full_mix.wav").is_file()
        self._refresh_stem_files_and_rev()
        self._bake_current_master(is_initial=True, label="v1")

    def _boot_or_restore_session(self, initial_max_bars: Optional[int]) -> None:
        """Restore persisted neural song, or unpack bundled reference song on first studio boot."""
        saved_bp = self.work_dir / "SongBlueprint_V4.yaml"
        saved_voc = self.stems_dir / "07_lead_vocal.wav"
        if saved_bp.is_file() & saved_voc.is_file():
            self._restore_disk_session(saved_bp)
            return
        if (initial_max_bars is None) and _unpack_bundled_example_song(self.work_dir, self.stems_dir):
            self._restore_disk_session(saved_bp)
            return
        self.blueprint = compile_lyrics_to_blueprint_v4()
        if initial_max_bars:
            self._truncate_blueprint_bars(initial_max_bars)
        self.stems = synthesize_8track_band_stems(self.blueprint)
        self._refresh_stem_files_and_rev()
        self._bake_current_master(is_initial=True, label="v1")

    def _truncate_blueprint_bars(self, max_bars: int) -> None:
        """Clamp section list to max_bars for rapid session boot or unit testing."""
        kept = []
        for sec in self.blueprint.sections:
            if sec.start_bar > max_bars:
                break
            sec.end_bar = min(sec.end_bar, max_bars)
            kept.append(sec)
        self.blueprint.sections = kept

    def _refresh_stem_files_and_rev(self) -> None:
        """Flush 24-bit cached stems + 16-bit browser Web-Audio preview stems and bump ?rev=."""
        self.rev += 1
        self.stem_hashes = cache_8stems_to_disk(self.stems, self.stems_dir, self.blueprint.sample_rate)
        self.preview_dir.mkdir(parents=True, exist_ok=True)
        for name in TRACK_NAMES_V4:
            write_wav(self.preview_dir / f"{name.lower()}.wav", self.stems[name], sample_rate=self.blueprint.sample_rate, bits=16)

    def _bake_current_master(self, is_initial: bool = False, label: str = "") -> None:
        """Run 4-Chip 5950X FALCON console on cached Layer-2 stems (0 MiB GPU VRAM)."""
        console = FourChipFalconConsoleV4(sample_rate=self.blueprint.sample_rate)
        master, telem = console.render_4chip_master(self.stems, self.blueprint)
        telem["neural_generation"] = self.neural_receipt
        telem["is_neural_song"] = self.is_neural_song
        self.latest_telemetry = telem
        out_24 = self.work_dir / "master_latest_24bit.wav"
        out_16 = self.work_dir / "master_latest_preview16.wav"
        self.master_sha256 = write_wav(out_24, master, sample_rate=self.blueprint.sample_rate, bits=24)
        write_wav(out_16, master, sample_rate=self.blueprint.sample_rate, bits=16)
        if is_initial:
            self.orig_master_sha256 = write_wav(self.work_dir / "master_orig_preview16.wav", master, sample_rate=self.blueprint.sample_rate, bits=16)
        snap_id = label or f"v{len(self.snapshots) + 1}"
        self.snapshots.append({"id": snap_id, "blueprint_dict": self.blueprint.to_dict(), "master_sha256": self.master_sha256})
        self.blueprint.save(self.work_dir / "SongBlueprint_V4.yaml")

    def get_state_payload(self) -> Dict[str, Any]:
        """Return compact JSON UI state for :8740 / :8000 frontend."""
        return {
            "rev": self.rev,
            "is_neural_song": self.is_neural_song,
            "neural_receipt": self.neural_receipt,
            "genre_cards": GENRE_CARDS_V4,
            "tracks": list(TRACK_NAMES_V4),
            "blueprint": self.blueprint.to_dict(),
            "blueprint_yaml": self.blueprint.to_yaml(),
            "master_sha256": self.master_sha256,
            "orig_master_sha256": self.orig_master_sha256,
            "stem_hashes": self.stem_hashes,
            "telemetry": self.latest_telemetry,
            "snapshots": [s["id"] for s in self.snapshots],
            "active_snapshot": self.snapshots[-1]["id"] if self.snapshots else "v1",
        }

    def _compile_blueprint_from_params(self, params: Dict[str, Any]) -> None:
        """Compile Layer-0 SongBlueprintV4 from user lyrics, genre card, and 3D voice matrix."""
        self.blueprint = compile_lyrics_to_blueprint_v4(
            lyrics_text=str(params.get("lyrics", THE_TRUTH_DEFAULT_LYRICS)),
            style_prompt=str(params.get("style_prompt", self.blueprint.style_prompt)),
            title=str(params.get("title", "The Truth Just Has To Be True")),
            key_name=str(params.get("key_name", "F#m")),
            bpm=float(params.get("bpm", 78.0)),
            voice_timbre=str(params.get("voice_timbre", "Contralto")),
            add_chorus_reprise=bool(params.get("add_chorus_reprise", False)),
            genre_id=str(params.get("genre_id", "dark_americana_blues")),
            voice_ensemble=str(params.get("voice_ensemble", "")),
            voice_range=str(params.get("voice_range", "")),
            voice_character=str(params.get("voice_character", "")),
            vocal_language=str(params.get("vocal_language", "auto")),
        )
        max_b = params.get("max_bars")
        if max_b:
            self._truncate_blueprint_bars(int(max_b))

    def create_song(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Layer-0 compile + Layer-2 Neural GPU Song Generation (or CI synth) + Layer-3 FALCON bake."""
        self._compile_blueprint_from_params(params)
        b64_wav = str(params.get("guide_wav_base64", ""))
        up_name = str(params.get("guide_wav_name", "upload.wav"))
        use_neural = bool(params.get("use_neural", False))
        if use_neural:
            up_path = _write_uploaded_file(self.work_dir, b64_wav, up_name)
            self.stems, self.neural_receipt = generate_neural_8track_song(
                blueprint=self.blueprint,
                work_dir=self.work_dir,
                quality_mode=str(params.get("quality_mode", "sft")),
                hook_preview_only=bool(params.get("hook_preview_only", False)),
                uploaded_audio_path=up_path,
                upload_mode=str(params.get("upload_mode", "cover")),
                cover_strength=float(params.get("cover_strength", 0.65)),
                seed=int(params.get("seed", -1)),
            )
            self.is_neural_song = True
            (self.work_dir / "neural_receipt.json").write_text(json.dumps(self.neural_receipt, indent=2), encoding="utf-8")
        elif b64_wav:
            self.stems, sr = _rescue_single_wav_to_8tracks(base64.b64decode(b64_wav), self.work_dir)
            self.blueprint.sample_rate = sr
            self.is_neural_song = False
        else:
            self.stems = synthesize_8track_band_stems(self.blueprint)
            self.is_neural_song = False
        self.snapshots.clear()
        self._refresh_stem_files_and_rev()
        self._bake_current_master(is_initial=True, label="v1")
        return self.get_state_payload()

    def apply_mix_bake(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Update Layer-3 console parameters (or raw YAML) and re-bake 4-Chip Master in <= 8 s."""
        raw_yaml = str(params.get("blueprint_yaml", "")).strip()
        if raw_yaml:
            self.blueprint = SongBlueprintV4.from_yaml_text(raw_yaml)
        _update_dict_floats(self.blueprint.track_gains, params.get("track_gains"))
        _update_dict_floats(self.blueprint.track_pans, params.get("track_pans"))
        _update_dict_floats(self.blueprint.track_character, params.get("track_character"))
        _update_dict_floats(self.blueprint.aux_room_sends, params.get("aux_room_sends"))
        _update_dict_floats(self.blueprint.macros, params.get("macros"))
        _update_dict_bools(self.blueprint.track_mutes, params.get("track_mutes"))
        _update_dict_bools(self.blueprint.track_solos, params.get("track_solos"))
        self.blueprint.save(self.work_dir / "SongBlueprint_V4.yaml")
        self._bake_current_master(is_initial=False)
        return self.get_state_payload()

    def apply_timeline_bar_eco(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Execute visual timeline VL-4 Bar-ECO (via ACE-Step 1.5 Neural Repaint when active)."""
        track = str(params.get("target_track", "ALL")).upper()
        b0 = max(1, int(params.get("start_bar", 1)))
        b1 = min(self.blueprint.total_bars(), max(b0, int(params.get("end_bar", b0 + 3))))
        vibe = str(params.get("vibe_prompt", ""))
        use_neural_repaint = bool(params.get("use_neural", self.is_neural_song)) & (self.work_dir / "neural_full_mix.wav").is_file()
        if use_neural_repaint:
            new_stems, rep_meta = repaint_neural_window_to_8stems(self.blueprint, self.work_dir, b0, b1, vibe)
            self.stems, rec_dict = _weld_neural_repaint_stems(self.blueprint, self.stems, new_stems, track, b0, b1)
            rec_dict["neural_repaint"] = rep_meta
        else:
            eff_track = "LEAD_GTR" if (track == "ALL") else track
            bar_n = self.blueprint.bar_duration_samples()
            seg = self.stems[eff_track][(b0 - 1) * bar_n : b1 * bar_n]
            eco = SurgicalBarEcoV4(self.blueprint, min_seam_rcf=0.65)
            self.stems, rec = eco.apply_8track_bar_eco(self.stems, eff_track, b0, b1, _shape_patch_by_vibe(seg, vibe))
            rec_dict = rec.__dict__
        self._refresh_stem_files_and_rev()
        self._bake_current_master(is_initial=False)
        payload = self.get_state_payload()
        payload["bar_eco_receipt"] = rec_dict
        return payload

    def resolve_amber_section(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Clear AMBER_REVIEW flag on a section after 1-click user approval."""
        sec_idx = int(params.get("section_index", 0))
        if 0 <= sec_idx < len(self.blueprint.sections):
            self.blueprint.sections[sec_idx].amber_review = False
        return self.get_state_payload()

    def restore_snapshot(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Restore a saved mix snapshot (v1, v2, ...) or step back via 1-click Undo."""
        target_id = str(params.get("snapshot_id", ""))
        if (not target_id) & (len(self.snapshots) >= 2):
            self.snapshots.pop()
            chosen = self.snapshots[-1]
        else:
            matches = [s for s in self.snapshots if s["id"] == target_id]
            chosen = matches[-1] if matches else self.snapshots[-1]
        self.blueprint = SongBlueprintV4.from_dict(chosen["blueprint_dict"])
        self._bake_current_master(is_initial=False)
        return self.get_state_payload()

    def build_stems_zip_bytes(self) -> bytes:
        """Bundle all 8 24-bit pre-room stems + SongBlueprint_V4.yaml into in-memory ZIP."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
            for wav_p in sorted(self.stems_dir.glob("*.wav")):
                zf.write(wav_p, arcname=wav_p.name)
            bp_p = self.work_dir / "SongBlueprint_V4.yaml"
            if bp_p.is_file():
                zf.write(bp_p, arcname="SongBlueprint_V4.yaml")
        return buf.getvalue()


def _serve_preview_stem(session: StudioSessionV4, clean_path: str) -> Tuple[int, str, bytes]:
    """Serve 16-bit preview stem WAV for Web Audio API 0 ms live fader deck."""
    t_name = clean_path.split("/api/v4/preview_stem/")[-1].strip("/").lower()
    p = session.preview_dir / f"{t_name}.wav"
    if p.is_file():
        return 200, "audio/wav", p.read_bytes()
    return 404, "text/plain", b"stem not found"


def _route_get_bytes(session: StudioSessionV4, clean_path: str, html_bytes: bytes) -> Tuple[int, str, bytes]:
    """Resolve HTTP GET route to (status, content_type, body_bytes)."""
    wav_routes = {
        "/api/v4/master.wav": session.work_dir / "master_latest_24bit.wav",
        "/api/v4/master_preview.wav": session.work_dir / "master_latest_preview16.wav",
        "/api/v4/master_orig_preview.wav": session.work_dir / "master_orig_preview16.wav",
    }
    if clean_path in wav_routes:
        return 200, "audio/wav", wav_routes[clean_path].read_bytes()
    if clean_path == "/api/v4/state":
        return 200, "application/json", json.dumps(session.get_state_payload()).encode("utf-8")
    if clean_path == "/api/v4/stems.zip":
        return 200, "application/zip", session.build_stems_zip_bytes()
    if clean_path.startswith("/api/v4/preview_stem/"):
        return _serve_preview_stem(session, clean_path)
    return 200, "text/html; charset=utf-8", html_bytes


def _route_post_json(session: StudioSessionV4, clean_path: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """Dispatch HTTP POST JSON request onto StudioSessionV4."""
    handlers = {
        "/api/v4/create": session.create_song,
        "/api/v4/bake": session.apply_mix_bake,
        "/api/v4/bar_eco": session.apply_timeline_bar_eco,
        "/api/v4/amber_resolve": session.resolve_amber_section,
        "/api/v4/snapshot_restore": session.restore_snapshot,
    }
    fn = handlers.get(clean_path, session.apply_mix_bake)
    with session.lock:
        return fn(body)


def _parse_range_bounds(spec: str, total: int) -> Tuple[int, int]:
    """Parse HTTP bytes=start-end bounds clamped to [0, total - 1]."""
    parts = spec.split(",")[0].split("-")
    s_raw = parts[0].strip()
    e_raw = parts[1].strip() if len(parts) > 1 else ""
    start = max(0, min(int(s_raw) if s_raw else 0, total - 1))
    end = max(start, min(int(e_raw) if e_raw else (total - 1), total - 1))
    return start, end


def _prepare_get_response(
    session: StudioSessionV4,
    clean_p: str,
    html_bytes: bytes,
    range_hdr: str,
) -> Tuple[int, str, bytes, str]:
    """Resolve GET payload and apply HTTP 206 byte-range slicing for audio/wav streams."""
    code, ctype, data = _route_get_bytes(session, clean_p, html_bytes)
    is_wav_range = (code == 200) & (ctype == "audio/wav") & range_hdr.startswith("bytes=")
    if (not is_wav_range) | (len(data) == 0):
        return code, ctype, data, ""
    start, end = _parse_range_bounds(range_hdr[6:], len(data))
    return 206, ctype, data[start : end + 1], f"bytes {start}-{end}/{len(data)}"


def _safe_write_http_response(
    handler: BaseHTTPRequestHandler,
    code: int,
    ctype: str,
    data: bytes,
    crange: str = "",
) -> None:
    """Send HTTP headers + body while silencing harmless browser <audio> stream cancellations."""
    try:
        handler.send_response(code)
        handler.send_header("Content-Type", ctype)
        handler.send_header("Accept-Ranges", "bytes")
        if crange:
            handler.send_header("Content-Range", crange)
        handler.send_header("Cache-Control", "no-store, max-age=0")
        handler.send_header("Connection", "close")
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
        return None


def make_studio_v4_handler(session: StudioSessionV4):
    """Construct bound HTTP handler with HTTP 206 Range streaming and client-abort silencing."""
    html_bytes = (Path(__file__).resolve().parent / "assets" / "console_v4.html").read_bytes()

    class StudioV4Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            return None

        def do_GET(self) -> None:
            rng = str(self.headers.get("Range", ""))
            code, ctype, chunk, cr = _prepare_get_response(session, urlparse(self.path).path, html_bytes, rng)
            _safe_write_http_response(self, code, ctype, chunk, cr)

        def do_POST(self) -> None:
            clean_p = urlparse(self.path).path
            n_len = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(n_len).decode("utf-8") if n_len > 0 else "{}"
            res = _route_post_json(session, clean_p, json.loads(raw))
            _safe_write_http_response(self, 200, "application/json", json.dumps(res).encode("utf-8"))

    return StudioV4Handler


class _ReusableThreadingServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def _resolve_default_studio_dir(work_dir: Optional[Path]) -> Path:
    """Resolve user-neutral persistent studio work directory so real neural songs survive restarts."""
    if work_dir is not None:
        return Path(work_dir)
    env_dir = os.environ.get("VMAX_AUDIO_STUDIO_DIR", "")
    if env_dir:
        return Path(env_dir)
    persistent = Path.home() / "vmax_workspace" / "studio_v4_live"
    if persistent.parent.is_dir():
        return persistent
    return Path(tempfile.mkdtemp(prefix="falcon_audio_v4_"))


def serve_studio_v4(
    host: str = "0.0.0.0",
    port: int = 8740,
    work_dir: Optional[Path] = None,
) -> None:
    """Launch PQMS FALCON Audio V4.0 3-Level Neural Studio Deck at http://host:port."""
    wdir = _resolve_default_studio_dir(work_dir)
    session = StudioSessionV4(wdir, initial_max_bars=None)
    srv = _ReusableThreadingServer((host, int(port)), make_studio_v4_handler(session))
    print(f"[FALCON-AUDIO-V4] Neural 4-Chip / 8-Track Studio Deck active at http://{host}:{port} (dir={wdir})")
    srv.serve_forever()

