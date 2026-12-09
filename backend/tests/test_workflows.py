from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select

from app.database.db import SessionLocal
from app.database.models import Task, TaskDependency, WorkflowStepRun
from app.services.company import company
from tests.conftest import client


@pytest.fixture(autouse=True)
def clean_tasks():
    yield
    with SessionLocal() as db:
        db.query(Task).filter(
            Task.status.in_(["queued", "running", "blocked", "scheduled", "dependency_failed"])
        ).update({"status": "cancelled", "error": "test cleanup"})
        db.commit()


@pytest.fixture
def no_enqueue(monkeypatch):
    # Keep workflow tests deterministic: create real tasks but never start
    # the Ollama-backed runner. Scheduling and dependencies remain real.
    monkeypatch.setattr(company, "enqueue", lambda task_id: None)


def test_templates_are_listed() -> None:
    with client() as api:
        response = api.get("/api/workflows/templates")
    assert response.status_code == 200
    keys = {item["key"] for item in response.json()}
    assert {"feature_delivery", "bugfix", "release_review"} <= keys


def test_template_run_creates_real_tasks_and_dependency_edges(no_enqueue) -> None:
    with client() as api:
        response = api.post(
            "/api/workflows/templates/feature_delivery/runs",
            json={"context": "اختبار حقيقي"},
        )
        assert response.status_code == 201
        run = response.json()
        assert run["status"] == "running"
        assert len(run["steps"]) == 4

        with SessionLocal() as db:
            steps = db.scalars(
                select(WorkflowStepRun).where(WorkflowStepRun.run_id == run["id"])
            ).all()
            task_ids = [step.task_id for step in steps if step.task_id]
            assert len(task_ids) == 4
            assert all(db.get(Task, task_id) is not None for task_id in task_ids)
            edges = db.scalars(
                select(TaskDependency).where(TaskDependency.task_id.in_(task_ids))
            ).all()
            assert len(edges) == 3

            statuses = {db.get(Task, task_id).status for task_id in task_ids}
            assert "queued" in statuses
            assert "blocked" in statuses


def test_run_completes_only_after_all_steps_complete(no_enqueue) -> None:
    with client() as api:
        run = api.post(
            "/api/workflows/templates/bugfix/runs", json={"context": "اختبار"}
        ).json()
        for step in run["steps"]:
            with SessionLocal() as db:
                task = db.get(Task, step["task_id"])
                task.status = "completed"
                task.result = '{"summary": "تمت الخطوة"}'
                db.commit()
            asyncio.run(company.on_task_completed(step["task_id"]))

        final = api.get(f"/api/workflows/runs/{run['id']}").json()
        assert final["status"] == "completed"
        assert all(step["status"] == "completed" for step in final["steps"])


def test_cancelling_run_cancels_pending_tasks(no_enqueue) -> None:
    with client() as api:
        run = api.post(
            "/api/workflows/templates/feature_delivery/runs", json={"context": "إلغاء"}
        ).json()
        response = api.post(
            f"/api/workflows/runs/{run['id']}/cancel",
            json={"note": "إلغاء من الاختبار"},
        )
        assert response.status_code == 200
        cancelled = response.json()
        assert cancelled["status"] == "cancelled"
        with SessionLocal() as db:
            for step in cancelled["steps"]:
                task = db.get(Task, step["task_id"])
                assert task.status in {"cancelled", "completed", "failed"}


def test_missing_role_fails_honestly(no_enqueue) -> None:
    with client() as api:
        created = api.post(
            "/api/workflows",
            json={
                "name": "سير عمل بموظف غير موجود",
                "steps": [
                    {
                        "key": "ghost",
                        "title": "خطوة لموظف وهمي",
                        "role": "ghost-role",
                    }
                ],
            },
        )
        assert created.status_code == 201
        workflow_id = created.json()["id"]
        response = api.post(f"/api/workflows/{workflow_id}/runs", json={})
        assert response.status_code == 409
        assert "ghost-role" in response.json()["detail"]


def test_invalid_custom_cycle_is_rejected() -> None:
    with client() as api:
        response = api.post(
            "/api/workflows",
            json={
                "name": "دورة غير صالحة",
                "steps": [
                    {
                        "key": "a",
                        "title": "خطوة أ",
                        "role": "developer",
                        "depends_on": ["b"],
                    },
                    {
                        "key": "b",
                        "title": "خطوة ب",
                        "role": "qa-engineer",
                        "depends_on": ["a"],
                    },
                ],
            },
        )
    assert response.status_code == 400
    assert "حلقة" in response.json()["detail"]


def test_unknown_template_is_rejected() -> None:
    with client() as api:
        response = api.post("/api/workflows/templates/does-not-exist/runs", json={})
    assert response.status_code == 409
