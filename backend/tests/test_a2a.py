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


def test_workforce_clock_in_and_out_records_attendance() -> None:
    with client() as api:
        clock_in = api.post("/api/workforce/attendance/clock-in/developer")
        clock_out = api.post("/api/workforce/attendance/clock-out/developer")
    assert clock_in.status_code == 200
    assert clock_in.json()["status"] == "present"
    assert clock_out.status_code == 200
    assert clock_out.json()["status"] == "off_duty"


def test_workforce_shift_can_be_saved_and_read() -> None:
    with client() as api:
        response = api.put(
            "/api/workforce/shifts/developer",
            json={
                "start_time": "09:00",
                "end_time": "17:00",
                "timezone": "Asia/Riyadh",
                "work_days": "0,1,2,3,4",
                "active": True,
            },
        )
        fetched = api.get("/api/workforce/shifts/developer")
    assert response.status_code == 200
    assert fetched.status_code == 200
    assert fetched.json()["start_time"] == "09:00"
    assert fetched.json()["employee_id"] == "developer"
