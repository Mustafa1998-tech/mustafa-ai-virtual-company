"""Voice identity: one stable, distinct speaking persona per employee.

A voice profile is data, not a hard-coded string in the frontend, so the CEO
can change how someone sounds without touching the 3D scene. Profiles persist
in SQLite; defaults are derived from the employee's role and avatar so a new
hire immediately gets a distinguishable voice.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.database.db import SessionLocal
from app.database.models import Employee, VoiceProfile, utcnow

logger = logging.getLogger(__name__)

VOICES_DIR = Path(__file__).resolve().parents[2] / "data" / "voices"

# Available local models. The registry file is written by scripts/setup_voices.py;
# when it is missing the manager reports no voices instead of faking audio.
def load_registry() -> dict[str, dict[str, Any]]:
    path = VOICES_DIR / "registry.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Voice registry is unreadable: %s", path)
        return {}
    return data if isinstance(data, dict) else {}


# Role defaults. Arabic uses the single installed Arabic model with a distinct
# pitch offset per person; English can pick different speakers outright.
DEFAULT_PROFILES: dict[str, dict[str, Any]] = {
    "ceo-assistant": {
        "voice_ar": "ar_JO-kareem-medium",
        "voice_en": "en_US-amy-medium",
        "pitch": -0.6,
        "rate": 1.02,
        "style": "منظّم ومباشر، يلخّص ويذكّر بالمواعيد.",
    },
    "cto": {
        "voice_ar": "ar_JO-kareem-medium",
        "voice_en": "en_US-ryan-medium",
        "pitch": -2.4,
        "rate": 0.97,
        "style": "هادئ وواثق، يتحدث عن المعمارية والمخاطر.",
    },
    "developer": {
        "voice_ar": "ar_JO-kareem-medium",
        "voice_en": "en_US-ryan-medium",
        "pitch": 1.4,
        "rate": 1.06,
        "style": "سريع ومباشر، يشرح ما نفّذه وما تعطّل.",
    },
    "qa-engineer": {
        "voice_ar": "ar_JO-kareem-medium",
        "voice_en": "en_US-amy-medium",
        "pitch": 3.2,
        "rate": 1.03,
        "style": "دقيق، يذكر الخطوات والنتائج دون مبالغة.",
    },
}

FALLBACK_PROFILE: dict[str, Any] = {
    "voice_ar": "ar_JO-kareem-medium",
    "voice_en": "en_US-amy-medium",
    "pitch": 0.0,
    "rate": 1.0,
    "style": "طبيعي وودود.",
}


def _profile_dto(row: VoiceProfile) -> dict[str, Any]:
    return {
        "employee_id": row.employee_id,
        "voice_ar": row.voice_ar,
        "voice_en": row.voice_en,
        "pitch": row.pitch,
        "rate": row.rate,
        "style": row.style,
        "enabled": row.enabled,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class VoiceIdentityManager:
    """Creates and serves per-employee voice profiles."""

    def ensure_profiles(self) -> None:
        """Backfill a profile for every existing employee (idempotent)."""
        with SessionLocal() as db:
            existing = {row.employee_id for row in db.scalars(select(VoiceProfile)).all()}
            for employee in db.scalars(select(Employee).where(Employee.archived.is_(False))).all():
                if employee.id in existing:
                    continue
                defaults = DEFAULT_PROFILES.get(employee.id, FALLBACK_PROFILE)
                db.add(
                    VoiceProfile(
                        employee_id=employee.id,
                        voice_ar=str(defaults["voice_ar"]),
                        voice_en=str(defaults["voice_en"]),
                        pitch=float(defaults["pitch"]),
                        rate=float(defaults["rate"]),
                        style=str(defaults["style"]),
                        enabled=True,
                    )
                )
            db.commit()

    def list_profiles(self) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            rows = db.scalars(select(VoiceProfile).order_by(VoiceProfile.employee_id)).all()
            return [_profile_dto(row) for row in rows]

    def get_profile(self, employee_id: str) -> dict[str, Any]:
        with SessionLocal() as db:
            row = db.get(VoiceProfile, employee_id)
            if row:
                return _profile_dto(row)
            employee = db.get(Employee, employee_id)
            base = dict(FALLBACK_PROFILE)
            if employee_id in DEFAULT_PROFILES:
                base.update(DEFAULT_PROFILES[employee_id])
            elif employee:
                # Deterministic variation for hires the defaults do not know.
                seed = sum(ord(ch) for ch in employee.id)
                base["pitch"] = round(((seed % 9) - 4) * 0.7, 2)
                base["rate"] = round(0.94 + (seed % 7) * 0.02, 2)
            return {
                "employee_id": employee_id,
                "voice_ar": base["voice_ar"],
                "voice_en": base["voice_en"],
                "pitch": base["pitch"],
                "rate": base["rate"],
                "style": base["style"],
                "enabled": True,
                "updated_at": None,
            }

    def update_profile(self, employee_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        registry = load_registry()
        voice_ar = str(payload.get("voice_ar") or "").strip()
        voice_en = str(payload.get("voice_en") or "").strip()
        for key in (voice_ar, voice_en):
            if key and key not in registry:
                raise ValueError("صوت غير متوفر محليًا.")
        pitch = float(payload.get("pitch", 0.0))
        rate = float(payload.get("rate", 1.0))
        if not -12.0 <= pitch <= 12.0:
            raise ValueError("درجة الصوت يجب أن تكون بين -12 و12 نصف تون.")
        if not 0.6 <= rate <= 1.8:
            raise ValueError("سرعة الكلام يجب أن تكون بين 0.6 و1.8.")
        with SessionLocal() as db:
            row = db.get(VoiceProfile, employee_id)
            if not row:
                row = VoiceProfile(employee_id=employee_id, **_profile_dto_defaults(employee_id))
                db.add(row)
            if voice_ar:
                row.voice_ar = voice_ar
            if voice_en:
                row.voice_en = voice_en
            row.pitch = pitch
            row.rate = rate
            if "style" in payload:
                row.style = str(payload.get("style") or "").strip()[:400]
            if "enabled" in payload:
                row.enabled = bool(payload["enabled"])
            row.updated_at = utcnow()
            db.commit()
            db.refresh(row)
            return _profile_dto(row)


def _profile_dto_defaults(employee_id: str) -> dict[str, Any]:
    base = dict(FALLBACK_PROFILE)
    base.update(DEFAULT_PROFILES.get(employee_id, {}))
    return {
        "voice_ar": base["voice_ar"],
        "voice_en": base["voice_en"],
        "pitch": base["pitch"],
        "rate": base["rate"],
        "style": base["style"],
    }
