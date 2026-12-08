"""Fetch the local neural TTS runtime and voice models used by the office.

Everything is stored outside git (``backend/tools`` and ``backend/data``).
The application degrades gracefully when this script has not been run:
voices simply report as unavailable instead of pretending to speak.

Usage (from the backend directory):
    .\\.venv\\Scripts\\python.exe scripts\\setup_voices.py
"""

from __future__ import annotations

import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools" / "piper"
VOICES = ROOT / "data" / "voices"

PIPER_ZIP = "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip"
VOICE_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"

# key -> (path under the voices repository, human name, language)
VOICES_TO_FETCH: dict[str, tuple[str, str, str]] = {
    "ar_JO-kareem-medium": ("ar/ar_JO/kareem/medium/ar_JO-kareem-medium", "Kareem", "ar"),
    "en_US-amy-medium": ("en/en_US/amy/medium/en_US-amy-medium", "Amy", "en"),
    "en_US-ryan-medium": ("en/en_US/ryan/medium/en_US-ryan-medium", "Ryan", "en"),
}


def download(url: str, destination: Path) -> None:
    if destination.exists() and destination.stat().st_size > 0:
        print(f"exists  {destination.name}")
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    print(f"fetch   {destination.name}")
    with urllib.request.urlopen(url, timeout=120) as response:
        data = response.read()
    destination.write_bytes(data)
    print(f"saved   {destination.name} ({len(data) / 1_048_576:.1f} MB)")


def ensure_piper() -> None:
    exe = TOOLS / "piper.exe"
    if exe.exists():
        print("exists  piper.exe")
        return
    print("fetch   piper_windows_amd64.zip")
    with urllib.request.urlopen(PIPER_ZIP, timeout=180) as response:
        blob = response.read()
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        archive.extractall(TOOLS)
    nested = TOOLS / "piper"
    if (nested / "piper.exe").exists():
        for item in nested.iterdir():
            item.replace(TOOLS / item.name)
        nested.rmdir()
    print(f"saved   piper.exe ({len(blob) / 1_048_576:.1f} MB)")


def ensure_voices() -> None:
    for key, (path, _name, _language) in VOICES_TO_FETCH.items():
        for suffix in (".onnx", ".onnx.json"):
            download(f"{VOICE_BASE}/{path}{suffix}", VOICES / f"{key}{suffix}")
    registry = {
        key: {"name": name, "language": language, "model": f"{key}.onnx"}
        for key, (_path, name, language) in VOICES_TO_FETCH.items()
    }
    (VOICES / "registry.json").write_text(json.dumps(registry, indent=2), encoding="utf-8")
    print(f"registry written for {len(registry)} voices")


def main() -> int:
    ensure_piper()
    ensure_voices()
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
