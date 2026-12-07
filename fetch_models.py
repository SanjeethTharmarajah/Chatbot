"""Downloads the models that build.bat bundles into the EXE.

Layout produced (matches what voice_assistant.py looks for):
  whisper_model/                      -> model.bin, config.json, tokenizer, ...
  kokoro_cache/models--hexgrad--Kokoro-82M/snapshots/<hash>/...
"""
from pathlib import Path
import sys
from huggingface_hub import snapshot_download

WHISPER_REPO = "Systran/faster-whisper-small.en"   # try ...-base.en for smaller/faster
KOKORO_REPO = "hexgrad/Kokoro-82M"
KOKORO_VOICE = "af_sky"                            # must match TTS_VOICE in the script

root = Path(__file__).resolve().parent
whisper_dir = root / "whisper_model"
kokoro_cache = root / "kokoro_cache"

if not (whisper_dir / "model.bin").is_file():
    print("Downloading Whisper:", WHISPER_REPO)
    snapshot_download(WHISPER_REPO, local_dir=str(whisper_dir))
else:
    print("Whisper model already present.")

print("Downloading Kokoro:", KOKORO_REPO)
snapshot_download(
    KOKORO_REPO,
    cache_dir=str(kokoro_cache),
    allow_patterns=["config.json", "kokoro-v1_0.pth", f"voices/{KOKORO_VOICE}.pt"],
)

if not (whisper_dir / "model.bin").is_file():
    sys.exit("Whisper model.bin missing after download")
if not list(kokoro_cache.glob("models--hexgrad--Kokoro-82M/snapshots/*/kokoro-v1_0.pth")):
    sys.exit("Kokoro weights missing after download")
print("Models ready.")
