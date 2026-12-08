
from __future__ import annotations

from app.audio.voices import DEFAULT_PROFILES
from app.audio.tts import detect_language, clean_for_speech


def test_voice_profiles_have_distinct_pitches():
    pitches = [p["pitch"] for p in DEFAULT_PROFILES.values()]
    assert len(set(pitches)) == len(pitches)


def test_detect_language():
    assert detect_language("\u0645\u0631\u062d\u0628\u0627 \u0643\u064a\u0641 \u0627\u0644\u062d\u0627\u0644") == "ar"
    assert detect_language("hello world") == "en"


def test_clean_for_speech_removes_markup():
    text = "\u062a\u0645. **\u0627\u0644\u062a\u062d\u0642\u064a\u0642:** \u062a\u0645 \u0627\u0644\u0627\u062e\u062a\u0628\u0627\u0631. https://x.test"
    cleaned = clean_for_speech(text)
    assert "http" not in cleaned
    assert "\u0627\u0644\u062a\u062d\u0642\u064a\u0642" not in cleaned
    assert "\u062a\u0645" in cleaned
