"""
pqms_falcon_audio/_acestep_exec.py

Isolated ephemeral ACE-Step 1.5 GPU executor (PQMS-ODOS-MTSC-AUDIO-V4.0).
Invoked inside the dedicated ACE-Step Python 3.12 virtualenv via subprocess so
100% of CUDA VRAM returns to 0 MiB the instant audio generation/repaint/cover completes.

Every function strictly obeys OP02: McCabe CC <= 5, 0 semicolons, 0 tabs.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, Optional, Tuple


def _clear_proxy_env() -> None:
    """Strip proxy env vars that could interfere with local tokenizer/checkpoint loading."""
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        os.environ.pop(key, None)
    os.environ["TOKENIZERS_PARALLELISM"] = "false"


def _default_acestep_root() -> str:
    """Resolve user-neutral ACE-Step 1.5 root directory."""
    env_r = os.environ.get("VMAX_ACESTEP_ROOT", "")
    if env_r:
        return env_r
    return str(Path.home() / "vmax_workspace" / "vendor" / "ACE-Step-1.5")


def _convert_to_48k_wav(src_path: str, dst_path: Path) -> str:
    """Convert uploaded WAV/MP3/FLAC/M4A/OGG to clean 48 kHz stereo PCM WAV via ffmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    exe = ffmpeg_bin if ffmpeg_bin else str(Path.home() / ".local" / "bin" / "ffmpeg")
    cmd = [exe, "-y", "-i", str(src_path), "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", str(dst_path)]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    return str(dst_path)


def _select_dit_config(task_type: str, quality_mode: str) -> Tuple[str, int, float]:
    """Select ACE-Step 1.5 DiT checkpoint, diffusion steps, and CFG scale."""
    need_sft = (task_type in ("repaint", "cover")) | (quality_mode == "sft")
    if need_sft:
        return "acestep-v15-sft", 36, 7.0
    return "acestep-v15-turbo", 8, 1.0


def _init_handlers(ace_root: str, dit_name: str, need_lm: bool) -> Tuple[Any, Optional[Any]]:
    """Initialize AceStepHandler and optional 5Hz LLMHandler on CUDA with safe CPU offload."""
    from acestep.handler import AceStepHandler
    from acestep.llm_inference import LLMHandler

    dit = AceStepHandler()
    msg_d, ok_d = dit.initialize_service(
        project_root=ace_root,
        config_path=dit_name,
        device="cuda",
        offload_to_cpu=True,
    )
    if not ok_d:
        raise RuntimeError(f"ACE-Step DiT init failed: {msg_d}")
    if not need_lm:
        return dit, None
    llm = LLMHandler()
    msg_l, ok_l = llm.initialize(
        checkpoint_dir=os.path.join(ace_root, "checkpoints"),
        lm_model_path="acestep-5Hz-lm-1.7B",
        backend="pt",
        device="cuda",
        offload_to_cpu=True,
        dtype=None,
    )
    if not ok_l:
        raise RuntimeError(f"ACE-Step 5Hz LM init failed: {msg_l}")
    return dit, llm


def _build_gen_params(payload: Dict[str, Any], steps: int, cfg_scale: float, src_wav: Optional[str]) -> Any:
    """Construct ACE-Step 1.5 GenerationParams for text2music, cover, or repaint."""
    from acestep.inference import GenerationParams

    task = str(payload.get("task_type", "text2music"))
    use_lm = task == "text2music"
    bpm_raw = payload.get("bpm")
    bpm_int = None if bpm_raw is None else int(bpm_raw)
    key_val = str(payload.get("keyscale", ""))
    auto_meta = (bpm_int is None) | (key_val == "")
    dur_val = float(payload.get("duration", 180.0)) if use_lm else None
    return GenerationParams(
        task_type=task,
        thinking=use_lm,
        src_audio=src_wav,
        caption=str(payload.get("caption", "")),
        lyrics=str(payload.get("lyrics", "")),
        bpm=bpm_int,
        keyscale=key_val,
        timesignature=str(payload.get("timesignature", "4")),
        vocal_language=str(payload.get("vocal_language", "en")),
        duration=dur_val,
        inference_steps=steps,
        guidance_scale=cfg_scale,
        seed=int(payload.get("seed", -1)),
        repainting_start=float(payload.get("repainting_start", 0.0)),
        repainting_end=float(payload.get("repainting_end", -1.0)),
        audio_cover_strength=float(payload.get("audio_cover_strength", 0.65)),
        use_cot_caption=False,
        use_cot_metas=bool(use_lm & auto_meta),
        use_cot_language=False,
    )


