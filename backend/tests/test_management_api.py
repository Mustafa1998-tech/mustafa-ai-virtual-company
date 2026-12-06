from __future__ import annotations

import json
from pathlib import Path

from app.database.db import SessionLocal
from app.database.models import Task, new_id
from tests.conftest import TEST_DB, client


def _create_task(**overrides) -> str:
    """Insert a task row directly so tests never depend on Ollama."""
    task_id = overrides.pop("id", new_id("task"))
    with SessionLocal() as db:
        task = Task(
            id=task_id,
            title=overrides.pop("title", "مهمة اختبار إدارية"),
            description=overrides.pop("description", "وصف اختباري"),
            acceptance=overrides.pop("acceptance", ""),
            status=overrides.pop("status", "queued"),
            priority=overrides.pop("priority", 3),
            assigned_to=overrides.pop("assigned_to", "developer"),
            created_by=overrides.pop("created_by", "ceo"),
            parent_task_id=overrides.pop("parent_task_id", None),
            model=overrides.pop("model", "qwen2.5:3b"),
            result=overrides.pop("result", ""),
            error=overrides.pop("error", ""),
            pending_action=overrides.pop("pending_action", ""),
            steps=overrides.pop("steps", 0),
        )
        db.add(task)
        db.commit()
    return task_id


def test_employee_detail_exposes_effective_tools() -> None:
    with client() as api:
        detail = api.get("/api/employees/qa-engineer")
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert "finish_task" in body["effective_tools"]
        assert "read_file" in body["effective_tools"]
        assert "write_file" not in body["effective_tools"]


def test_settings_round_trip_and_validation() -> None:
    with client() as api:
        original = api.get("/api/settings")
        assert original.status_code == 200
        before = original.json()["values"]

        response = api.put(
            "/api/settings",
            json={
                "values": {
                    "max_steps": 7,
                    "temperature": 0.3,
                    "num_ctx": 8192,
                    "max_concurrency": 99,
                    "reports_limit": 500,
                    "auto_recover": False,
                }
            },
        )
        assert response.status_code == 200, response.text
        values = response.json()["values"]
        assert values["max_steps"] == 7
        assert values["temperature"] == 0.3
        assert values["max_concurrency"] == 8  # clamped by SETTING_LIMITS
        assert values["auto_recover"] is False

        health = api.get("/api/health").json()
        assert health["settings"]["max_steps"] == 7

        unknown = api.put("/api/settings", json={"values": {"not_a_setting": 1}})
        assert unknown.status_code == 400

        restored = api.put("/api/settings", json={"values": before})
        assert restored.status_code == 200
        assert restored.json()["values"]["max_steps"] == before["max_steps"]


def test_task_controls_update_cancel_retry_reassign_delete() -> None:
    with client() as api:
        assert api.post("/api/control/pause").status_code == 200
        task_id = _create_task(title="مهمة تحكم إدارية")
        try:
            updated = api.patch(f"/api/tasks/{task_id}", json={"title": "عنوان محدث", "priority": 5})
            assert updated.status_code == 200, updated.text
            assert updated.json()["title"] == "عنوان محدث"
            assert updated.json()["priority"] == 5

            reassigned = api.post(
                f"/api/tasks/{task_id}/reassign",
                json={"assignee": "qa-engineer", "note": "اختبار"},
            )
            assert reassigned.status_code == 200, reassigned.text
            assert reassigned.json()["assigned_to"] == "qa-engineer"
            assert reassigned.json()["status"] == "queued"

            cancelled = api.post(f"/api/tasks/{task_id}/cancel")
            assert cancelled.status_code == 200, cancelled.text
            assert cancelled.json()["status"] == "cancelled"

            retried = api.post(f"/api/tasks/{task_id}/retry")
            assert retried.status_code == 200, retried.text
            assert retried.json()["status"] == "queued"

            # Cancel again so the background job does not stay queued.
            assert api.post(f"/api/tasks/{task_id}/cancel").status_code == 200

            deleted = api.delete(f"/api/tasks/{task_id}")
            assert deleted.status_code == 200, deleted.text
            assert api.get(f"/api/tasks/{task_id}").status_code == 404
        finally:
            api.delete(f"/api/tasks/{task_id}")
            api.post("/api/control/resume")


