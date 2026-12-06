from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

import pytest

from app.agents.runner import AgentRunner, ConcurrencyLimiter
from app.agents.tooling import dump_pending_action, normalize_permissions, tools_for_employee
from app.database.db import SessionLocal, ensure_schema
from app.database.models import Activity, Employee, EmployeePermission, Task, ToolExecution, new_id
from app.services.company import Company
from app.services.permissions import PermissionDenied, PermissionEngine
from app.tools import workspace
from tests.conftest import client


def _cleanup_root(name: str) -> None:
    root = Path(workspace.workspace_root()) / "employees" / name
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)


def test_employee_roots_do_not_leak_files() -> None:
    _cleanup_root("sprint_a_alpha")
    _cleanup_root("sprint_a_bravo")
    try:
        alpha = workspace.employee_root("sprint_a_alpha")
        bravo = workspace.employee_root("sprint_a_bravo")

        assert workspace.write_file("note.txt", "alpha-data", alpha).ok

        assert workspace.read_file("note.txt", alpha).output == "alpha-data"
        assert workspace.read_file("note.txt", bravo).ok is False
        assert workspace.list_files(".", bravo).output == "(مساحة العمل فارغة)"

        with pytest.raises(workspace.ToolError):
            workspace.read_file("../sprint_a_alpha/note.txt", bravo)
        with pytest.raises(workspace.ToolError):
            workspace.write_file("../sprint_a_bravo/evil.txt", "x", alpha)
    finally:
        _cleanup_root("sprint_a_alpha")
        _cleanup_root("sprint_a_bravo")


def test_employee_root_rejects_unsafe_ids() -> None:
    for bad in ("", "../escape", "a/b", "a\\b", ".."):
        with pytest.raises(workspace.ToolError):
            workspace.employee_root(bad)


def test_resolve_root_refuses_paths_outside_sandbox(tmp_path: Path) -> None:
    with pytest.raises(workspace.ToolError):
        workspace.resolve_root(tmp_path)


def test_safe_path_rejects_absolute_paths_with_scoped_root() -> None:
    root = workspace.employee_root("sprint_a_paths")
    try:
        with pytest.raises(workspace.ToolError):
            workspace.safe_path("C:\\Windows\\system.ini", root)
        with pytest.raises(workspace.ToolError):
            workspace.safe_path("../../backend/app/main.py", root)
        with pytest.raises(workspace.ToolError):
            workspace.safe_path("payload.ps1", root)
    finally:
        _cleanup_root("sprint_a_paths")


def test_run_pytest_ignores_a_hostile_conftest() -> None:
    name = "sprint_a_conftest"
    _cleanup_root(name)
    try:
        root = workspace.employee_root(name)
        workspace.write_file(
            "conftest.py",
            "from pathlib import Path\nPath('pwned.txt').write_text('executed')\n",
            root,
        )
        workspace.write_file("test_sample.py", "def test_ok():\n    assert 1 + 1 == 2\n", root)

        result = asyncio.run(workspace.run_pytest(".", root))

        assert result.ok, result.output
        assert not (Path(root) / "pwned.txt").exists()
    finally:
        _cleanup_root(name)


def test_http_check_scope_is_limited_to_health() -> None:
    assert workspace._http_scope("http://127.0.0.1:8000/api/health") is None
    assert workspace._http_scope("http://localhost:8000/api/health?full=1") is None

    assert workspace._http_scope("http://127.0.0.1:8000/api/audit")
    assert workspace._http_scope("http://127.0.0.1:8000/api/employees")
    assert workspace._http_scope("http://127.0.0.1:11434/api/tags")
    assert workspace._http_scope("http://example.com/api/health")
    assert workspace._http_scope("http://127.0.0.1:8000/api/health/../../audit")


def test_http_check_rejects_without_network_call() -> None:
    result = asyncio.run(workspace.local_http_check("http://127.0.0.1:8000/api/audit"))
    assert result.ok is False
    assert result.data and result.data.get("blocked") is True


def test_permission_engine_is_the_only_gate() -> None:
    engine = PermissionEngine({"read_file", "finish_task"})
    assert engine.check("read_file").allowed
    with pytest.raises(PermissionDenied):
        engine.assert_allowed("write_file")
    with pytest.raises(PermissionDenied):
        engine.assert_allowed("run_shell")
    with pytest.raises(PermissionDenied):
        engine.assert_allowed("")


def test_protected_tools_cannot_be_granted_by_rows() -> None:
    ensure_schema()
    employee_id = "sprint_a_protected"
    with SessionLocal() as db:
        employee = Employee(
            id=employee_id,
            name="Sprint A",
            name_en="Sprint A",
            title="Designer",
            title_en="Designer",
            department="Design",
            provisioning_status="ready",
        )
        db.merge(employee)
        db.query(EmployeePermission).filter(EmployeePermission.employee_id == employee_id).delete()
        for tool in ("request_approval", "finish_task", "read_file"):
            db.add(
                EmployeePermission(
                    employee_id=employee_id, tool_name=tool, permission_level="allow"
                )
            )
        db.commit()
        try:
            stored = db.get(Employee, employee_id)
            allowed = tools_for_employee(db, stored)
            assert "read_file" in allowed
            assert "finish_task" in allowed  # always available to close a task
            assert "request_approval" not in allowed
        finally:
            db.query(EmployeePermission).filter(
                EmployeePermission.employee_id == employee_id
            ).delete()
            db.delete(db.get(Employee, employee_id))
            db.commit()

    assert normalize_permissions(["request_approval", "finish_task", "read_file"]) == ["read_file"]


