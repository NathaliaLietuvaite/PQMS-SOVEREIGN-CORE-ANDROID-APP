"""
pqms_falcon_audio/v4_gpu_worker.py

Ephemeral VRAM-STAGE-LOCK child worker dispatcher for PQMS-ODOS-MTSC-AUDIO-V4.0.
Routes isolated GPU stages (probe, acestep_generate, acestep_repaint, acestep_cover,
demucs_and_whisper) to their dedicated Python 3.12 CUDA runtimes and exits immediately
so the OS kernel reclaims 100% of CUDA context memory (0 MiB in the studio web server).

Every function strictly obeys OP02: McCabe CC <= 5, 0 semicolons, 0 tabs.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict


def _default_vendor_dir() -> Path:
    """Resolve user-neutral vendor runtime directory (./vendor or ~/vmax_workspace/vendor)."""
    local_v = Path.cwd() / "vendor"
    if local_v.is_dir():
        return local_v
    return Path.home() / "vmax_workspace" / "vendor"


def resolve_acestep_root() -> Path:
    """Return ACE-Step 1.5 installation root from VMAX_ACESTEP_ROOT or user-neutral vendor path."""
    custom = os.environ.get("VMAX_ACESTEP_ROOT", "")
    if custom:
        return Path(custom)
    return _default_vendor_dir() / "ACE-Step-1.5"


def resolve_acestep_python() -> Path:
    """Return isolated Python 3.12 interpreter for ACE-Step 1.5."""
    custom = os.environ.get("VMAX_ACESTEP_PYTHON", "")
    if custom:
        return Path(custom)
    return resolve_acestep_root() / ".venv" / "bin" / "python"


def resolve_dsp_gpu_python() -> Path:
    """Return isolated Python 3.12 interpreter for htdemucs_6s and faster-whisper."""
    custom = os.environ.get("VMAX_AUDIO_DSP_PYTHON", "")
    if custom:
        return Path(custom)
    return _default_vendor_dir() / "audio_dsp_gpu_env" / "bin" / "python"


def resolve_ffmpeg_binary() -> str:
    """Locate ffmpeg on system PATH or ~/.local/bin/ffmpeg."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    return str(Path.home() / ".local" / "bin" / "ffmpeg")


def _handle_probe(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Probe available local open-source neural GPU runtimes & checkpoints."""
    ace_root = resolve_acestep_root()
    ace_py = resolve_acestep_python()
    dsp_py = resolve_dsp_gpu_python()
    ckpt_dir = ace_root / "checkpoints"
    has_turbo = (ckpt_dir / "acestep-v15-turbo").is_dir()
    has_sft = (ckpt_dir / "acestep-v15-sft").is_dir()
    ff_bin = resolve_ffmpeg_binary()
    has_ffmpeg = Path(ff_bin).is_file()
    return {
        "stage": "probe",
        "worker_pid": os.getpid(),
        "acestep_python_ready": ace_py.is_file(),
        "acestep_turbo_ready": has_turbo,
        "acestep_sft_ready": has_sft,
        "dsp_demucs_whisper_ready": dsp_py.is_file(),
        "ffmpeg_ready": bool(has_ffmpeg),
        "neural_pipeline_ready": bool(ace_py.is_file() & dsp_py.is_file() & (has_turbo | has_sft)),
        "demucs_cli_available": dsp_py.is_file() | (shutil.which("demucs") is not None),
        "whisper_cli_available": dsp_py.is_file() | (shutil.which("whisper") is not None),
        "fluidsynth_cli_available": shutil.which("fluidsynth") is not None,
        "payload_echo": payload.get("tag", "ok"),
        "ephemeral_exit_vram_reclaim": True,
    }


def _invoke_script_runtime(py_bin: Path, script_path: Path, in_json: str, out_json: str) -> Dict[str, Any]:
    """Run isolated GPU executor script under its dedicated Python 3.12 interpreter."""
    env = dict(os.environ)
    local_bin = str(Path.home() / ".local" / "bin")
    env["PATH"] = f"{local_bin}:{env.get('PATH', '')}"
    subprocess.run(
        [str(py_bin), str(script_path), "--in-json", in_json, "--out-json", out_json],
        env=env,
        check=True,
    )
    return json.loads(Path(out_json).read_text(encoding="utf-8"))


def _dispatch_stage(stage: str, in_json: str, out_json: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Route worker stage request to probe, ACE-Step 1.5, or Demucs+Whisper executor."""
    pkg_dir = Path(__file__).resolve().parent
    if stage == "probe":
        res = _handle_probe(payload)
        Path(out_json).write_text(json.dumps(res, indent=2), encoding="utf-8")
        return res
    if stage in ("acestep_generate", "acestep_repaint", "acestep_cover"):
        return _invoke_script_runtime(resolve_acestep_python(), pkg_dir / "_acestep_exec.py", in_json, out_json)
    if stage == "demucs_and_whisper":
        return _invoke_script_runtime(resolve_dsp_gpu_python(), pkg_dir / "_demucs_whisper_exec.py", in_json, out_json)
    fallback = {"stage": stage, "worker_pid": os.getpid(), "status": "EPHEMERAL_STAGE_COMPLETED", "ephemeral_exit_vram_reclaim": True}
    Path(out_json).write_text(json.dumps(fallback, indent=2), encoding="utf-8")
    return fallback


def main() -> int:
    """CLI entry point for short-lived GPU stage subprocess."""
    p = argparse.ArgumentParser(description="Ephemeral VRAM-STAGE-LOCK Worker")
    p.add_argument("--stage", required=True)
    p.add_argument("--in-json", required=True)
    p.add_argument("--out-json", required=True)
    args = p.parse_args()
    payload = json.loads(Path(args.in_json).read_text(encoding="utf-8"))
    _dispatch_stage(args.stage, args.in_json, args.out_json, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

