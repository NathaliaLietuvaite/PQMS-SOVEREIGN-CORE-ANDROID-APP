"""
pqms_falcon_audio/cli.py

Command-line interface (`python3 -m pqms_falcon_audio` / `falcon-audio`) for
PQMS-ODOS-MTSC-AUDIO-V3.0 & V4.0:
  - demo       : Run V3 4-stem 48 kHz / 24-bit WAV benchmark & emit SHA-256 report
  - demo-v4    : Run V4 8-track / 4-Chip production & Gold-Archive benchmark
  - mix        : Mix 4 input WAV stems through V3 VL-2 Vocal Sanctuary
  - eco        : Execute V3 VL-4 Surgical In-Place Bar-ECO on a specific stem bus
  - console    : Launch Studio Mixing Console (:8740 V4 3-Level Studio by default, or --v3 :8730)

Every function McCabe CC <= 5, 0 semicolons, 0 tabs.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import List, Optional

from pqms_falcon_audio.acog_arranger import SongBlueprint
from pqms_falcon_audio.crossover_sanctuary import FourBusCrossoverSanctuary
from pqms_falcon_audio.falcon_v7_hal import FalconV7VirtualHal
from pqms_falcon_audio.studio_synth_bench import run_full_audio_v3_benchmark
from pqms_falcon_audio.surgical_bar_eco import SurgicalBarEcoEngine
from pqms_falcon_audio.v4_benchmark import run_full_audio_v4_production
from pqms_falcon_audio.v4_web_studio import serve_studio_v4
from pqms_falcon_audio.wav_io import read_wav, write_wav
from pqms_falcon_audio.web_console import serve_studio_console


def _build_parser() -> argparse.ArgumentParser:
    """Construct CLI parser for falcon-audio V3 & V4."""
    p = argparse.ArgumentParser(prog="falcon-audio", description="PQMS FALCON Audio V4.0 4-Chip / 8-Track Studio Suite")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("demo", help="Run V3 48 kHz 24-bit 4-bus WAV benchmark")
    d.add_argument("--out-dir", default="/tmp/falcon_audio_v3_demo")
    d.add_argument("--repo-root", default="")

    d4 = sub.add_parser("demo-v4", help="Run V4 4-Chip / 8-Track F#m production & Gold export")
    d4.add_argument("--out-dir", default="", help="Defaults to VMAX_GOLD_ARCHIVE_DIR or ./artifacts/audio_v4_gold")
    d4.add_argument("--repo-root", default="")

    m = sub.add_parser("mix", help="Mix 4 WAV stems with V3 VL-2 Gram-Schmidt Vocal Sanctuary")
    m.add_argument("--blueprint", required=True)
    m.add_argument("--bass", required=True)
    m.add_argument("--mid", required=True)
    m.add_argument("--vocal", required=True)
    m.add_argument("--brass", required=True)
    m.add_argument("--out", required=True)

    e = sub.add_parser("eco", help="Apply V3 VL-4 Surgical In-Place Bar-ECO to one stem WAV")
    e.add_argument("--blueprint", required=True)
    e.add_argument("--bus", required=True, choices=["BASS", "MID", "VOCAL", "BRASS"])
    e.add_argument("--stem-wav", required=True)
    e.add_argument("--patch-wav", required=True)
    e.add_argument("--start-bar", type=int, required=True)
    e.add_argument("--end-bar", type=int, required=True)
    e.add_argument("--out", required=True)

    c = sub.add_parser("console", help="Launch Progressive-Disclosure Studio Mixing Console (:8740)")
    c.add_argument("--host", default="0.0.0.0")
    c.add_argument("--port", type=int, default=8740)
    c.add_argument("--v3", action="store_true", help="Launch legacy V3 4-bus console instead of V4 8-track studio")
    return p


def _cmd_mix(args: argparse.Namespace) -> int:
    """Execute V3 4-stem WAV Vocal Sanctuary mix."""
    bp = SongBlueprint.from_file(args.blueprint)
    stems = {
        "BASS": read_wav(args.bass)[0],
        "MID": read_wav(args.mid)[0],
        "VOCAL": read_wav(args.vocal)[0],
        "BRASS": read_wav(args.brass)[0],
    }
    hal = FalconV7VirtualHal()
    sanc = FourBusCrossoverSanctuary(sample_rate=bp.sample_rate)
    pcm, rec = sanc.mix_4stems_with_sanctuary(hal, stems, gains=bp.bus_gains)
    sha = write_wav(args.out, pcm, bp.sample_rate, bits=24)
    print(json.dumps({"out_wav": args.out, "sha256": sha, "sanctuary": rec.__dict__}, indent=2))
    return 0


def _cmd_eco(args: argparse.Namespace) -> int:
    """Execute V3 single-stem surgical bar patch."""
    bp = SongBlueprint.from_file(args.blueprint)
    stem_pcm, sr = read_wav(args.stem_wav)
    patch_pcm, _ = read_wav(args.patch_wav)
    mono_s = stem_pcm[:, 0] if stem_pcm.ndim == 2 else stem_pcm
    mono_p = patch_pcm[:, 0] if patch_pcm.ndim == 2 else patch_pcm
    stems = {k: mono_s for k in ["BASS", "MID", "VOCAL", "BRASS"]}
    hal = FalconV7VirtualHal()
    eco = SurgicalBarEcoEngine(bp)
    patched, rec = eco.apply_bar_eco(hal, stems, args.bus, args.start_bar, args.end_bar, mono_p)
    sha = write_wav(args.out, patched[args.bus], sr, bits=24)
    print(json.dumps({"out_wav": args.out, "sha256": sha, "eco_receipt": rec.__dict__}, indent=2))
    return 0


def _cmd_demo_dispatch(args: argparse.Namespace) -> int:
    """Run either V3 or V4 full benchmark depending on subcommand."""
    rroot = Path(args.repo_root) if args.repo_root else None
    if args.cmd == "demo":
        rep = run_full_audio_v3_benchmark(Path(args.out_dir), repo_root=rroot)
    else:
        odir = Path(args.out_dir) if args.out_dir else None
        rep = run_full_audio_v4_production(out_dir=odir, repo_root=rroot)
    print(json.dumps(rep, indent=2))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    """Entry point for falcon-audio CLI."""
    args = _build_parser().parse_args(argv)
    if args.cmd in ("demo", "demo-v4"):
        return _cmd_demo_dispatch(args)
    if args.cmd == "mix":
        return _cmd_mix(args)
    if args.cmd == "eco":
        return _cmd_eco(args)
    if args.v3:
        serve_studio_console(host=args.host, port=args.port)
    else:
        serve_studio_v4(host=args.host, port=args.port)
    return 0

