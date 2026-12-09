from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, TYPE_CHECKING

from sqlalchemy import select

from app.agents.tooling import resolve_assignee
from app.database.db import SessionLocal
from app.database.models import (
    Employee,
    Task,
    Workflow,
    WorkflowRun,
    WorkflowStepRun,
    utcnow,
)
from app.workflows.templates import template_by_key, templates

if TYPE_CHECKING:  # pragma: no cover
    from app.services.company import Company

logger = logging.getLogger(__name__)


class WorkflowError(ValueError):
    pass


RUN_TERMINAL = {"completed", "failed", "cancelled"}
STEP_TERMINAL = {"completed", "failed", "skipped", "cancelled"}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class WorkflowEngine:
    """Separate workflow execution layer built on real tasks and dependencies.

    The engine never invents employees or results: every step creates a real
    ``Task`` assigned to a resolved employee, and step completion is derived
    from the task's stored status. Execution itself stays owned by the
    AgentRunner and scheduling/dependencies stay owned by ``TaskScheduler``.
    """

    def __init__(self, company: "Company") -> None:
        self.company = company

    # ------------------------------------------------------------ definitions
    @staticmethod
    def templates() -> list[dict[str, Any]]:
        return templates()

    @staticmethod
    def _validate_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not steps:
            raise WorkflowError("سير العمل يحتاج خطوة واحدة على الأقل")
        cleaned: list[dict[str, Any]] = []
        keys: list[str] = []
        for raw in steps:
            key = str(raw.get("key") or "").strip()
            title = str(raw.get("title") or "").strip()
            role = str(raw.get("role") or "").strip()
            if not key or not title or not role:
                raise WorkflowError("كل خطوة تحتاج key وtitle وrole")
            if key in keys:
                raise WorkflowError(f"مفتاح خطوة مكرر: {key}")
            keys.append(key)
            cleaned.append(
                {
                    "key": key,
                    "title": title[:240],
                    "role": role[:120],
                    "description": str(raw.get("description") or ""),
                    "acceptance": str(raw.get("acceptance") or ""),
                    "depends_on": [str(item) for item in (raw.get("depends_on") or [])],
                }
            )
        known = set(keys)
        for step in cleaned:
            for dependency in step["depends_on"]:
                if dependency == step["key"]:
                    raise WorkflowError(f"الخطوة {step['key']} تعتمد على نفسها")
                if dependency not in known:
                    raise WorkflowError(
                        f"الخطوة {step['key']} تعتمد على خطوة غير معروفة: {dependency}"
                    )
        # Cycle detection (DFS over dependency edges).
        graph = {step["key"]: list(step["depends_on"]) for step in cleaned}
        visiting: set[str] = set()
        done: set[str] = set()

        def visit(node: str) -> None:
            if node in done:
                return
            if node in visiting:
                raise WorkflowError("تعريف سير العمل يحتوي حلقة دائرية")
            visiting.add(node)
            for dependency in graph[node]:
                visit(dependency)
            visiting.remove(node)
            done.add(node)

        for key in graph:
            visit(key)
        return cleaned

    def create(
        self,
        *,
        name: str,
        description: str = "",
        steps: list[dict[str, Any]] | None = None,
        template_key: str = "custom",
        created_by: str = "ceo",
    ) -> dict[str, Any]:
        if steps is None:
            template = template_by_key(template_key)
            if template is None:
                raise WorkflowError(f"قالب سير عمل غير معروف: {template_key}")
            name = name or template["name"]
            description = description or template["description"]
            steps = template["steps"]
        cleaned = self._validate_steps(steps)
        with SessionLocal() as db:
            workflow = Workflow(
                name=name.strip()[:240] or "سير عمل",
                description=description,
                template_key=template_key or "custom",
                definition=json.dumps(cleaned, ensure_ascii=False),
                status="active",
                created_by=created_by,
            )
            db.add(workflow)
            db.commit()
            db.refresh(workflow)
            workflow_id = workflow.id
        return self.get_workflow(workflow_id)

    def ensure_template_workflow(self, template_key: str) -> dict[str, Any]:
        with SessionLocal() as db:
            existing = db.scalars(
                select(Workflow)
                .where(
                    Workflow.template_key == template_key,
                    Workflow.status == "active",
                )
                .order_by(Workflow.created_at)
            ).first()
            if existing is not None:
                return self.get_workflow(existing.id)
        return self.create(name="", template_key=template_key)

    # ---------------------------------------------------------------- reading
    def list_workflows(self, limit: int = 100) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            rows = db.scalars(
                select(Workflow).order_by(Workflow.created_at.desc()).limit(max(1, min(limit, 300)))
            ).all()
            return [self.workflow_dto(row) for row in rows]

    def get_workflow(self, workflow_id: str) -> dict[str, Any]:
        with SessionLocal() as db:
            row = db.get(Workflow, workflow_id)
            if not row:
                raise WorkflowError("سير العمل غير موجود")
            return self.workflow_dto(row)

    def delete_workflow(self, workflow_id: str) -> bool:
        with SessionLocal() as db:
            row = db.get(Workflow, workflow_id)
            if not row:
                return False
            active = db.scalars(
                select(WorkflowRun).where(
                    WorkflowRun.workflow_id == workflow_id,
                    WorkflowRun.status.in_(["pending", "running"]),
                )
            ).first()
            if active is not None:
                raise WorkflowError("لا يمكن حذف سير عمل له تشغيل نشط")
            db.delete(row)
            db.commit()
            return True

    def list_runs(
        self, *, workflow_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            query = select(WorkflowRun).order_by(WorkflowRun.created_at.desc()).limit(
                max(1, min(limit, 200))
            )
            if workflow_id:
                query = query.where(WorkflowRun.workflow_id == workflow_id)
            rows = db.scalars(query).all()
            return [self.run_dto(db, row, include_steps=False) for row in rows]

    def get_run(self, run_id: str) -> dict[str, Any]:
        with SessionLocal() as db:
            run = db.get(WorkflowRun, run_id)
            if not run:
                raise WorkflowError("تشغيل سير العمل غير موجود")
            return self.run_dto(db, run, include_steps=True)

    # -------------------------------------------------------------- execution
    def _resolve_role(self, db, role: str) -> Employee | None:
        employee = resolve_assignee(db, role)
        if employee is not None:
            return employee
        lowered = role.strip().lower()
        return db.scalars(
            select(Employee).where(
                Employee.archived.is_(False),
                (Employee.title_en.ilike(f"%{lowered}%"))
                | (Employee.title.ilike(f"%{role.strip()}%")),
            )
        ).first()

    def _resolve_roles(self, db, steps: list[dict[str, Any]]) -> dict[str, Employee]:
        resolved: dict[str, Employee] = {}
        missing: list[str] = []
        cache: dict[str, Employee | None] = {}
        for step in steps:
            role = step["role"]
            if role not in cache:
                cache[role] = self._resolve_role(db, role)
            employee = cache[role]
            if employee is None:
                if role not in missing:
                    missing.append(role)
            else:
                resolved[step["key"]] = employee
        if missing:
            raise WorkflowError(
                "لا يمكن تشغيل سير العمل؛ موظفون حقيقيون ناقصون: " + ", ".join(missing)
            )
        return resolved

    async def start_run(
        self,
        workflow_id: str,
        *,
        triggered_by: str = "ceo",
        context: str = "",
    ) -> dict[str, Any]:
        with SessionLocal() as db:
            workflow = db.get(Workflow, workflow_id)
            if not workflow:
                raise WorkflowError("سير العمل غير موجود")
            if workflow.status != "active":
                raise WorkflowError("سير العمل غير نشط")
            steps = self._validate_steps(json.loads(workflow.definition or "[]"))
            employees = self._resolve_roles(db, steps)
            run = WorkflowRun(
                workflow_id=workflow.id,
                status="running",
                triggered_by=triggered_by,
                context=context,
                started_at=utcnow(),
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            run_id = run.id
            workflow_name = workflow.name
            employee_map = {key: emp.id for key, emp in employees.items()}

        task_by_step: dict[str, str] = {}
        for step in steps:
            task = self.company.create_task(
                title=step["title"],
                description=(
                    f"سير عمل «{workflow_name}» — الخطوة {step['key']}.\n{step['description']}"
                ).strip(),
                acceptance=step["acceptance"],
                assigned_to=employee_map[step["key"]],
                created_by=triggered_by,
                priority=2,
                status="queued",
                workflow_run_id=run_id,
                workflow_step_key=step["key"],
            )
            task_by_step[step["key"]] = task.id

        with SessionLocal() as db:
            for step in steps:
                dependency_task_ids = [
                    task_by_step[key]
                    for key in step["depends_on"]
                    if key in task_by_step
                ]
                assert step["key"] in employee_map  # resolved above
                db.add(
                    WorkflowStepRun(
                        run_id=run_id,
                        step_key=step["key"],
                        title=step["title"],
                        employee_id=employee_map[step["key"]],
                        task_id=task_by_step[step["key"]],
                        status="pending",
                        depends_on=json.dumps(step["depends_on"], ensure_ascii=False),
                    )
                )
            db.commit()
        for step in steps:
            for dependency in step["depends_on"]:
                if dependency in task_by_step:
                    self.company.scheduler.add_dependency(
                        task_by_step[step["key"]], task_by_step[dependency]
                    )

        for step in steps:
            task_id = task_by_step[step["key"]]
            with SessionLocal() as db:
                task = db.get(Task, task_id)
                if task is not None and task.status == "queued":
                    self.company.enqueue(task_id)

        await self.company.publish(
            {
                "type": "workflow.started",
                "message": f"بدأ سير العمل: {workflow_name}",
                "data": {
                    "run_id": run_id,
                    "workflow_id": workflow_id,
                    "steps": [
                        {"key": key, "task_id": task_id}
                        for key, task_id in task_by_step.items()
                    ],
                },
            }
        )
        return self.get_run(run_id)

    async def start_template_run(
        self,
        template_key: str,
        *,
        triggered_by: str = "ceo",
        context: str = "",
    ) -> dict[str, Any]:
        if template_by_key(template_key) is None:
            raise WorkflowError(f"قالب سير عمل غير معروف: {template_key}")
        workflow = self.ensure_template_workflow(template_key)
        return await self.start_run(
            workflow["id"], triggered_by=triggered_by, context=context
        )

    async def cancel_run(self, run_id: str, note: str = "") -> dict[str, Any]:
        with SessionLocal() as db:
            run = db.get(WorkflowRun, run_id)
            if not run:
                raise WorkflowError("تشغيل سير العمل غير موجود")
            if run.status in RUN_TERMINAL:
                raise WorkflowError("تشغيل سير العمل منتهٍ بالفعل")
            steps = db.scalars(
                select(WorkflowStepRun).where(WorkflowStepRun.run_id == run_id)
            ).all()
            targets = [
                (step.id, step.task_id)
                for step in steps
                if step.status not in STEP_TERMINAL and step.task_id
            ]
        for step_id, task_id in targets:
            with SessionLocal() as db:
                task = db.get(Task, task_id) if task_id else None
                task_status = task.status if task else ""
            if task_status in {"queued", "running", "awaiting_approval"}:
                await self.company.runner.cancel(task_id)
            elif task_status in {"blocked", "scheduled", "dependency_failed"}:
                self.company.scheduler.cancel_pending(
                    task_id, note or "أُلغي تشغيل سير العمل"
                )
            with SessionLocal() as db:
                step = db.get(WorkflowStepRun, step_id)
                if step is not None and step.status not in STEP_TERMINAL:
                    step.status = "cancelled"
                    step.error = note[:2000]
                    step.completed_at = utcnow()
                db.commit()
        with SessionLocal() as db:
            run = db.get(WorkflowRun, run_id)
            run.status = "cancelled"
            run.error = note[:2000]
            run.completed_at = utcnow()
            db.commit()
        await self.company.publish(
            {
                "type": "workflow.cancelled",
                "message": f"أُلغي تشغيل سير العمل {run_id}",
                "data": {"run_id": run_id, "note": note},
            }
        )
        return self.get_run(run_id)

    # --------------------------------------------------------------- lifecycle
    async def handle_task_completed(self, task_id: str) -> None:
        await self._sync_task(task_id, "completed")

    async def handle_task_failed(self, task_id: str) -> None:
        await self._sync_task(task_id, "failed")

    async def handle_task_cancelled(self, task_id: str) -> None:
        await self._sync_task(task_id, "cancelled")

    async def _sync_task(self, task_id: str, outcome: str) -> None:
        with SessionLocal() as db:
            step = db.scalars(
                select(WorkflowStepRun).where(WorkflowStepRun.task_id == task_id)
            ).first()
            if step is None:
                return
            run = db.get(WorkflowRun, step.run_id)
            task = db.get(Task, task_id)
            if step.status in STEP_TERMINAL and run and run.status in RUN_TERMINAL:
                return
            now = utcnow()
            step.status = outcome
            step.completed_at = now
            if outcome == "completed":
                step.result = (task.result if task else "")[:8000]
                step.error = ""
            else:
                step.error = (task.error if task else "")[:4000]
            related = db.scalars(
                select(WorkflowStepRun).where(WorkflowStepRun.run_id == step.run_id)
            ).all()
            if run is not None:
                if outcome == "completed" and all(
                    item.status == "completed" for item in related
                ):
                    run.status = "completed"
                    run.completed_at = now
                elif outcome == "failed":
                    run.status = "failed"
                    run.error = step.error
                    run.completed_at = now
                    for item in related:
                        if item.status not in STEP_TERMINAL:
                            item.status = "skipped"
                            item.completed_at = now
                elif outcome == "cancelled":
                    run.status = "cancelled"
                    run.completed_at = now
                    for item in related:
                        if item.status not in STEP_TERMINAL:
                            item.status = "skipped"
                            item.completed_at = now
            db.commit()
        if run is not None:
            await self.company.publish(
                {
                    "type": f"workflow.{outcome}",
                    "task_id": task_id,
                    "message": f"سير العمل {run.status}: خطوة {step.step_key}",
                    "data": {"run_id": step.run_id, "step_key": step.step_key},
                }
            )

    # -------------------------------------------------------------------- DTOs
    def workflow_dto(self, row: Workflow) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "description": row.description,
            "template_key": row.template_key,
            "status": row.status,
            "created_by": row.created_by,
            "steps": json.loads(row.definition or "[]"),
            "created_at": _iso(row.created_at),
            "updated_at": _iso(row.updated_at),
        }

    def run_dto(
        self, db, run: WorkflowRun, *, include_steps: bool
    ) -> dict[str, Any]:
        workflow = db.get(Workflow, run.workflow_id)
        data: dict[str, Any] = {
            "id": run.id,
            "workflow_id": run.workflow_id,
            "workflow_name": workflow.name if workflow else "",
            "template_key": workflow.template_key if workflow else "",
            "status": run.status,
            "triggered_by": run.triggered_by,
            "context": run.context,
            "error": run.error,
            "started_at": _iso(run.started_at),
            "completed_at": _iso(run.completed_at),
            "created_at": _iso(run.created_at),
        }
        if include_steps:
            steps = db.scalars(
                select(WorkflowStepRun)
                .where(WorkflowStepRun.run_id == run.id)
                .order_by(WorkflowStepRun.created_at)
            ).all()
            data["steps"] = [self.step_dto(db, step) for step in steps]
        return data

    def step_dto(self, db, step: WorkflowStepRun) -> dict[str, Any]:
        employee = db.get(Employee, step.employee_id) if step.employee_id else None
        task = db.get(Task, step.task_id) if step.task_id else None
        return {
            "id": step.id,
            "step_key": step.step_key,
            "title": step.title,
            "employee_id": step.employee_id,
            "employee_name": employee.name if employee else "",
            "task_id": step.task_id,
            "task_title": task.title if task else "",
            "task_status": task.status if task else "",
            "status": step.status,
            "depends_on": json.loads(step.depends_on or "[]"),
            "result": step.result,
            "error": step.error,
            "started_at": _iso(step.started_at),
            "completed_at": _iso(step.completed_at),
        }
