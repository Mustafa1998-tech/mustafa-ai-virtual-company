from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select

from app.agents.prompts import EMPLOYEE_SEED, ROLE_PROMPTS
from app.config import AGENT_MAX_CONCURRENCY, PREFERRED_MODELS
from app.database.db import SessionLocal, ensure_schema
from app.database.models import (
    Activity,
    Base,
    Employee,
    Meeting,
    Message,
    SystemState,
    Task,
    ToolExecution,
    new_id,
    utcnow,
)
from app.events.bus import bus, event
from app.services.ollama import OllamaError, ollama

logger = logging.getLogger(__name__)

WORKING_STATUSES = {"working", "thinking", "typing", "talking", "walking", "meeting"}


class Company:
    """Owns company state, agents, the task queue, events and controls."""

    def __init__(self) -> None:
        self.paused = False
        self.stopped = False
        self.pause_event = asyncio.Event()
        self.pause_event.set()
        self._ollama_cache: dict[str, Any] | None = None
        self._ollama_cache_at: float = 0.0
        self._models: list[dict[str, Any]] = []
        self.runner = None  # set in init to avoid circular import

    # ------------------------------------------------------------------ setup
    async def init(self) -> None:
        from app.agents.runner import AgentRunner  # local import avoids cycle

        ensure_schema()

        health = await ollama.health()
        detected: list[str] = []
        if health.get("connected"):
            try:
                models = await ollama.list_models()
                detected = [m["name"] for m in models]
                self._models = models
            except OllamaError as exc:
                logger.warning("Model discovery failed: %s", exc)

        preferred = next((m for m in PREFERRED_MODELS if m in detected), detected[0] if detected else "")
        fast = "qwen2.5:3b" if "qwen2.5:3b" in detected else preferred
        with SessionLocal() as db:
            existing = db.scalars(select(Employee)).all()
            if not existing:
                for seed in EMPLOYEE_SEED:
                    employee = Employee(
                        id=seed["id"],
                        name=seed["name"],
                        name_en=seed["name_en"],
                        title=seed["title"],
                        title_en=seed["title_en"],
                        model=preferred if seed["model_role"] == "preferred" else fast,
                        system_prompt=ROLE_PROMPTS.get(seed["id"], ""),
                        responsibilities=json.dumps(seed["responsibilities"], ensure_ascii=False),
                        status="idle",
                        animation_state="idle",
                        online=True,
                        location="desk",
                        avatar_key=seed["avatar_key"],
                        desk_x=seed["desk_x"],
                        desk_y=0.0,
                        desk_z=seed["desk_z"],
                        facing=seed["facing"],
                    )
                    db.add(employee)
                db.commit()
                logger.info("Seeded four employees with models preferred=%s fast=%s", preferred, fast)
            else:
                # Repair stale model selections after someone uninstalls a model.
                if detected:
                    for employee in existing:
                        if employee.model not in detected:
                            employee.model = preferred if employee.id in {"ceo-assistant", "cto"} else fast
                # A fresh server run means agents are online and idle.
                for employee in existing:
                    employee.online = True
                    if employee.status in {"offline", "error"}:
                        employee.status = "idle"
                    if employee.animation_state in {"offline", "error"}:
                        employee.animation_state = "idle"
                    employee.current_task_id = None
                db.commit()
            self._set_system(db, "paused", "false")
            self._set_system(db, "stopped", "false")

        self.runner = AgentRunner(self)
        self.paused = False
        self.stopped = False
        self.pause_event.set()
        await self.publish(event("agent.online", message="تم الاتصال بشركة Mustafa AI Virtual Company"))

    # -------------------------------------------------------------- persistence
    @staticmethod
    def _set_system(db, key: str, value: str) -> None:
        row = db.get(SystemState, key)
        if row:
            row.value = value
        else:
            db.add(SystemState(key=key, value=value))
        db.commit()

    # ------------------------------------------------------------------ events
    async def publish(self, payload: dict[str, Any]) -> None:
        try:
            with SessionLocal() as db:
                activity = Activity(
                    id=new_id("evt"),
                    type=payload.get("type", "unknown"),
                    employee_id=payload.get("employee_id"),
                    task_id=payload.get("task_id"),
                    message=payload.get("message", ""),
                    payload=json.dumps(payload.get("data") or {}, ensure_ascii=False, default=str),
                )
                db.add(activity)
                db.commit()
        except Exception:  # pragma: no cover - logging must not break work
            logger.exception("Failed to persist activity")
        await bus.publish(payload)

    async def set_state(
        self,
        employee_id: str,
        *,
        status: str | None = None,
        animation: str | None = None,
        location: str | None = None,
        current_task_id: str | None | object = ...,
        online: bool | None = None,
    ) -> None:
        with SessionLocal() as db:
            employee = db.get(Employee, employee_id)
            if not employee:
                return
            if status is not None:
                employee.status = status
            if animation is not None:
                employee.animation_state = animation
            if location is not None:
                employee.location = location
            if current_task_id is not ...:
                employee.current_task_id = current_task_id  # type: ignore[assignment]
            if online is not None:
                employee.online = online
            db.commit()
            data = {
                "status": employee.status,
                "animation_state": employee.animation_state,
                "current_task_id": employee.current_task_id,
                "location": employee.location,
                "online": employee.online,
            }
        await self.publish(
            event(
                "agent.status",
                employee_id=employee_id,
                task_id=data["current_task_id"],
                data=data,
            )
        )

    # ------------------------------------------------------------------ models
    async def refresh_ollama(self) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        now = loop.time()
        if self._ollama_cache and now - self._ollama_cache_at < 5.0:
            return self._ollama_cache
        health = await ollama.health()
        models: list[dict[str, Any]] = []
        if health.get("connected"):
            try:
                models = await ollama.list_models()
                self._models = models
            except OllamaError as exc:
                logger.warning("Could not list models: %s", exc)
        self._ollama_cache = {"ollama": health, "models": models}
        self._ollama_cache_at = now
        return self._ollama_cache

    # ------------------------------------------------------------------- tasks
    def create_task(
        self,
        *,
        title: str,
        description: str = "",
        assigned_to: str | None,
        created_by: str = "ceo",
        acceptance: str = "",
        parent_task_id: str | None = None,
        priority: int = 2,
        status: str = "queued",
    ) -> Task:
        with SessionLocal() as db:
            employee = db.get(Employee, assigned_to) if assigned_to else None
            if assigned_to and not employee:
                raise ValueError(f"Unknown employee: {assigned_to}")
            task = Task(
                title=title.strip()[:240],
                description=description,
                acceptance=acceptance,
                assigned_to=assigned_to,
                created_by=created_by,
                parent_task_id=parent_task_id,
                priority=priority,
                status=status,
                model=employee.model if employee else "",
            )
            db.add(task)
            db.commit()
            db.refresh(task)
            task_id = task.id
            employee_name = employee.name if employee else ""
        return task

    def enqueue(self, task_id: str) -> None:
        if self.runner:
            self.runner.schedule(task_id)

    async def assign_task(self, task: Task, *, message: str) -> None:
        if task.assigned_to:
            await self.publish(
                event(
                    "agent.task_assigned",
                    employee_id=task.assigned_to,
                    task_id=task.id,
                    message=message or f"تم إسناد مهمة جديدة: {task.title}",
                    data={"title": task.title, "assigned_to": task.assigned_to},
                )
            )
        self.enqueue(task.id)

    async def create_mission(self, title: str, description: str, acceptance: str = "") -> Task:
        task = self.create_task(
            title=title,
            description=description,
            acceptance=acceptance,
            assigned_to="ceo-assistant",
            created_by="ceo",
            priority=1,
        )
        with SessionLocal() as db:
            db.query(Employee).filter(Employee.id == "ceo-assistant").update(
                {"status": "walking", "animation_state": "walking", "current_task_id": task.id},
            )
            db.commit()
        await self.publish(
            event(
                "agent.task_assigned",
                employee_id="ceo-assistant",
                task_id=task.id,
                message=f"توجيه جديد من المدير التنفيذي: {title}",
                data={"title": title, "assigned_to": "ceo-assistant", "from_ceo": True},
            )
        )
        self.enqueue(task.id)
        return task

    # ------------------------------------------------------------------ control
    async def pause(self) -> None:
        self.paused = True
        self.pause_event.clear()
        with SessionLocal() as db:
            db.query(SystemState).filter(SystemState.key == "paused").update({"value": "true"})
            db.commit()
            employees = db.scalars(select(Employee).where(Employee.online.is_(True))).all()
            for employee in employees:
                if employee.status in WORKING_STATUSES:
                    employee.status = "waiting"
                    employee.animation_state = "idle"
            db.commit()
        for employee_id in [e.id for e in employees]:
            await self.set_state(employee_id, status="waiting" if employee_id else None, animation="idle")
        await self.publish(event("system.paused", message="تم إيقاف جميع الوكلاء مؤقتاً"))

    async def resume(self) -> None:
        self.paused = False
        self.stopped = False
        self.pause_event.set()
        with SessionLocal() as db:
            db.query(SystemState).filter(SystemState.key == "paused").update({"value": "false"})
            db.query(SystemState).filter(SystemState.key == "stopped").update({"value": "false"})
            employees = db.scalars(select(Employee)).all()
            for employee in employees:
                employee.online = True
                if employee.status in {"waiting", "offline", "error"}:
                    employee.status = "idle"
                    employee.animation_state = "idle"
            db.commit()
        for employee in employees:
            await self.set_state(employee.id, online=True)
        await self.publish(event("system.resumed", message="تم استئناف عمل الوكلاء"))

    async def stop_all(self) -> None:
        self.stopped = True
        self.paused = False
        self.pause_event.set()
        if self.runner:
            await self.runner.cancel_all()
        with SessionLocal() as db:
            db.query(SystemState).filter(SystemState.key == "stopped").update({"value": "true"})
            db.query(SystemState).filter(SystemState.key == "paused").update({"value": "false"})
            now = utcnow()
            running = db.scalars(select(Task).where(Task.status.in_(["queued", "running"]))).all()
            for task in running:
                task.status = "failed"
                task.error = "أوقف المدير التنفيذي جميع الوكلاء"
                task.completed_at = now
            employees = db.scalars(select(Employee)).all()
            for employee in employees:
                employee.status = "offline"
                employee.animation_state = "idle"
                employee.online = False
                employee.current_task_id = None
            db.commit()
            failed_ids = [t.id for t in running]
            employee_ids = [e.id for e in employees]
        for employee_id in employee_ids:
            await self.set_state(employee_id, status="offline", animation="idle", online=False, current_task_id=None)
        for task_id in failed_ids:
            await self.publish(
                event("agent.task_failed", task_id=task_id, message="أُوقفت المهمة بقرار المدير التنفيذي")
            )
        await self.publish(event("system.stopped", message="تم إيقاف جميع الوكلاء"))

    async def set_break(self, employee_id: str, on_break: bool) -> None:
        if on_break:
            await self.set_state(employee_id, status="break", animation="coffee", location="coffee")
            await self.publish(
                event("agent.break_started", employee_id=employee_id, message="بدأ استراحة القهوة")
            )
        else:
            await self.set_state(employee_id, status="idle", animation="idle", location="desk")
            await self.publish(
                event("agent.break_ended", employee_id=employee_id, message="عاد من استراحة القهوة")
            )

    async def start_meeting(self, title: str, participants: list[str]) -> Meeting:
        with SessionLocal() as db:
            meeting = Meeting(title=title, participants=json.dumps(participants))
            db.add(meeting)
            db.commit()
            db.refresh(meeting)
            meeting_id = meeting.id
        for employee_id in participants:
            await self.set_state(employee_id, status="meeting", animation="meeting", location="meeting")
        await self.publish(
            event(
                "agent.meeting_started",
                message=f"بدأ اجتماع: {title}",
                data={"meeting_id": meeting_id, "participants": participants},
            )
        )
        return meeting

    async def end_meeting(self, meeting_id: str) -> None:
        with SessionLocal() as db:
            meeting = db.get(Meeting, meeting_id)
            if not meeting:
                return
            participants = json.loads(meeting.participants or "[]")
            meeting.ended_at = utcnow()
            db.commit()
        for employee_id in participants:
            await self.set_state(employee_id, status="idle", animation="idle", location="desk")
        await self.publish(
            event("agent.meeting_ended", message="انتهى الاجتماع", data={"meeting_id": meeting_id})
        )

    async def set_model(self, employee_id: str, model: str) -> Employee:
        info = await self.refresh_ollama()
        available = [m["name"] for m in info["models"]]
        if available and model not in available:
            raise ValueError(f"النموذج {model} غير مثبت في Ollama")
        with SessionLocal() as db:
            employee = db.get(Employee, employee_id)
            if not employee:
                raise ValueError("الموظف غير موجود")
            employee.model = model
            db.commit()
            db.refresh(employee)
        await self.publish(
            event("agent.model_changed", employee_id=employee_id, message=f"تم تغيير النموذج إلى {model}", data={"model": model})
        )
        return employee

    # ------------------------------------------------------------------- state
    @staticmethod
    def _iso(value: datetime | None) -> str | None:
        return value.isoformat() if value else None

    def employee_dto(self, employee: Employee) -> dict[str, Any]:
        return {
            "id": employee.id,
            "name": employee.name,
            "name_en": employee.name_en,
            "title": employee.title,
            "title_en": employee.title_en,
            "department": employee.department,
            "description": employee.description,
            "model": employee.model,
            "status": employee.status,
            "animation_state": employee.animation_state,
            "online": employee.online,
            "current_task_id": employee.current_task_id,
            "location": employee.location,
            "avatar_key": employee.avatar_key,
            "desk": {"x": employee.desk_x, "y": employee.desk_y, "z": employee.desk_z},
            "facing": employee.facing,
            "responsibilities": json.loads(employee.responsibilities or "[]"),
            "workspace_path": employee.workspace_path,
            "provisioning_status": employee.provisioning_status,
            "archived": employee.archived,
            "is_manager": employee.is_manager,
            "office_type": employee.office_type,
        }

    @staticmethod
    def task_dto(task: Task) -> dict[str, Any]:
        return {
            "id": task.id,
            "title": task.title,
            "description": task.description,
            "acceptance": task.acceptance,
            "status": task.status,
            "priority": task.priority,
            "assigned_to": task.assigned_to,
            "created_by": task.created_by,
            "parent_task_id": task.parent_task_id,
            "model": task.model,
            "result": task.result,
            "error": task.error,
            "steps": task.steps,
            "created_at": Company._iso(task.created_at),
            "started_at": Company._iso(task.started_at),
            "completed_at": Company._iso(task.completed_at),
        }

    async def snapshot(self) -> dict[str, Any]:
        info = await self.refresh_ollama()
        with SessionLocal() as db:
            employees = db.scalars(select(Employee).order_by(Employee.created_at)).all()
            tasks = db.scalars(select(Task).order_by(Task.created_at.desc()).limit(80)).all()
            activities = db.scalars(select(Activity).order_by(Activity.created_at.desc()).limit(30)).all()
            messages = db.scalars(select(Message).order_by(Message.created_at.desc()).limit(30)).all()
            meetings = db.scalars(select(Meeting).where(Meeting.ended_at.is_(None))).all()
            counts = {
                "completed": db.scalar(select(func.count(Task.id)).where(Task.status == "completed")) or 0,
                "failed": db.scalar(select(func.count(Task.id)).where(Task.status == "failed")) or 0,
                "active": db.scalar(
                    select(func.count(Task.id)).where(Task.status.in_(["queued", "running", "awaiting_approval"]))
                )
                or 0,
            }
            online = sum(1 for e in employees if e.online)
            working = sum(1 for e in employees if e.online and e.status in WORKING_STATUSES)
            on_break = sum(1 for e in employees if e.online and e.status == "break")
            waiting = sum(1 for e in employees if e.online and e.status == "waiting")
            employee_dtos = [self.employee_dto(e) for e in employees]
            task_dtos = [self.task_dto(t) for t in tasks]
            activity_dtos = [
                {
                    "id": a.id,
                    "type": a.type,
                    "employee_id": a.employee_id,
                    "task_id": a.task_id,
                    "message": a.message,
                    "data": json.loads(a.payload or "{}"),
                    "created_at": self._iso(a.created_at),
                }
                for a in activities
            ]
            message_dtos = [
                {
                    "id": m.id,
                    "sender_id": m.sender_id,
                    "recipient_id": m.recipient_id,
                    "task_id": m.task_id,
                    "content": m.content,
                    "created_at": self._iso(m.created_at),
                }
                for m in messages
            ]
            current_tasks = [
                t for t in task_dtos if t["status"] in {"queued", "running", "awaiting_approval"}
            ][:6]
            meeting_dtos = [
                {"id": m.id, "title": m.title, "participants": json.loads(m.participants or "[]")}
                for m in meetings
            ]

        return {
            "employees": employee_dtos,
            "tasks": task_dtos,
            "current_tasks": current_tasks,
            "activities": activity_dtos,
            "messages": message_dtos,
            "meetings": meeting_dtos,
            "stats": {
                "total_employees": len(employees),
                "active_employees": online,
                "working_employees": working,
                "waiting_employees": waiting,
                "break_employees": on_break,
                "active_tasks": counts["active"],
                "completed_tasks": counts["completed"],
                "failed_tasks": counts["failed"],
            },
            "system": {
                "paused": self.paused,
                "stopped": self.stopped,
                "ollama": info["ollama"],
                "models": info["models"],
            },
        }

    # ------------------------------------------------------------------ cleanup
    async def shutdown(self) -> None:
        if self.runner:
            await self.runner.cancel_all()


company = Company()