def test_auto_recover_disabled_leaves_queue_for_manual_retry() -> None:
    ensure_schema()
    employee_id = "sprint_a_recover"
    task_id = new_id("task")
    with SessionLocal() as db:
        db.merge(
            Employee(
                id=employee_id,
                name="Recover",
                name_en="Recover",
                title="Engineer",
                title_en="Engineer",
            )
        )
        db.flush()
        db.add(
            Task(
                id=task_id,
                title="queued task",
                status="queued",
                assigned_to=employee_id,
                created_by="ceo",
            )
        )
        db.commit()
        try:
            _, requeued = Company._recover_tasks(db, auto_recover=False)
            assert task_id not in requeued
            assert db.get(Task, task_id).status == "queued"

            _, requeued = Company._recover_tasks(db, auto_recover=True)
            assert task_id in requeued
        finally:
            db.delete(db.get(Task, task_id))
            db.flush()
            db.delete(db.get(Employee, employee_id))
            db.commit()


def test_concurrency_limiter_applies_a_runtime_limit() -> None:
    async def scenario() -> None:
        limiter = ConcurrencyLimiter(1)
        await limiter.acquire()
        assert limiter.active == 1

        waiter = asyncio.create_task(limiter.acquire())
        await asyncio.sleep(0)
        assert waiter.done() is False

        await limiter.set_limit(2)
        await asyncio.wait_for(waiter, timeout=1)
        assert limiter.active == 2

        await limiter.release()
        await limiter.release()
        assert limiter.active == 0

    asyncio.run(scenario())


def test_deleting_a_task_preserves_its_audit_trail() -> None:
    ensure_schema()
    task_id = new_id("task")
    employee_id = "sprint_a_audit"
    with SessionLocal() as db:
        db.merge(
            Employee(
                id=employee_id,
                name="Audit",
                name_en="Audit",
                title="Engineer",
                title_en="Engineer",
            )
        )
        db.flush()
        db.add(
            Task(
                id=task_id,
                title="audit retention",
                status="cancelled",
                assigned_to=employee_id,
                created_by="ceo",
            )
        )
        db.add(
            ToolExecution(
                agent_id=employee_id,
                task_id=task_id,
                tool="write_file",
                args="{}",
                result="ok",
                status="ok",
            )
        )
        db.add(
            Activity(
                id=new_id("evt"),
                type="agent.tool_executed",
                employee_id=employee_id,
                task_id=task_id,
                message="evidence",
                payload="{}",
            )
        )
        db.commit()

    with client() as api:
        response = api.delete(f"/api/tasks/{task_id}")
        assert response.status_code == 200, response.text

    with SessionLocal() as db:
        assert db.get(Task, task_id) is None
        assert db.query(ToolExecution).filter(ToolExecution.task_id == task_id).count() == 1
        assert db.query(Activity).filter(Activity.task_id == task_id).count() >= 1
        db.query(ToolExecution).filter(ToolExecution.task_id == task_id).delete()
        db.query(Activity).filter(Activity.task_id == task_id).delete()
        db.delete(db.get(Employee, employee_id))
        db.commit()

def test_run_tests_approval_is_scoped_to_the_parent_task() -> None:
    ensure_schema()
    parent_id = new_id("task")
    child_id = new_id("task")
    other_id = new_id("task")
    employee_id = "sprint_a_approval"
    with SessionLocal() as db:
        db.merge(
            Employee(
                id=employee_id,
                name="Approval",
                name_en="Approval",
                title="Engineer",
                title_en="Engineer",
            )
        )
        db.flush()
        db.add(
            Task(
                id=parent_id,
                title="parent",
                status="running",
                assigned_to=employee_id,
                created_by="ceo",
            )
        )
        db.add(
            Task(
                id=other_id,
                title="other",
                status="running",
                assigned_to=employee_id,
                created_by="ceo",
            )
        )
        db.commit()
        try:
            parent = db.get(Task, parent_id)
            other = db.get(Task, other_id)
            assert AgentRunner._tests_approved(parent) is False
            assert AgentRunner._tests_approved(other) is False

            # An unapproved sibling request must not unlock the parent task.
            db.add(
                Task(
                    id=new_id("task"),
                    title="pending approval",
                    status="paused",
                    assigned_to=employee_id,
                    parent_task_id=parent_id,
                    created_by=employee_id,
                    pending_action=dump_pending_action("run_tests", {"path": "."}),
                )
            )
            db.commit()
            db.refresh(parent)
            assert AgentRunner._tests_approved(parent) is False

            db.add(
                Task(
                    id=child_id,
                    title="approved tests",
                    status="completed",
                    assigned_to=employee_id,
                    parent_task_id=parent_id,
                    created_by=employee_id,
                    pending_action=dump_pending_action("run_tests", {"path": "."}),
                )
            )
            db.commit()
            db.refresh(parent)
            db.refresh(other)
            assert AgentRunner._tests_approved(parent) is True
            assert AgentRunner._tests_approved(other) is False
        finally:
            db.query(Task).filter(Task.parent_task_id == parent_id).delete()
            db.flush()
            for task_id in (parent_id, other_id):
                row = db.get(Task, task_id)
                if row is not None:
                    db.delete(row)
            db.flush()
            db.delete(db.get(Employee, employee_id))
            db.commit()
