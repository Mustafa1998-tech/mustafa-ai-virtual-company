from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app.database.db import SessionLocal
from app.database.models import Task, TaskDependency, utcnow

logger = logging.getLogger(__name__)

# Statuses that mean "not runnable yet" rather than "actively working".
WAITING_STATUSES = {"blocked", "scheduled", "dependency_failed"}
TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
DEPENDENCY_FAILED_STATUSES = {"failed", "cancelled"}


class SchedulerError(ValueError):
    pass


def _as_aware(value: datetime | None) -> datetime | None:
    """SQLite drops tzinfo; treat stored datetimes as UTC consistently."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class TaskScheduler:
    """Real dependency graph and time-based promotion for tasks.

    A task may only run when every dependency is ``completed``. Tasks waiting
    on dependencies stay ``blocked``; tasks with a future ``scheduled_at`` stay
    ``scheduled``; when a dependency fails, dependents become
    ``dependency_failed`` so they are not silently released.
    """

    # ------------------------------------------------------------- primitives
    @staticmethod
    def _dependency_ids(db, task_id: str) -> list[str]:
        return list(
            db.scalars(
                select(TaskDependency.depends_on_task_id).where(
                    TaskDependency.task_id == task_id
                )
            ).all()
        )

    @staticmethod
    def _dependents(db, task_id: str) -> list[Task]:
        return list(
            db.scalars(
                select(Task)
                .join(TaskDependency, TaskDependency.task_id == Task.id)
                .where(TaskDependency.depends_on_task_id == task_id)
            ).all()
        )

    @staticmethod
    def _dependencies(db, task_id: str) -> list[Task]:
        return list(
            db.scalars(
                select(Task)
                .join(
                    TaskDependency,
                    TaskDependency.depends_on_task_id == Task.id,
                )
                .where(TaskDependency.task_id == task_id)
            ).all()
        )

    def _would_cycle(self, db, task_id: str, depends_on_task_id: str) -> bool:
        # ``task`` depends on ``dep``. A cycle exists when ``dep`` already
        # depends, directly or transitively, on ``task``.
        stack = [depends_on_task_id]
        seen: set[str] = set()
        while stack:
            current = stack.pop()
            if current == task_id:
                return True
            if current in seen:
                continue
            seen.add(current)
            stack.extend(self._dependency_ids(db, current))
        return False

    # --------------------------------------------------------------- mutation
    def add_dependency(self, task_id: str, depends_on_task_id: str) -> dict[str, Any]:
        if task_id == depends_on_task_id:
            raise SchedulerError("لا يمكن ربط المهمة بنفسها كاعتمادية")
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            dependency = db.get(Task, depends_on_task_id)
            if not task or not dependency:
                raise SchedulerError("المهمة أو الاعتمادية غير موجودة")
            if task.status in TERMINAL_STATUSES:
                raise SchedulerError("لا يمكن تعديل اعتماديات مهمة منتهية")
            if self._would_cycle(db, task_id, depends_on_task_id):
                raise SchedulerError("الاعتمادية تُنشئ حلقة دائرية بين المهام")
            existing = db.scalars(
                select(TaskDependency).where(
                    TaskDependency.task_id == task_id,
                    TaskDependency.depends_on_task_id == depends_on_task_id,
                )
            ).first()
            if existing is None:
                db.add(
                    TaskDependency(
                        task_id=task_id, depends_on_task_id=depends_on_task_id
                    )
                )
            db.flush()
            self._evaluate(db, task)
            db.commit()
            return {
                "task_id": task_id,
                "depends_on_task_id": depends_on_task_id,
                "status": task.status,
            }

    def remove_dependency(self, task_id: str, depends_on_task_id: str) -> bool:
        with SessionLocal() as db:
            row = db.scalars(
                select(TaskDependency).where(
                    TaskDependency.task_id == task_id,
                    TaskDependency.depends_on_task_id == depends_on_task_id,
                )
            ).first()
            if row is None:
                return False
            db.delete(row)
            db.flush()
            task = db.get(Task, task_id)
            if task is not None:
                self._evaluate(db, task)
            db.commit()
            return True

    def schedule_task(
        self, task_id: str, scheduled_at: datetime | None
    ) -> dict[str, Any]:
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            if not task:
                raise SchedulerError("المهمة غير موجودة")
            if task.status in TERMINAL_STATUSES:
                raise SchedulerError("لا يمكن جدولة مهمة منتهية")
            task.scheduled_at = scheduled_at
            self._evaluate(db, task)
            db.commit()
            return {
                "task_id": task_id,
                "scheduled_at": task.scheduled_at.isoformat() if task.scheduled_at else None,
                "status": task.status,
            }

    # -------------------------------------------------------------- evaluation
    def _evaluate(self, db, task: Task) -> bool:
        """Recompute a waiting task's status. Returns True when it changed."""
        if task.status in {"running", "awaiting_approval"} | TERMINAL_STATUSES:
            return False
        dependencies = self._dependencies(db, task.id)
        scheduled = _as_aware(task.scheduled_at)
        if not dependencies and scheduled is None:
            return False

        previous = task.status
        failing = [d for d in dependencies if d.status in DEPENDENCY_FAILED_STATUSES]
        if failing:
            task.status = "dependency_failed"
            task.error = (
                "اعتمادية فاشلة أو ملغاة: "
                + "، ".join(f"{d.title} ({d.status})" for d in failing[:4])
            )
        elif all(d.status == "completed" for d in dependencies):
            if scheduled is not None and scheduled > utcnow():
                task.status = "scheduled"
                task.error = ""
            else:
                task.status = "queued"
                task.error = ""
        else:
            task.status = "scheduled" if scheduled is not None and scheduled > utcnow() else "blocked"
            task.error = ""
        return task.status != previous

    def evaluate_now(self, task_id: str) -> str:
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            if not task:
                raise SchedulerError("المهمة غير موجودة")
            self._evaluate(db, task)
            db.commit()
            return task.status

    # ------------------------------------------------------------------- hooks
    def on_task_completed(self, task_id: str) -> list[str]:
        """Promote dependents that are now fully unblocked."""
        return self._release_dependents(task_id)

    def on_task_failed(self, task_id: str) -> list[str]:
        """Mark dependents as dependency-failed (never silently run them)."""
        with SessionLocal() as db:
            affected: list[str] = []
            for dependent in self._dependents(db, task_id):
                if dependent.status in TERMINAL_STATUSES | {"running"}:
                    continue
                if self._evaluate(db, dependent):
                    affected.append(dependent.id)
            db.commit()
            return affected

    def reevaluate_dependents(self, task_id: str) -> list[str]:
        return self._release_dependents(task_id)

    def _release_dependents(self, task_id: str) -> list[str]:
        with SessionLocal() as db:
            ready: list[str] = []
            for dependent in self._dependents(db, task_id):
                if dependent.status in TERMINAL_STATUSES | {"running"}:
                    continue
                if self._evaluate(db, dependent) and dependent.status == "queued":
                    ready.append(dependent.id)
            db.commit()
            return ready

    def tick(self) -> list[str]:
        """Periodic pass: promote due schedules and newly-unblocked tasks."""
        with SessionLocal() as db:
            rows = db.scalars(
                select(Task).where(Task.status.in_(WAITING_STATUSES))
            ).all()
            ready: list[str] = []
            for task in rows:
                if self._evaluate(db, task) and task.status == "queued":
                    ready.append(task.id)
            db.commit()
            return ready

    # ---------------------------------------------------------------- reading
    def dependencies(self, task_id: str) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            rows = self._dependencies(db, task_id)
            return [self._summary(row) for row in rows]

    def dependents(self, task_id: str) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            rows = self._dependents(db, task_id)
            return [self._summary(row) for row in rows]

    @staticmethod
    def _summary(task: Task) -> dict[str, Any]:
        return {
            "id": task.id,
            "title": task.title,
            "status": task.status,
            "assigned_to": task.assigned_to,
            "scheduled_at": task.scheduled_at.isoformat() if task.scheduled_at else None,
        }

    def cancel_pending(self, task_id: str, reason: str) -> bool:
        """Cancel a task that has not started (blocked/scheduled)."""
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            if not task or task.status not in WAITING_STATUSES:
                return False
            task.status = "cancelled"
            task.error = reason[:4000]
            task.completed_at = utcnow()
            for dependent in self._dependents(db, task_id):
                if dependent.status not in TERMINAL_STATUSES:
                    dependent.status = "dependency_failed"
                    dependent.error = f"أُلغيت الاعتمادية: {task.title}"[:4000]
            db.commit()
            return True
