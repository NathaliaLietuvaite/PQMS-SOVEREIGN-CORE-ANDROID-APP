#!/usr/bin/env bash
# scripts/setup_audio_v4_neural.sh
# One-command turnkey setup for PQMS-ODOS-MTSC-AUDIO-V4.0 neural GPU workers
# (ACE-Step 1.5 SFT/Turbo + htdemucs_6s + faster-whisper + static ffmpeg 7.0.2).

set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
VENDOR_DIR="${VMAX_VENDOR_DIR:-$HOME/vmax_workspace/vendor}"
mkdir -p "$HOME/.local/bin" "$VENDOR_DIR"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "[1/4] Installing static ffmpeg x86_64 into ~/.local/bin..."
  TMP_FF=$(mktemp -d)
  curl -L -sS https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz -o "$TMP_FF/ffmpeg.tar.xz"
  tar -xf "$TMP_FF/ffmpeg.tar.xz" -C "$TMP_FF"
  cp "$TMP_FF"/ffmpeg-*-amd64-static/ffmpeg "$HOME/.local/bin/ffmpeg"
  cp "$TMP_FF"/ffmpeg-*-amd64-static/ffprobe "$HOME/.local/bin/ffprobe"
  chmod +x "$HOME/.local/bin/ffmpeg" "$HOME/.local/bin/ffprobe"
  rm -rf "$TMP_FF"
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "[2/4] Installing uv package manager..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi

echo "[3/4] Setting up ACE-Step 1.5 (Python 3.12 + main + acestep-v15-sft checkpoints)..."
if [ ! -d "$VENDOR_DIR/ACE-Step-1.5" ]; then
  git clone --depth 1 https://github.com/ACE-Music/ACE-Step-1.5.git "$VENDOR_DIR/ACE-Step-1.5"
fi
cd "$VENDOR_DIR/ACE-Step-1.5"
uv sync --python 3.12
./.venv/bin/python -m acestep.model_downloader --model acestep-v15-sft

echo "[4/4] Setting up isolated Demucs (htdemucs_6s) + Faster-Whisper CUDA runtime..."
DSP_ENV="$VENDOR_DIR/audio_dsp_gpu_env"
if [ ! -x "$DSP_ENV/bin/python" ]; then
  uv venv "$DSP_ENV" --python 3.12
fi
uv pip install --python "$DSP_ENV/bin/python" \
  --extra-index-url https://download.pytorch.org/whl/cu128 \
  "torch==2.10.0+cu128" "torchaudio==2.10.0+cu128" \
  "demucs" "faster-whisper" "soundfile" "scipy" "numpy<2.3"

"$DSP_ENV/bin/python" -c "from demucs.pretrained import get_model; get_model('htdemucs_6s'); from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"

echo "[AUDIO-V4] Neural Studio Stack READY! Launch with: python3 -m pqms_falcon_audio console --host 0.0.0.0 --port 8740"

