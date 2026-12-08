from __future__ import annotations

from app.database.db import SessionLocal
from app.database.models import Activity, Conversation, ConversationMessage, Employee
from tests.conftest import client


def _set_online(employee_id: str, online: bool = True) -> None:
    with SessionLocal() as db:
        row = db.get(Employee, employee_id)
        assert row is not None
        row.online = online
        row.status = "idle" if online else "offline"
        db.commit()


def test_start_list_get_and_end_conversation() -> None:
    with client() as api:
        _set_online("developer", True)
        _set_online("qa-engineer", True)
        started = api.post(
            "/api/conversations",
            json={
                "kind": "work_discussion",
                "topic": "مراجعة حالة المهمة",
                "context": "مهمة مطلوبة للاختبار",
                "participants": ["developer", "qa-engineer"],
                "started_by": "cto",
                "max_turns": 6,
            },
        )
        assert started.status_code == 201, started.text
        conv = started.json()
        assert conv["status"] == "active"
        assert conv["kind"] == "work_discussion"
        assert conv["turn_count"] == 0
        assert set(conv["participants"]) == {"developer", "qa-engineer"}

        listing = api.get("/api/conversations?active_only=true")
        assert listing.status_code == 200
        assert any(item["id"] == conv["id"] for item in listing.json()["conversations"])

        detail = api.get(f"/api/conversations/{conv['id']}")
        assert detail.status_code == 200
        assert detail.json()["id"] == conv["id"]
        assert detail.json()["messages"] == []

        ended = api.post(f"/api/conversations/{conv['id']}/end", json={"reason": "completed"})
        assert ended.status_code == 200, ended.text
        assert ended.json()["status"] == "ended"
        assert ended.json()["end_reason"] == "completed"


def test_add_message_enforces_participant_and_no_repeat() -> None:
    with client() as api:
        _set_online("developer", True)
        _set_online("qa-engineer", True)
        conv = api.post(
            "/api/conversations",
            json={
                "kind": "direct",
                "topic": "سؤال سريع",
                "participants": ["developer", "qa-engineer"],
                "started_by": "developer",
                "max_turns": 6,
            },
        ).json()

        ok = api.post(
            f"/api/conversations/{conv['id']}/messages",
            json={"speaker_id": "developer", "content": "هل راجعت آخر تعديل؟"},
        )
        assert ok.status_code == 201, ok.text
        body = ok.json()
        assert body["speaker_id"] == "developer"
        assert body["speaker_name"]

        dup = api.post(
            f"/api/conversations/{conv['id']}/messages",
            json={"speaker_id": "developer", "content": "هل راجعت آخر تعديل؟"},
        )
        assert dup.status_code == 400
        assert "تكرار" in dup.json()["detail"]

        outsider = api.post(
            f"/api/conversations/{conv['id']}/messages",
            json={"speaker_id": "cto", "content": "أنا لست في المحادثة"},
        )
        assert outsider.status_code == 400
        assert "المشاركين" in outsider.json()["detail"]

        detail = api.get(f"/api/conversations/{conv['id']}")
        assert detail.status_code == 200
        msgs = detail.json()["messages"]
        assert len(msgs) == 1
        assert detail.json()["turn_count"] == 1


def test_max_turns_guard_prevents_infinite_loop() -> None:
    with client() as api:
        _set_online("developer", True)
        _set_online("qa-engineer", True)
        conv = api.post(
            "/api/conversations",
            json={
                "kind": "work_discussion",
                "topic": "متابعة",
                "participants": ["developer", "qa-engineer"],
                "started_by": "system",
                "max_turns": 2,
            },
        ).json()
        cid = conv["id"]

        r1 = api.post(f"/api/conversations/{cid}/messages", json={"speaker_id": "developer", "content": "رسالة 1"})
        assert r1.status_code == 201
        r2 = api.post(f"/api/conversations/{cid}/messages", json={"speaker_id": "qa-engineer", "content": "رسالة 2"})
        assert r2.status_code == 201

        r3 = api.post(f"/api/conversations/{cid}/messages", json={"speaker_id": "developer", "content": "رسالة 3"})
        assert r3.status_code == 400
        assert isinstance(r3.json()["detail"], str) and r3.json()["detail"]

        detail = api.get(f"/api/conversations/{cid}")
        assert detail.status_code == 200
        assert detail.json()["status"] == "ended"
        assert detail.json()["end_reason"] == "max_turns"


def test_ambient_requires_online_participants_and_prevents_duplicate_active() -> None:
    with client() as api:
        _set_online("developer", True)
        _set_online("qa-engineer", False)
        blocked = api.post(
            "/api/conversations",
            json={
                "kind": "ambient",
                "topic": "حديث صباحي",
                "participants": ["developer", "qa-engineer"],
                "started_by": "system",
            },
        )
        assert blocked.status_code == 400
        assert "خارج الدوام" in blocked.json()["detail"] or "غير متصل" in blocked.json()["detail"]

        _set_online("qa-engineer", True)
        ok = api.post(
            "/api/conversations",
            json={
                "kind": "ambient",
                "topic": "تحديث مهمة",
                "participants": ["developer", "qa-engineer"],
                "started_by": "system",
            },
        )
        assert ok.status_code == 201, ok.text

        dup = api.post(
            "/api/conversations",
            json={
                "kind": "ambient",
                "topic": "موضوع آخر",
                "participants": ["cto", "ceo-assistant"],
                "started_by": "system",
            },
        )
        assert dup.status_code == 400
        assert "Ambient" in dup.json()["detail"] or "نشطة" in dup.json()["detail"]


def test_conversation_events_are_recorded() -> None:
    with client() as api:
        _set_online("developer", True)
        _set_online("qa-engineer", True)
        conv = api.post(
            "/api/conversations",
            json={
                "kind": "direct",
                "topic": "متابعة",
                "participants": ["developer", "qa-engineer"],
                "started_by": "developer",
            },
        ).json()
        msg = api.post(
            f"/api/conversations/{conv['id']}/messages",
            json={"speaker_id": "developer", "content": "بدأت التنفيذ الآن."},
        )
        assert msg.status_code == 201
        ended = api.post(f"/api/conversations/{conv['id']}/end", json={"reason": "completed"})
        assert ended.status_code == 200

    with SessionLocal() as db:
        types = {row.type for row in db.query(Activity).filter(Activity.type.like("conversation.%")).all()}
        assert "conversation.started" in types
        assert "conversation.message" in types
        assert "conversation.ended" in types
        assert db.query(Conversation).count() >= 1
        assert db.query(ConversationMessage).count() >= 1


def test_snapshot_includes_conversations() -> None:
    with client() as api:
        _set_online("developer", True)
        _set_online("qa-engineer", True)
        created = api.post(
            "/api/conversations",
            json={
                "kind": "work_discussion",
                "topic": "مزامنة",
                "participants": ["developer", "qa-engineer"],
                "started_by": "system",
            },
        )
        assert created.status_code == 201
        snap = api.get("/api/state")
        assert snap.status_code == 200
        body = snap.json()
        assert "conversations" in body
        assert any(c["id"] == created.json()["id"] for c in body["conversations"])
