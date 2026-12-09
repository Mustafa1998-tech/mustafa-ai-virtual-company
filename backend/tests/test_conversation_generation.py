from __future__ import annotations

import asyncio
import json

from app.database.db import SessionLocal
from app.database.models import Activity, Conversation, ConversationMessage, Employee
from app.services import conversations as conv_module
from app.services.company import company
from app.services.conversations import ConversationEngine
from app.services.ollama import OllamaError
from tests.conftest import client


def _set_online(employee_id: str, online: bool = True) -> None:
    with SessionLocal() as db:
        row = db.get(Employee, employee_id)
        assert row is not None
        row.online = online
        row.status = "idle" if online else "offline"
        db.commit()


def _fake_chat(payload: dict):
    async def chat(**kwargs):  # noqa: ANN003
        assert kwargs["model"] == "test-model"
        assert kwargs["json_mode"] is True
        return json.dumps(payload, ensure_ascii=False)

    return chat


def test_parse_dialogue_filters_invalid_lines() -> None:
    engine = ConversationEngine()
    raw = json.dumps(
        {
            "messages": [
                {"speaker": "developer", "content": "تم تحديث الوحدة وسأراجع الاختبارات."},
                {"speaker": "developer", "content": "رسالة متتالية من نفس المتحدث."},
                {"speaker": "ghost", "content": "متحدث غير معروف داخل المحادثة."},
                {"speaker": "qa-engineer", "content": "تم تحديث الوحدة وسأراجع الاختبارات."},
                {"speaker": "qa-engineer", "content": "سأشغّل الاختبارات وأبلغك بالنتيجة."},
            ]
        },
        ensure_ascii=False,
    )
    parsed = engine._parse_dialogue(
        raw, allowed=["developer", "qa-engineer"], language="ar", max_turns=6
    )
    assert [item["speaker"] for item in parsed] == ["developer", "qa-engineer"]
    assert "ghost" not in {item["speaker"] for item in parsed}


def test_parse_dialogue_rejects_single_speaker() -> None:
    engine = ConversationEngine()
    raw = json.dumps(
        {
            "messages": [
                {"speaker": "developer", "content": "سأبدأ الآن بمراجعة الكود."},
                {"speaker": "developer", "content": "ثم سأبلغكم بالنتيجة."},
            ]
        },
        ensure_ascii=False,
    )
    assert (
        engine._parse_dialogue(
            raw, allowed=["developer", "qa-engineer"], language="ar", max_turns=6
        )
        == []
    )


def test_generate_conversation_api_records_real_messages(monkeypatch) -> None:
    with client() as api:
        _set_online("developer", True)
        _set_online("qa-engineer", True)
        monkeypatch.setattr(company, "_conversation_model", lambda: "test-model")
        monkeypatch.setattr(
            conv_module.ollama,
            "chat",
            _fake_chat(
                {
                    "messages": [
                        {"speaker": "developer", "content": "أنجزت تعديل الواجهة وأحتاج مراجعتك."},
                        {"speaker": "qa-engineer", "content": "سأراجع التعديل وأشغّل الاختبارات الآن."},
                        {"speaker": "developer", "content": "شكراً، سأتابع معك أي ملاحظة."},
                    ]
                }
            ),
        )
        company.conversations.policy.turn_delay_seconds = 0
        response = api.post(
            "/api/conversations/generate",
            json={
                "kind": "work_discussion",
                "trigger": "task.completed",
                "topic": "مراجعة تعديل الواجهة",
                "context": "أنجز المطور تعديل الواجهة فعلياً.",
                "participants": ["developer", "qa-engineer"],
                "language": "ar",
                "style": "professional",
                "max_turns": 4,
            },
        )
        assert response.status_code == 201, response.text
        conv = response.json()
        assert conv["status"] == "ended"
        assert conv["end_reason"] == "natural_end"
        assert len(conv["messages"]) == 3
        speakers = [message["speaker_id"] for message in conv["messages"]]
        assert speakers == ["developer", "qa-engineer", "developer"]

        with SessionLocal() as db:
            stored = db.get(Conversation, conv["id"])
            assert stored is not None
            assert stored.turn_count == 3
            messages = (
                db.query(ConversationMessage)
                .filter(ConversationMessage.conversation_id == conv["id"])
                .all()
            )
            assert len(messages) == 3
            events = db.query(Activity).filter(Activity.type == "conversation.message").all()
        assert any(conv["id"] in (event.payload or "") for event in events)


def test_generate_conversation_api_returns_409_on_model_failure(monkeypatch) -> None:
    async def failing_chat(**kwargs):  # noqa: ANN003
        raise OllamaError("local model unavailable")

    with client() as api:
        monkeypatch.setattr(company, "_conversation_model", lambda: "test-model")
        monkeypatch.setattr(conv_module.ollama, "chat", failing_chat)
        company.conversations.policy.turn_delay_seconds = 0
        with SessionLocal() as db:
            before = db.query(Conversation).count()

        response = api.post(
            "/api/conversations/generate",
            json={
                "kind": "work_discussion",
                "trigger": "manual",
                "topic": "محادثة اختبار فاشلة",
                "participants": ["developer", "qa-engineer"],
                "language": "ar",
            },
        )
        assert response.status_code == 409, response.text

        with SessionLocal() as db:
            after = db.query(Conversation).count()
        assert after == before


def test_suggest_ambient_without_model_records_seed_and_ends() -> None:
    with client() as api:  # noqa: F841 - initializes schema and seeds employees
        _set_online("developer", True)
        _set_online("cto", True)
        company.conversations.policy.turn_delay_seconds = 0
        company.conversations._last_generated_at.clear()

        async def run() -> dict | None:
            return await company.conversations.suggest_ambient_conversation(
                trigger="test.seed",
                employee_ids=["developer", "cto"],
                topic="تحديث حالة الفرع الرئيسي",
                context="سياق حقيقي للاختبار.",
                model="",
            )

        conv = asyncio.run(run())
        assert conv is not None
        assert conv["status"] == "ended"
        assert conv["end_reason"] == "seed_only"
        assert [message["kind"] for message in conv["messages"]] == ["system"]
        with SessionLocal() as db:
            active = (
                db.query(Conversation)
                .filter(Conversation.status == "active")
                .filter(Conversation.id == conv["id"])
                .count()
            )
        assert active == 0
