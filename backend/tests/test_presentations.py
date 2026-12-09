from __future__ import annotations

import pytest

from app.database.db import SessionLocal
from app.database.models import Task
from app.services.company import company
from tests.conftest import client


@pytest.fixture(autouse=True)
def no_enqueue(monkeypatch):
    """Presentations may spawn real feedback tasks; keep tests deterministic."""
    monkeypatch.setattr(company, "enqueue", lambda task_id: None)
    yield
    with SessionLocal() as db:
        db.query(Task).filter(Task.status.in_(["queued", "running"])).update(
            {"status": "cancelled", "error": "test cleanup"}
        )
        db.commit()


def _create_presentation(api, **overrides):
    payload = {
        "title": "عرض نظام الموارد",
        "project_name": "HR System",
        "presenter_employee_id": "developer",
        "requested_by": "ceo",
        "audience": ["cto", "qa-engineer"],
        "app_url": "https://example.com/demo",
        "summary": "عرض أولي للنظام",
        "objective": "مراجعة الوظائف الأساسية",
        "slides": [
            {"title": "المقدمة", "content": "نظرة عامة", "url": "https://example.com/demo", "notes": "ابدأ من الصفحة الرئيسية"},
            {"title": "المهام", "content": "تدفق المهام", "url": "https://example.com/tasks", "notes": "اعرض إنشاء مهمة"},
        ],
        "qa_status": "pending",
        "qa_notes": "",
    }
    payload.update(overrides)
    return api.post("/api/presentations", json=payload)


def test_presentation_lifecycle_and_ceo_decision() -> None:
    with client() as api:
        created = _create_presentation(api)
        assert created.status_code == 201, created.text
        pres = created.json()
        assert pres["status"] == "draft"
        assert pres["presenter_employee_id"] == "developer"
        assert pres["current_slide"] == 0
        assert len(pres["slides"]) == 2

        listed = api.get("/api/presentations")
        assert listed.status_code == 200
        assert any(item["id"] == pres["id"] for item in listed.json()["presentations"])

        # cannot start before QA passes
        blocked = api.post(f"/api/presentations/{pres['id']}/start")
        assert blocked.status_code == 400
        assert "QA" in blocked.json()["detail"]

        # QA passes, then schedule/ready/start
        updated = api.patch(f"/api/presentations/{pres['id']}", json={"qa_status": "passed", "qa_notes": "All checks passed"})
        assert updated.status_code == 200
        assert updated.json()["qa_status"] == "passed"

        scheduled = api.post(f"/api/presentations/{pres['id']}/schedule")
        assert scheduled.status_code == 200
        assert scheduled.json()["status"] == "scheduled"

        ready = api.post(f"/api/presentations/{pres['id']}/ready")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready"

        started = api.post(f"/api/presentations/{pres['id']}/start")
        assert started.status_code == 200
        assert started.json()["status"] == "in_progress"
        assert started.json()["started_at"] is not None

        slide = api.post(f"/api/presentations/{pres['id']}/slide", json={"slide_index": 1})
        assert slide.status_code == 200
        assert slide.json()["current_slide"] == 1

        done = api.post(f"/api/presentations/{pres['id']}/complete", json={"note": "عرض جيد", "decision": "approved"})
        assert done.status_code == 200, done.text
        body = done.json()
        assert body["status"] == "completed"
        assert body["ceo_decision"] == "approved"
        assert "عرض جيد" in body["ceo_notes"]
        assert body["completed_at"] is not None

        detail = api.get(f"/api/presentations/{pres['id']}")
        assert detail.status_code == 200
        assert detail.json()["status"] == "completed"


def test_presentation_validation_and_snapshot() -> None:
    with client() as api:
        bad = _create_presentation(api, presenter_employee_id="missing-employee")
        assert bad.status_code == 400

        created = _create_presentation(api, qa_status="not_required", title="عرض تحليل بيانات")
        assert created.status_code == 201
        pres = created.json()

        # not_required can start
        started = api.post(f"/api/presentations/{pres['id']}/start")
        assert started.status_code == 200

        cancelled = api.post(f"/api/presentations/{pres['id']}/cancel", json={"note": "أُلغي للاختبار"})
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"

        snap = api.get("/api/state")
        assert snap.status_code == 200
        data = snap.json()
        assert "presentations" in data
        assert any(item["id"] == pres["id"] for item in data["presentations"])


def test_ceo_notes_are_routed_to_presenter_as_real_task() -> None:
    with client() as api:
        pres = _create_presentation(api).json()
        api.patch(f"/api/presentations/{pres['id']}", json={"qa_status": "passed"})
        api.post(f"/api/presentations/{pres['id']}/start")

        done = api.post(
            f"/api/presentations/{pres['id']}/complete",
            json={
                "note": "الواجهة تحتاج تحسين عرض المهام على الشاشة",
                "decision": "changes_requested",
            },
        )
        assert done.status_code == 200, done.text
        feedback_id = done.json()["feedback_task_id"]
        assert feedback_id

        task = api.get(f"/api/tasks/{feedback_id}").json()
        assert task["assigned_to"] == "developer"
        assert "ملاحظات على العرض" in task["title"]
        assert task["status"] == "queued"
        assert "تحسين عرض المهام" in task["description"]

        # Cancelling the presentation with a note also reaches the presenter.
        second = _create_presentation(api, title="عرض ثانٍ").json()
        cancelled = api.post(
            f"/api/presentations/{second['id']}/cancel",
            json={"note": "أعد تجهيز الشرائح"},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["feedback_task_id"]
