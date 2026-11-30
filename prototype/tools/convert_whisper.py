"""Download a Hugging Face Whisper fine-tune and convert it for faster-whisper (int8, CPU).

  python tools/convert_whisper.py vasista22/whisper-hindi-small models/whisper-hindi-small-ct2

Run through tools/fetch-models.sh, which sets up the converter's own Python packages.
"""
import sys
from pathlib import Path

from ctranslate2.converters import TransformersConverter
from huggingface_hub import snapshot_download
from transformers import WhisperTokenizerFast

repo, out = sys.argv[1], Path(sys.argv[2])
src = Path(snapshot_download(repo, allow_patterns=["*.json", "*.txt", "pytorch_model.bin"]))
WhisperTokenizerFast.from_pretrained(src).save_pretrained(src)      # faster-whisper needs tokenizer.json
TransformersConverter(str(src), copy_files=["tokenizer.json", "preprocessor_config.json"]).convert(
    str(out), quantization="int8", force=True)
size = sum(f.stat().st_size for f in out.iterdir()) // 2**20
print(f"converted {repo} -> {out} ({size} MB)")
