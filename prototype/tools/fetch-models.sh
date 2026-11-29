#!/usr/bin/env bash
# One-time setup: download the Hindi-trained Whisper model and convert it for faster-whisper.
#   tools/fetch-models.sh            -> models/whisper-hindi-small-ct2  (~240 MB)
# The converter needs PyTorch + transformers (~1 GB), so it gets its own throwaway venv
# (models/.convert-venv); the server itself never needs them. Delete that folder afterwards
# if you want the space back.
set -euo pipefail
cd "$(dirname "$0")/.."

OUT=models/whisper-hindi-small-ct2
if [ -f "$OUT/model.bin" ]; then
  echo "already there: $OUT"
  exit 0
fi

VENV=models/.convert-venv
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install --quiet --upgrade pip
  "$VENV/bin/pip" install --quiet torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
  "$VENV/bin/pip" install --quiet transformers==5.24.1 ctranslate2==4.9.1 huggingface_hub==2.5.0
fi
"$VENV/bin/python" tools/convert_whisper.py vasista22/whisper-hindi-small "$OUT"
