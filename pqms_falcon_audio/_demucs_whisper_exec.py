"""
pqms_falcon_audio/_demucs_whisper_exec.py

Isolated ephemeral GPU Stem-Splitter (htdemucs_6s) & Vocal Lyric Transcriber
(faster-whisper) for PQMS-ODOS-MTSC-AUDIO-V4.0.
Runs inside audio_dsp_gpu_env and exits immediately so CUDA VRAM returns to 0 MiB.

Every function strictly obeys OP02: McCabe CC <= 5, 0 semicolons, 0 tabs.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any, Dict, Tuple


def _ensure_48k_stereo_wav(input_audio: str, temp_wav: Path) -> Tuple[Any, int]:
    """Decode any audio file (.wav, .mp3, .flac, .m4a, .ogg) to 48 kHz stereo float32."""
    import soundfile as sf

    found = shutil.which("ffmpeg")
    ffmpeg_bin = found if found else str(Path.home() / ".local" / "bin" / "ffmpeg")
    cmd = [ffmpeg_bin, "-y", "-i", str(input_audio), "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", str(temp_wav)]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    pcm, sr = sf.read(str(temp_wav), always_2d=True, dtype="float32")
    return pcm, int(sr)


def _save_demucs_sources(
    sep_48k: Any,
    source_names: Any,
    n_target: int,
    sr: int,
    stems_dir: Path,
) -> Tuple[Dict[str, str], Any]:
    """Write 6 separated 48 kHz stereo stems as 24-bit WAVs and return paths + vocals array."""
    import soundfile as sf

    stems_dir.mkdir(parents=True, exist_ok=True)
    paths: Dict[str, str] = {}
    vocals_np = None
    for idx, name in enumerate(source_names):
        arr = sep_48k[idx, :, :n_target].T.numpy()
        out_p = stems_dir / f"demucs_{name}.wav"
        sf.write(str(out_p), arr, sr, subtype="PCM_24")
        paths[name] = str(out_p)
        if name == "vocals":
            vocals_np = arr
    return paths, vocals_np


def _run_htdemucs_6s_gpu(pcm_48k: Any, sr: int, stems_dir: Path) -> Tuple[Dict[str, str], Any, float]:
    """Split 48 kHz stereo mix into 6 discrete 48 kHz stereo WAV stems on CUDA via htdemucs_6s."""
    from demucs.apply import apply_model
    from demucs.pretrained import get_model
    import torch
    import torchaudio

    t0 = time.time()
    dev_map = {True: "cuda", False: "cpu"}
    device = dev_map[bool(torch.cuda.is_available())]
    model = get_model("htdemucs_6s").to(device).eval()
    wav_t = torch.from_numpy(pcm_48k.T).float()
    wav_44k = torchaudio.functional.resample(wav_t, sr, model.samplerate)
    ref = wav_44k.mean(0)
    mean, std = ref.mean(), ref.std() + 1.0e-8
    norm_in = ((wav_44k - mean) / std).unsqueeze(0).to(device)
    with torch.no_grad():
        sep_44k = apply_model(model, norm_in, shifts=1, split=True, overlap=0.25)[0].cpu() * std + mean
    sep_48k = torchaudio.functional.resample(sep_44k, model.samplerate, sr)
    paths, vocals_np = _save_demucs_sources(sep_48k, model.sources, pcm_48k.shape[0], sr, stems_dir)
    return paths, vocals_np, round(time.time() - t0, 3)


def _load_whisper_model(has_cuda: bool) -> Any:
    """Load faster-whisper small model on CUDA float16 or CPU int8."""
    from faster_whisper import WhisperModel

    if has_cuda:
        return WhisperModel("small", device="cuda", compute_type="float16")
    return WhisperModel("small", device="cpu", compute_type="int8")


def _run_whisper_direct_array(vocals_48k: Any, sr: int, lang_hint: str) -> Tuple[str, str, float]:
    """Transcribe isolated vocal stem via faster-whisper using direct 16 kHz float32 array."""
    import numpy as np
    import torch
    import torchaudio

    t0 = time.time()
    mono = torch.from_numpy(vocals_48k.mean(axis=1)).float()
    mono_16k = torchaudio.functional.resample(mono, sr, 16000).numpy().astype(np.float32)
    wm = _load_whisper_model(bool(torch.cuda.is_available()))
    valid_langs = {"en": "en", "de": "de", "es": "es", "fr": "fr", "it": "it"}
    segments, info = wm.transcribe(mono_16k, language=valid_langs.get(lang_hint), beam_size=3)
    parts = []
    for seg in segments:
        parts.append(seg.text.strip())
    transcript = " ".join(parts).strip()
    det_lang = getattr(info, "language", "en")
    return transcript, str(det_lang), round(time.time() - t0, 3)


def run_demucs_and_whisper(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Execute htdemucs_6s 6-stem separation and optional faster-whisper vocal audit."""
    work_dir = Path(payload["stems_dir"])
    work_dir.mkdir(parents=True, exist_ok=True)
    pcm_48k, sr = _ensure_48k_stereo_wav(str(payload["audio_path"]), work_dir / "_input_48k.wav")
    stem_paths, vocals_np, demucs_sec = _run_htdemucs_6s_gpu(pcm_48k, sr, work_dir)
    run_whisper = bool(payload.get("run_whisper", True))
    transcript, det_lang, whisper_sec = ("", "en", 0.0)
    if run_whisper & (vocals_np is not None):
        transcript, det_lang, whisper_sec = _run_whisper_direct_array(
            vocals_np,
            sr,
            str(payload.get("vocal_language", "en")),
        )
    return {
        "status": "DEMUCS_WHISPER_OK",
        "sample_rate": sr,
        "num_samples": int(pcm_48k.shape[0]),
        "duration_sec": round(float(pcm_48k.shape[0]) / float(sr), 3),
        "stem_paths": stem_paths,
        "demucs_sec": demucs_sec,
        "whisper_transcript": transcript,
        "detected_language": det_lang,
        "whisper_sec": whisper_sec,
        "ephemeral_exit_vram_reclaim": True,
    }


def main() -> int:
    """CLI entry point for isolated Demucs + Faster-Whisper GPU worker."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-json", required=True)
    ap.add_argument("--out-json", required=True)
    args = ap.parse_args()
    payload = json.loads(Path(args.in_json).read_text(encoding="utf-8"))
    receipt = run_demucs_and_whisper(payload)
    Path(args.out_json).write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

