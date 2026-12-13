#!/usr/bin/env bash
# One-time setup: download the Hindi- and Telugu-trained Whisper models and convert them for
# faster-whisper. Models already there are skipped.
#   tools/fetch-models.sh            -> models/whisper-{hindi,telugu}-small-ct2  (~240 MB each)
#   tools/fetch-models.sh telugu     -> only that one
# The converter needs PyTorch + transformers (~1 GB), so it gets its own throwaway venv
# (models/.convert-venv); the server itself never needs them. Delete that folder afterwards
# if you want the space back.
set -euo pipefail
cd "$(dirname "$0")/.."

MISSING=()
for language in "${@:-hindi telugu}"; do
  for name in $language; do
    out=models/whisper-$name-small-ct2
    if [ -f "$out/model.bin" ]; then echo "already there: $out"; else MISSING+=("$name"); fi
  done
done
[ ${#MISSING[@]} -gt 0 ] || exit 0

VENV=models/.convert-venv
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install --quiet --upgrade pip
  "$VENV/bin/pip" install --quiet torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
  "$VENV/bin/pip" install --quiet transformers==5.24.1 ctranslate2==4.9.1 huggingface_hub==2.5.0
fi
for name in "${MISSING[@]}"; do
  "$VENV/bin/python" tools/convert_whisper.py "vasista22/whisper-$name-small" "models/whisper-$name-small-ct2"
done