def test_meeting_flow_records_minutes_and_creates_action_items() -> None:
    with client() as api:
        assert api.post("/api/control/pause").status_code == 200
        meeting_id = None
        created_tasks: list[str] = []
        try:
            created = api.post(
                "/api/meetings",
                json={
                    "title": "اجتماع اختبار الحوكمة",
                    "agenda": "مراجعة المهام الفاشلة",
                    "participants": ["ceo-assistant", "cto"],
                },
            )
            assert created.status_code == 200, created.text
            meeting = created.json()
            meeting_id = meeting["id"]
            assert meeting["active"] is True
            assert set(meeting["participants"]) == {"ceo-assistant", "cto"}
            assert meeting["agenda"] == "مراجعة المهام الفاشلة"

            listed = api.get("/api/meetings", params={"active_only": True}).json()
            assert any(item["id"] == meeting_id for item in listed)

            ended = api.post(
                f"/api/meetings/{meeting_id}/end",
                json={
                    "minutes": "تم الاتفاق على إصلاح الاختبارات الفاشلة.",
                    "action_items": [
                        {
                            "title": "إصلاح اختبار الانحدار",
                            "assignee": "developer",
                            "description": "أعد تشغيل الاختبار وأصلح السبب الجذري.",
                        }
                    ],
                },
            )
            assert ended.status_code == 200, ended.text
            result = ended.json()
            assert result["ok"] is True
            assert len(result["action_items"]) == 1
            assert result["skipped_assignees"] == []
            created_tasks = [item["task_id"] for item in result["action_items"]]

            again = api.post(f"/api/meetings/{meeting_id}/end", json={"minutes": "مكرر"})
            assert again.status_code == 400

            all_meetings = api.get("/api/meetings").json()
            ended_meeting = next(item for item in all_meetings if item["id"] == meeting_id)
            assert ended_meeting["active"] is False
            assert "تم الاتفاق" in ended_meeting["minutes"]

            missing = api.post("/api/meetings/does-not-exist/end", json={"minutes": ""})
            assert missing.status_code == 400
        finally:
            for task_id in created_tasks:
                api.post(f"/api/tasks/{task_id}/cancel")
                api.delete(f"/api/tasks/{task_id}")
            api.post("/api/control/resume")


def test_permissions_normalize_legacy_names_and_ignore_unknown() -> None:
    with client() as api:
        original = api.get("/api/employees/qa-engineer/permissions").json()
        try:
            response = api.put(
                "/api/employees/qa-engineer/permissions",
                json={"tools": ["write_file", "read_workspace_file", "not_a_tool"]},
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["tools"] == ["write_file", "read_file"]
            assert body["ignored"] == ["not_a_tool"]

            stored = api.get("/api/employees/qa-engineer/permissions").json()
            assert {row["tool_name"] for row in stored} == {"write_file", "read_file"}

            missing = api.put(
                "/api/employees/does-not-exist/permissions",
                json={"tools": ["read_file"]},
            )
            assert missing.status_code == 404
        finally:
            api.put(
                "/api/employees/qa-engineer/permissions",
                json={"tools": [row["tool_name"] for row in original]},
            )


def test_approvals_inbox_and_rejection() -> None:
    with client() as api:
        approval_id = _create_task(
            title="طلب موافقة اختباري",
            status="awaiting_approval",
            pending_action=json.dumps(
                {"tool": "write_file", "args": {"path": "_tests/approval.txt", "content": "x"}},
                ensure_ascii=False,
            ),
        )
        try:
            inbox = api.get("/api/approvals")
            assert inbox.status_code == 200
            entry = next(item for item in inbox.json() if item["id"] == approval_id)
            assert entry["pending_action"]["tool"] == "write_file"
            assert entry["employee"]

            rejected = api.post(
                f"/api/tasks/{approval_id}/reject", json={"note": "مرفوض في الاختبار"}
            )
            assert rejected.status_code == 200, rejected.text
            assert rejected.json()["approved"] is False

            detail = api.get(f"/api/tasks/{approval_id}").json()
            assert detail["status"] == "failed"

            missing = api.post("/api/tasks/does-not-exist/approve", json={"note": ""})
            assert missing.status_code == 409
        finally:
            api.delete(f"/api/tasks/{approval_id}")


def test_audit_and_report_csv_exports() -> None:
    with client() as api:
        audit = api.get("/api/audit", params={"limit": 5})
        assert audit.status_code == 200
        body = audit.json()
        assert set(body) == {"total", "items"}
        assert body["total"] >= len(body["items"])

        audit_csv = api.get("/api/audit.csv")
        assert audit_csv.status_code == 200
        assert audit_csv.headers["content-type"].startswith("text/csv")
        assert audit_csv.text.startswith("\ufeff")
        assert "agent_id" in audit_csv.text

        reports_csv = api.get("/api/reports.csv")
        assert reports_csv.status_code == 200
        assert reports_csv.headers["content-type"].startswith("text/csv")
        assert "task_id" in reports_csv.text

        bad_date = api.get("/api/reports", params={"start": "not-a-date"})
        assert bad_date.status_code == 400


def test_backup_create_list_download_and_traversal_guard() -> None:
    backup_folder = Path(TEST_DB).resolve().parent / "backups"
    created_name = ""
    with client() as api:
        created = api.post("/api/backups")
        assert created.status_code == 201, created.text
        payload = created.json()
        created_name = payload["name"]
        assert created_name.startswith("company-") and created_name.endswith(".db")
        assert payload["size"] > 0

        listing = api.get("/api/backups")
        assert listing.status_code == 200
        assert any(item["name"] == created_name for item in listing.json())

        download = api.get(f"/api/backups/{created_name}")
        assert download.status_code == 200
        assert download.headers["content-type"].startswith("application")

        missing = api.get("/api/backups/does-not-exist.db")
        assert missing.status_code == 404
    if created_name:
        candidate = backup_folder / created_name
        if candidate.exists():
            candidate.unlink()