def _prepare_src_and_syspath(payload: Dict[str, Any], out_wav: Path) -> Optional[str]:
    """Register ACE-Step root on sys.path and normalize optional source audio to 48 kHz WAV."""
    ace_root = str(payload.get("ace_root", _default_acestep_root()))
    if ace_root not in sys.path:
        sys.path.insert(0, ace_root)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    raw_src = payload.get("src_audio")
    if not raw_src:
        return None
    return _convert_to_48k_wav(str(raw_src), out_wav.parent / "_src_48k.wav")


def _build_gen_config(seed_i: int) -> Any:
    """Create ACE-Step GenerationConfig for single-track deterministic or random-seed WAV output."""
    from acestep.inference import GenerationConfig

    is_rand = seed_i < 0
    seed_list = None if is_rand else [seed_i]
    return GenerationConfig(batch_size=1, use_random_seed=is_rand, seeds=seed_list, audio_format="wav")


def _extract_resolved_bpm(gen_params: Dict[str, Any], payload: Dict[str, Any]) -> float:
    """Resolve effective BPM from CoT metadata, request BPM, or blueprint fallback."""
    for candidate in (gen_params.get("cot_bpm"), gen_params.get("bpm"), payload.get("fallback_bpm")):
        if candidate:
            return float(candidate)
    return 78.0


def run_acestep_job(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Execute full ACE-Step 1.5 text2music, cover, or repaint job and copy WAV to out_wav."""
    _clear_proxy_env()
    out_wav = Path(payload["out_wav"])
    clean_src = _prepare_src_and_syspath(payload, out_wav)
    from acestep.inference import generate_music

    t0 = time.time()
    ace_root = str(payload.get("ace_root", _default_acestep_root()))
    task = str(payload.get("task_type", "text2music"))
    dit_name, steps, cfg_scale = _select_dit_config(task, str(payload.get("quality_mode", "sft")))
    dit, llm = _init_handlers(ace_root, dit_name, need_lm=(task == "text2music"))
    t_init = time.time() - t0
    t1 = time.time()
    params = _build_gen_params(payload, steps, cfg_scale, clean_src)
    gcfg = _build_gen_config(int(payload.get("seed", -1)))
    res = generate_music(dit, llm, params=params, config=gcfg, save_dir=str(out_wav.parent))
    if not res.success:
        raise RuntimeError(f"ACE-Step generation failed: {res.status_message}")
    audio0 = res.audios[0]
    shutil.copyfile(str(audio0["path"]), str(out_wav))
    gen_p = audio0.get("params", {})
    key_used = gen_p.get("cot_keyscale")
    return {
        "status": "ACESTEP_OK",
        "task_type": task,
        "dit_model": dit_name,
        "out_wav": str(out_wav),
        "sample_rate": int(audio0.get("sample_rate", 48000)),
        "init_sec": round(t_init, 3),
        "gen_sec": round(time.time() - t1, 3),
        "resolved_bpm": _extract_resolved_bpm(gen_p, payload),
        "resolved_keyscale": str(key_used if key_used else gen_p.get("keyscale", "")),
        "ephemeral_exit_vram_reclaim": True,
    }


def main() -> int:
    """CLI entry point for isolated ACE-Step 1.5 Python 3.12 process."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-json", required=True)
    ap.add_argument("--out-json", required=True)
    args = ap.parse_args()
    payload = json.loads(Path(args.in_json).read_text(encoding="utf-8"))
    receipt = run_acestep_job(payload)
    Path(args.out_json).write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

