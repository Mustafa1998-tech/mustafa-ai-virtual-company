from __future__ import annotations

from uuid import uuid4

from tests.conftest import client


def test_a2a_message_has_conversation_metadata() -> None:
    with client() as api:
        response = api.post(
            "/api/messages",
            json={
                "sender_id": "cto",
                "recipient_id": "developer",
                "content": "راجع عقدة API وأرسل النتيجة",
                "message_type": "work_discussion",
                "idempotency_key": f"a2a-test-metadata-{uuid4().hex}",
            },
        )
    assert response.status_code == 201
    body = response.json()
    assert body["conversation_id"]
    assert body["message_type"] == "work_discussion"
    assert body["hop_count"] == 0


def test_a2a_duplicate_idempotency_key_returns_same_message() -> None:
    payload = {
        "sender_id": "cto",
        "recipient_id": "developer",
        "content": "رسالة لا تنشئ مهمة ثانية",
        "idempotency_key": f"a2a-test-duplicate-{uuid4().hex}",
    }
    with client() as api:
        first = api.post("/api/messages", json=payload)
        second = api.post("/api/messages", json=payload)
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["task_id"] == first.json()["task_id"]
