"""HTTP surface for the local voice system."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.audio.tts import TTSService
from app.audio.voices import VoiceIdentityManager
from app.services.company import company

router = APIRouter(prefix="/api/audio", tags=["audio"])

voices: VoiceIdentityManager = company.voices
tts: TTSService = company.tts


class SpeechRequest(BaseModel):
    employee_id: str = Field(min_length=1, max_length=40)
    text: str = Field(min_length=1, max_length=2000)


class VoiceProfileUpdate(BaseModel):
    voice_ar: str | None = None
    voice_en: str | None = None
    pitch: float | None = None
    rate: float | None = None
    style: str | None = None
    enabled: bool | None = None


@router.get("/status")
def audio_status() -> dict[str, Any]:
    return tts.status()


@router.get("/voices")
def list_voices() -> dict[str, Any]:
    status = tts.status()
    return {"voices": status["voices"], "provider": status["provider"]}


@router.get("/profiles")
def list_profiles() -> dict[str, Any]:
    voices.ensure_profiles()
    return {"profiles": voices.list_profiles()}


@router.put("/profiles/{employee_id}")
def update_profile(employee_id: str, body: VoiceProfileUpdate) -> dict[str, Any]:
    try:
        return voices.update_profile(employee_id, body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/speak")
async def speak(body: SpeechRequest) -> dict[str, Any]:
    try:
        clip = await tts.speak(body.employee_id, body.text)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    profile = voices.get_profile(body.employee_id)
    return {
        "employee_id": body.employee_id,
        "text": body.text[:400],
        "clip": clip.as_dict(),
        "pitch": profile["pitch"],
        "rate": profile["rate"],
    }


@router.get("/clips/{filename}")
def get_clip(filename: str):
    path = tts.clip_path(filename)
    if path is None:
        raise HTTPException(404, "المقطع الصوتي غير موجود")
    return FileResponse(
        path,
        media_type="audio/wav",
        headers={"Cache-Control": "public, max-age=86400"},
    )
