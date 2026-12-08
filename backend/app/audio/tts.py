"""Local text-to-speech.

The office speaks through a local neural model (Piper) running in a dedicated
Python runtime (``.piper-venv``). No cloud calls, no API keys. If the runtime
or voice models have not been provisioned the service reports itself as
unavailable and callers stay silent; it never fabricates audio.

Two transformations make one base model serve several distinct people:

* ``rate`` is applied through Piper's own length scale (duration only).
* ``pitch`` resamples the finished clip by ``2 ** (semitones / 12)``. Piper is
  pre-slowed by the same factor so the final speaking speed is unchanged and
  only the timbre moves.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import subprocess
import sys
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.audio.voices import VOICES_DIR, VoiceIdentityManager, load_registry

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = ROOT / "data" / "audio"
PIPER_PYTHON = ROOT / ".piper-venv" / "Scripts" / "python.exe"
LEGACY_PIPER = ROOT / "tools" / "piper" / "piper.exe"
MAX_TEXT = 420

ARABIC_RANGE = re.compile(r"[\u0600-\u06FF]")
ARABIC_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
MARKUP = re.compile(r"[*_#`>\[\]{}]|https?://\S+")


def detect_language(text: str) -> str:
    return "ar" if len(ARABIC_RANGE.findall(text)) >= 2 else "en"


def normalize_arabic_for_tts(text: str) -> str:
    # Piper/espeakbridge can crash on some Arabic forms; normalization keeps
    # meaning while removing characters that commonly trigger the bug.
    value = ARABIC_DIACRITICS.sub("", text)
    value = value.replace("\u0623", "\u0627").replace("\u0625", "\u0627").replace("\u0622", "\u0627")
    value = value.replace("\u0649", "\u064a").replace("\u0629", "\u0647")
    value = re.sub(r"\s+", " ", value).strip()
    return value


def clean_for_speech(text: str) -> str:
    """Turn a chat message into something worth reading aloud."""
    value = MARKUP.sub(" ", text or "")
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"\u0627\u0644\u062a\u062d\u0642\u064a\u0642\s*:[^\n.]*\.?", "", value).strip()
    value = value[:MAX_TEXT].strip()
    if detect_language(value) == "ar":
        value = normalize_arabic_for_tts(value)
    return value

@dataclass(slots=True)
class SpeechClip:
    filename: str
    duration: float
    provider: str
    language: str
    voice: str
    cached: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "url": f"/api/audio/clips/{self.filename}",
            "duration": round(self.duration, 3),
            "provider": self.provider,
            "language": self.language,
            "voice": self.voice,
            "cached": self.cached,
        }


def _wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        frames = handle.getnframes()
        rate = handle.getframerate() or 22050
        return frames / float(rate)


def _resample(path: Path, factor: float) -> None:
    """Linear-interpolation resample in place. Changes pitch and duration."""
    if abs(factor - 1.0) < 0.01:
        return
    with wave.open(str(path), "rb") as handle:
        params = handle.getparams()
        raw = handle.readframes(handle.getnframes())
    samples = array("h")
    samples.frombytes(raw)
    if sys.byteorder == "big":
        samples.byteswap()
    channels = max(1, params.nchannels)
    total_frames = len(samples) // channels
    if total_frames < 2:
        return
    new_frames = max(1, int(total_frames / factor))
    out = array("h")
    for index in range(new_frames):
        position = index * factor
        base = min(int(position), total_frames - 1)
        nxt = min(base + 1, total_frames - 1)
        frac = position - base
        for channel in range(channels):
            a = samples[base * channels + channel]
            b = samples[nxt * channels + channel]
            out.append(int(a + (b - a) * frac))
    if sys.byteorder == "big":
        out.byteswap()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(params.nchannels)
        handle.setsampwidth(params.sampwidth)
        handle.setframerate(params.framerate)
        handle.writeframes(out.tobytes())


class TTSService:
    def __init__(self, voices: VoiceIdentityManager | None = None) -> None:
        self.voices = voices or VoiceIdentityManager()
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ status
    def status(self) -> dict[str, Any]:
        registry = load_registry()
        installed = self._installed_voices(registry)
        piper = PIPER_PYTHON.exists() and bool(installed)
        sapi = sys.platform == "win32"
        provider = "piper" if piper else ("sapi" if sapi else "none")
        reason = ""
        if not piper:
            if not PIPER_PYTHON.exists():
                reason = "بيئة piper المحلية غير مثبتة. أنشئ .piper-venv وثبّت piper-tts."
            elif not installed:
                reason = "لا توجد نماذج صوتية محلية. شغّل scripts/setup_voices.py"
            elif provider == "sapi":
                reason = "سيُستخدم صوت Windows المحلي للإنجليزية فقط."
        return {
            "available": piper or sapi,
            "high_quality": piper,
            "provider": provider,
            "reason": reason,
            "voices": installed,
            "cache_dir": str(CACHE_DIR),
        }

    def _installed_voices(self, registry: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for key, meta in registry.items():
            model = VOICES_DIR / str(meta.get("model") or f"{key}.onnx")
            config = VOICES_DIR / f"{key}.onnx.json"
            if model.exists() and config.exists():
                out.append(
                    {
                        "key": key,
                        "name": meta.get("name") or key,
                        "language": meta.get("language") or detect_language(key),
                    }
                )
        return sorted(out, key=lambda item: (item["language"], item["name"]))

    # --------------------------------------------------------------- synthesis
    async def speak(self, employee_id: str, text: str) -> SpeechClip:
        profile = self.voices.get_profile(employee_id)
        if not profile.get("enabled", True):
            raise ValueError("الصوت مكتوم لهذا الموظف.")
        cleaned = clean_for_speech(text)
        if not cleaned:
            raise ValueError("لا يوجد نص صالح للنطق.")
        language = detect_language(cleaned)
        voice_key = str(profile.get(f"voice_{language}") or profile.get("voice_en") or "")
        key = hashlib.sha1(
            f"{voice_key}|{profile['pitch']}|{profile['rate']}|{language}|{cleaned}".encode("utf-8")
        ).hexdigest()[:24]
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        target = CACHE_DIR / f"{key}.wav"
        if target.exists() and target.stat().st_size > 44:
            return SpeechClip(target.name, _wav_duration(target), "cache", language, voice_key, True)

        async with self._lock:
            if target.exists() and target.stat().st_size > 44:
                return SpeechClip(target.name, _wav_duration(target), "cache", language, voice_key, True)
            provider = await asyncio.to_thread(
                self._render, cleaned, voice_key, language, float(profile["pitch"]), float(profile["rate"]), target
            )
        if not target.exists() or target.stat().st_size <= 44:
            raise RuntimeError("تعذر توليد الصوت محليًا.")
        duration = _wav_duration(target)
        if duration < 0.15:
            target.unlink(missing_ok=True)
            raise RuntimeError("تعذر توليد صوت واضح لهذا النص.")
        return SpeechClip(target.name, duration, provider, language, voice_key, False)

    def _render(self, text: str, voice_key: str, language: str, pitch: float, rate: float, target: Path) -> str:
        registry = load_registry()
        model = VOICES_DIR / f"{voice_key}.onnx"
        if PIPER_PYTHON.exists() and voice_key in registry and model.exists():
            try:
                self._render_piper(text, model, pitch, rate, target)
                return "piper"
            except RuntimeError:
                # Some Arabic strings trigger an espeakbridge unicode bug in the
                # local runtime. Try another installed voice for the same language
                # before giving up; the frontend still keeps the text caption.
                alt = self._alternate_voice(voice_key, language, registry)
                if alt:
                    alt_model = VOICES_DIR / f"{alt}.onnx"
                    self._render_piper(text, alt_model, pitch, rate, target)
                    return "piper"
                raise
        if sys.platform == "win32" and language == "en":
            self._render_sapi(text, target)
            return "sapi"
        raise RuntimeError("لا يوجد محرك صوت محلي يدعم هذه اللغة. ثبّت النماذج عبر scripts/setup_voices.py")

    def _alternate_voice(self, voice_key: str, language: str, registry: dict[str, dict[str, Any]]) -> str | None:
        for key, meta in registry.items():
            if key == voice_key:
                continue
            if str(meta.get("language") or "") != language:
                continue
            model = VOICES_DIR / str(meta.get("model") or f"{key}.onnx")
            config = VOICES_DIR / f"{key}.onnx.json"
            if model.exists() and config.exists():
                return key
        return None

    def _render_piper(self, text: str, model: Path, pitch: float, rate: float, target: Path) -> None:
        factor = 2.0 ** (pitch / 12.0)
        length_scale = max(0.4, min(2.8, rate * factor))
        # Try whole text first; on failure (known espeakbridge unicode bug on some
        # Arabic strings) fall back to sentence chunks and concatenate.
        if self._piper_once(text, model, length_scale, target):
            _resample(target, factor)
            return
        chunks = [c.strip() for c in re.split(r"(?<=[\.\!\?\u061f\u060c])\s+", text) if c.strip()]
        if len(chunks) <= 1:
            chunks = [text[i:i+120].strip() for i in range(0, len(text), 120) if text[i:i+120].strip()]
        parts: list[Path] = []
        for idx, chunk in enumerate(chunks):
            part = target.with_suffix(f".{idx}.wav")
            if self._piper_once(chunk, model, length_scale, part):
                parts.append(part)
        if not parts:
            # final fallback: strip punctuation which sometimes triggers espeakbridge
            stripped = re.sub(r"[^\w\s\u0600-\u06FF]", " ", text)
            stripped = re.sub(r"\s+", " ", stripped).strip()
            if stripped and self._piper_once(stripped, model, length_scale, target):
                _resample(target, factor)
                return
            raise RuntimeError("فشل محرك الصوت المحلي في توليد الملف.")
        self._concat_wavs(parts, target)
        for part in parts:
            part.unlink(missing_ok=True)
        _resample(target, factor)

    def _piper_once(self, text: str, model: Path, length_scale: float, target: Path) -> bool:
        command = [
            str(PIPER_PYTHON),
            "-m",
            "piper",
            "-m",
            str(model),
            "-f",
            str(target),
            "--length-scale",
            f"{length_scale:.3f}",
        ]
        try:
            completed = subprocess.run(
                command,
                input=text.encode("utf-8"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(ROOT),
                timeout=120,
                check=False,
            )
        except Exception:
            return False
        if completed.returncode != 0 or not target.exists() or target.stat().st_size <= 44:
            logger.warning("Piper chunk failed: %s", completed.stderr.decode("utf-8", "replace")[-300:])
            target.unlink(missing_ok=True)
            return False
        return True

    def _concat_wavs(self, parts: list[Path], target: Path) -> None:
        if not parts:
            raise RuntimeError("لا يوجد صوت.")
        with wave.open(str(parts[0]), "rb") as first:
            params = first.getparams()
            frames = [first.readframes(first.getnframes())]
        for part in parts[1:]:
            with wave.open(str(part), "rb") as handle:
                if (handle.getnchannels(), handle.getsampwidth(), handle.getframerate()) != (
                    params.nchannels, params.sampwidth, params.framerate
                ):
                    continue
                frames.append(handle.readframes(handle.getnframes()))
        with wave.open(str(target), "wb") as out:
            out.setnchannels(params.nchannels)
            out.setsampwidth(params.sampwidth)
            out.setframerate(params.framerate)
            for frame in frames:
                out.writeframes(frame)

    def _render_sapi(self, text: str, target: Path) -> None:
        voice = "Microsoft Zira Desktop"
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            f"try {{ $s.SelectVoice('{voice}') }} catch {{}};"
            "$s.Rate = 0;"
            f"$s.SetOutputToWaveFile('{str(target).replace(chr(92), '/')}');"
            f"$s.Speak([IO.File]::ReadAllText('{str(target).replace(chr(92), '/')}.txt', [Text.Encoding]::UTF8));"
            "$s.Dispose();"
        )
        text_file = target.with_suffix(".wav.txt")
        text_file.write_text(text, encoding="utf-8")
        try:
            completed = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                timeout=60,
                check=False,
            )
            if completed.returncode != 0:
                raise RuntimeError("تعذر تشغيل صوت Windows المحلي.")
        finally:
            text_file.unlink(missing_ok=True)

    def clip_path(self, filename: str) -> Path | None:
        """Resolve a cached clip name safely (no traversal)."""
        if not re.fullmatch(r"[0-9a-f]{24}\.wav", filename or ""):
            return None
        path = CACHE_DIR / filename
        return path if path.exists() else None

    def list_clips(self, limit: int = 50) -> list[dict[str, Any]]:
        if not CACHE_DIR.exists():
            return []
        files = sorted(CACHE_DIR.glob("*.wav"), key=lambda item: item.stat().st_mtime, reverse=True)
        out: list[dict[str, Any]] = []
        for path in files[:limit]:
            try:
                out.append(
                    {"filename": path.name, "url": f"/api/audio/clips/{path.name}", "duration": round(_wav_duration(path), 3)}
                )
            except Exception:
                continue
        return out
