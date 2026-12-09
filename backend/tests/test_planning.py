from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.database.db import SessionLocal
from app.database.models import Task, TaskDependency
from app.orchestration.scheduler import SchedulerError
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
def env():
    with client() as api:
        yield api


def _create(title: str, *, assigned_to: str = "developer", status: str = "blocked", **kwargs):
    return company.create_task(
        title=title,
        description="اختبار تخطيط واعتماديات",
        assigned_to=assigned_to,
        status=status,
        **kwargs,
    )


def test_cycle_is_rejected_and_dependency_rows_are_real(env) -> None:
    first = _create("مهمة أ")
    second = _create("مهمة ب")
    result = company.scheduler.add_dependency(second.id, first.id)
    assert result["status"] == "blocked"

    with SessionLocal() as db:
        rows = db.scalars(
            select(TaskDependency).where(TaskDependency.task_id == second.id)
        ).all()
        assert [row.depends_on_task_id for row in rows] == [first.id]

    with pytest.raises(SchedulerError):
        company.scheduler.add_dependency(first.id, second.id)


def test_completing_dependency_promotes_dependent_to_queued(env) -> None:
    dependency = _create("اعتمادية مكتملة", status="queued")
    dependent = _create("تابعة", dependency_ids=[dependency.id])
    assert dependent.status == "blocked"

    with SessionLocal() as db:
        row = db.get(Task, dependency.id)
        row.status = "completed"
        db.commit()

    ready = company.scheduler.on_task_completed(dependency.id)
    assert dependent.id in ready
    with SessionLocal() as db:
        assert db.get(Task, dependent.id).status == "queued"


def test_failed_dependency_blocks_dependent_explicitly(env) -> None:
    dependency = _create("اعتمادية فاشلة", status="failed")
    with SessionLocal() as db:
        row = db.get(Task, dependency.id)
        row.error = "فشل حقيقي"
        db.commit()

    dependent = _create("تابعة لعاملة فاشلة", dependency_ids=[dependency.id])
    assert dependent.status == "dependency_failed"
    assert "اعتمادية فاشلة" in (dependent.error or "")


def test_scheduling_promotes_only_when_due_and_unblocked(env) -> None:
    now = datetime.now(timezone.utc)

    past = _create(
        "مجدولة سابقاً",
        status="queued",
        scheduled_at=now - timedelta(minutes=5),
    )
    assert past.status == "queued"

    future = _create(
        "مجدولة مستقبلاً",
        status="queued",
        scheduled_at=now + timedelta(hours=1),
    )
    assert future.status == "scheduled"

    result = company.scheduler.schedule_task(future.id, now - timedelta(minutes=1))
    assert result["status"] == "queued"

    dependency = _create("اعتمادية للجدولة", status="running")
    blocked_scheduled = _create(
        "مجدولة لكن معطلة",
        status="queued",
        dependency_ids=[dependency.id],
        scheduled_at=now - timedelta(minutes=1),
    )
    assert blocked_scheduled.status == "blocked"


def test_planning_api_exposes_graph_and_dependencies(env) -> None:
    api = env
    first = _create("عقدة أولى", status="queued")
    second = _create("عقدة ثانية", status="blocked")

    response = api.post(
        f"/api/tasks/{second.id}/dependencies",
        json={"depends_on_task_id": first.id},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "blocked"

    graph = api.get("/api/planning/graph").json()
    edge = {
        "task_id": second.id,
        "depends_on_task_id": first.id,
    }
    assert edge in graph["dependencies"]
    assert any(task["id"] == second.id for task in graph["waiting"])

    scheduled_at = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    scheduled = api.post(
        f"/api/tasks/{second.id}/schedule", json={"scheduled_at": scheduled_at}
    )
    assert scheduled.status_code == 200
    assert scheduled.json()["status"] == "scheduled"

    removed = api.delete(f"/api/tasks/{second.id}/dependencies/{first.id}")
    assert removed.status_code == 200
    detail = api.get(f"/api/tasks/{second.id}").json()
    assert detail["dependencies"] == []


def test_orchestration_plan_persists_real_dependencies_without_project_manager(env) -> None:
    # The seeded company has no project-manager, so a plan must be refused
    # instead of inventing one; this protects the dependency contract.
    api = env
    response = api.post(
        "/api/orchestration/plans",
        json={"title": "خطة اختبار", "description": "وصف"},
    )
    assert response.status_code == 409
    assert "project-manager" in response.json()["detail"]
