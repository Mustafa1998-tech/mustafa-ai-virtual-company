from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select

from app.agents.prompts import EMPLOYEE_SEED, ROLE_PROMPTS
from app.agents.tooling import resolve_assignee
from app.config import (
    AGENT_MAX_CONCURRENCY,
    AGENT_MAX_STEPS,
    AGENT_NUM_CTX,
    AGENT_TEMPERATURE,
    PREFERRED_MODELS,
)
from app.database.db import SessionLocal, ensure_schema
from app.database.models import (
    Activity,
    Base,
    Employee,
    Meeting,
    Message,
    SystemState,
    Task,
    new_id,
    utcnow,
)
from app.events.bus import bus, event
from app.orchestration.scheduler import SchedulerError, TaskScheduler
from app.services.ollama import OllamaError, ollama
from app.services.conversations import ConversationEngine
from app.services.memory import MemoryError, MemoryService
from app.services.markdown_memory import markdown_memory
from app.services.pods import list_pods, maybe_release_after_task, pod_payload
from app.services.presentations import PresentationService
from app.audio.tts import TTSService
from app.audio.voices import VoiceIdentityManager
from app.workflows.engine import WorkflowEngine, WorkflowError

logger = logging.getLogger(__name__)

WORKING_STATUSES = {"working", "thinking", "typing", "talking", "walking", "meeting"}

DEFAULT_SETTINGS: dict[str, Any] = {
    "max_steps": AGENT_MAX_STEPS,
    "temperature": AGENT_TEMPERATURE,
    "num_ctx": AGENT_NUM_CTX,
    "max_concurrency": AGENT_MAX_CONCURRENCY,
    "reports_limit": 200,
    "auto_recover": True,
    "run_tests_requires_approval": False,
    # Virtual Office Voice / conversations (Phase 1 text engine defaults)
    "conversations_ambient_enabled": True,
    "conversations_ambient_level": "medium",   # low|medium|high
    "conversations_spatial_range": 8,            # meters (future spatial audio)
    "conversations_dialogue_style": "mixed",    # natural|professional|mixed
    "conversations_language": "mixed",          # ar|en|mixed
    "conversations_mode": "event-driven",       # event-driven only
    "meetings_live_dialogue_enabled": True,      # real grounded dialogue when an agenda exists
    "voice_enabled": False,                      # Master switch: no audio before user opt-in
    "voice_volume": 0.85,
    "ambient_enabled": True,
    "ambient_volume": 0.25,
    "meeting_audio_enabled": True,
    "meeting_volume": 0.7,
    "spatial_audio_enabled": True,
    "voice_muted_employees": [],                 # list[str] employee ids
    "voice_focus_employee": "",                 # listen to one employee; empty = all
}

SETTING_LIMITS: dict[str, tuple[float, float]] = {
    "max_steps": (1, 20),
    "temperature": (0.0, 1.0),
    "num_ctx": (1024, 65536),
    "max_concurrency": (1, 8),
    "reports_limit": (20, 1000),
    "conversations_spatial_range": (2, 30),
    "voice_volume": (0.0, 1.0),
    "ambient_volume": (0.0, 1.0),
    "meeting_volume": (0.0, 1.0),
}

SETTING_ENUMS: dict[str, set[str]] = {
    "conversations_ambient_level": {"low", "medium", "high"},
    "conversations_dialogue_style": {"natural", "professional", "mixed"},
    "conversations_language": {"ar", "en", "mixed"},
    "conversations_mode": {"event-driven"},
}

BOOL_SETTINGS = {
    "auto_recover",
    "run_tests_requires_approval",
    "conversations_ambient_enabled",
    "meetings_live_dialogue_enabled",
    "voice_enabled",
    "ambient_enabled",
    "meeting_audio_enabled",
    "spatial_audio_enabled",
}
STRING_SETTINGS = {"voice_focus_employee"}
LIST_SETTINGS = {"voice_muted_employees"}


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
        self._conversation_model_name: str = ""
        self._settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        # Tracked fire-and-forget tasks (ambient/meeting dialogue) so they are
        # cancelled cleanly on shutdown instead of leaking.
        self._background: set[asyncio.Task[Any]] = set()
        self.runner = None  # set in init to avoid circular import
        self.conversations = ConversationEngine(publish=self.publish)
        self.presentations = PresentationService(publish=self.publish)
        self.voices = VoiceIdentityManager()
        self.tts = TTSService(self.voices)
        self.scheduler = TaskScheduler()
        self.workflows = WorkflowEngine(self)
        self.memory = MemoryService(self)
        self._scheduler_task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ setup
    async def init(self) -> None:
        from app.agents.runner import AgentRunner  # local import avoids cycle

        ensure_schema()
        self.voices.ensure_profiles()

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
        self._conversation_model_name = fast
        with SessionLocal() as db:
            existing = db.scalars(select(Employee)).all()
            # Seed roster is an optional demo, never the source of truth:
            # SEED_DEMO_EMPLOYEES=false starts with an empty office and every
            # agent is generated from goals/prompts by the Dynamic Agent Factory.
            seed_demo = os.getenv("SEED_DEMO_EMPLOYEES", "true").lower() not in {"0", "false", "no"}
            if not existing and seed_demo:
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
                        origin="seed",
                        role_key=seed["id"],
                        lifecycle_status="idle",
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
            self._settings = self._load_settings(db)
            recovered_failed, requeued_tasks = self._recover_tasks(
                db, bool(self._settings.get("auto_recover", True))
            )

        self.runner = AgentRunner(self)
        self.paused = False
        self.stopped = False
        self.pause_event.set()
        if self._scheduler_task is None or self._scheduler_task.done():
            self._scheduler_task = asyncio.create_task(
                self._scheduler_loop(), name="task-scheduler"
            )
        for task_id in requeued_tasks:
            self.enqueue(task_id)
        await self.publish(event("agent.online", message="تم الاتصال بشركة Mustafa AI Virtual Company"))
        if recovered_failed or requeued_tasks:
            await self.publish(
                event(
                    "system.recovered",
                    message=(
                        f"استعادة الجلسة: {recovered_failed} مهمة متوقفة حُوّلت إلى فاشلة، "
                        f"و{len(requeued_tasks)} مهمة أُعيد إدخالها الطابور"
                    ),
                    data={"failed": recovered_failed, "requeued": len(requeued_tasks)},
                )
            )

    # -------------------------------------------------------------- persistence
    @staticmethod
    def _set_system(db, key: str, value: str) -> None:
        row = db.get(SystemState, key)
        if row:
            row.value = value
        else:
            db.add(SystemState(key=key, value=value))
        db.commit()

    @staticmethod
    def _load_settings(db) -> dict[str, Any]:
        values: dict[str, Any] = dict(DEFAULT_SETTINGS)
        row = db.get(SystemState, "settings")
        if row and row.value:
            try:
                stored = json.loads(row.value)
            except (json.JSONDecodeError, TypeError):
                stored = {}
            if isinstance(stored, dict):
                for key, value in stored.items():
                    if key in DEFAULT_SETTINGS:
                        try:
                            values[key] = Company._coerce_setting(key, value)
                        except (TypeError, ValueError):
                            continue
        return values

    @staticmethod
    def _coerce_setting(key: str, value: Any) -> Any:
        if key in BOOL_SETTINGS:
            if isinstance(value, str):
                return value.strip().lower() in {"1", "true", "yes", "on"}
            return bool(value)
        if key in STRING_SETTINGS:
            return str(value or "").strip()[:120]
        if key in LIST_SETTINGS:
            if not isinstance(value, list):
                raise ValueError(f"invalid value for {key}")
            return [str(v).strip()[:120] for v in value if str(v).strip()][:50]
        if key in SETTING_ENUMS:
            raw = str(value).strip().lower()
            if raw not in SETTING_ENUMS[key]:
                raise ValueError(f"invalid value for {key}")
            return raw
        lowest, highest = SETTING_LIMITS[key]
        number = float(value)
        if key in {"temperature", "voice_volume", "ambient_volume", "meeting_volume"}:
            return round(min(highest, max(lowest, number)), 3)
        return int(min(highest, max(lowest, number)))

    def setting(self, key: str, default: Any = None) -> Any:
        if key in self._settings:
            return self._settings[key]
        return DEFAULT_SETTINGS.get(key, default)

    def get_settings(self) -> dict[str, Any]:
        return dict(self._settings)

    async def update_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        merged = dict(self._settings)
        changed: list[str] = []
        errors: list[str] = []
        for key, raw in values.items():
            if key not in DEFAULT_SETTINGS:
                errors.append(f"إعداد غير معروف: {key}")
                continue
            try:
                merged[key] = self._coerce_setting(key, raw)
            except (TypeError, ValueError):
                errors.append(f"قيمة غير صالحة للإعداد {key}")
                continue
            if merged[key] != self._settings.get(key):
                changed.append(key)
        if errors and not changed:
            raise ValueError("؛ ".join(errors))
        self._settings = merged
        with SessionLocal() as db:
            self._set_system(db, "settings", json.dumps(merged, ensure_ascii=False))
        if self.runner is not None and "max_concurrency" in changed:
            await self.runner.set_concurrency(merged["max_concurrency"])
        await self.publish(
            event(
                "system.settings_updated",
                message="تم تحديث إعدادات الشركة",
                data={"settings": merged, "changed": changed, "errors": errors},
            )
        )
        return merged

    @staticmethod
    def _recover_tasks(db, auto_recover: bool = True) -> tuple[int, list[str]]:
        """Fail orphaned running tasks and requeue work that never started.

        A task cannot be resumed mid-run without a checkpoint, so ``running``
        always becomes a documented failure. Requeueing ``queued`` work honours
        the ``auto_recover`` setting; when disabled the tasks stay queued for a
        manual retry instead of being claimed silently.
        """
        now = utcnow()
        running = db.scalars(select(Task).where(Task.status == "running")).all()
        for task in running:
            task.status = "failed"
            task.error = (
                "توقفت المهمة بسبب إعادة تشغيل الخادم قبل اكتمالها. "
                "أعد المحاولة من لوحة المهام."
            )
            task.completed_at = now
        queued = db.scalars(select(Task).where(Task.status == "queued")).all()
        for employee in db.scalars(select(Employee)).all():
            if employee.status in WORKING_STATUSES and employee.current_task_id is None:
                employee.status = "idle"
                employee.animation_state = "idle"
        db.commit()
        if not auto_recover:
            return len(running), []
        requeue = [task.id for task in queued if task.assigned_to]
        return len(running), requeue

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
        dependency_ids: list[str] | None = None,
        scheduled_at: datetime | None = None,
        workflow_run_id: str | None = None,
        workflow_step_key: str | None = None,
        goal_id: str | None = None,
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
                scheduled_at=scheduled_at,
                workflow_run_id=workflow_run_id,
                workflow_step_key=workflow_step_key,
                goal_id=goal_id,
            )
            db.add(task)
            db.commit()
            db.refresh(task)
            task_id = task.id
        for dependency_id in dependency_ids or []:
            self.scheduler.add_dependency(task_id, dependency_id)
        if dependency_ids or scheduled_at is not None:
            self.scheduler.evaluate_now(task_id)
            with SessionLocal() as db:
                refreshed = db.get(Task, task_id)
                if refreshed is not None:
                    return refreshed
        with SessionLocal() as db:
            return db.get(Task, task_id)  # type: ignore[return-value]

    def enqueue(self, task_id: str) -> None:
        if not self.runner:
            return
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            if task is None or task.status != "queued":
                return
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

    def update_task(self, task_id: str, **fields: Any) -> Task:
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            if not task:
                raise ValueError("المهمة غير موجودة")
            if task.status in {"completed", "cancelled"}:
                raise ValueError("لا يمكن تعديل مهمة منتهية")
            for key, value in fields.items():
                if value is not None and hasattr(task, key):
                    setattr(task, key, value)
            db.commit()
            db.refresh(task)
            return task

    def retry_task(self, task_id: str) -> Task:
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            if not task:
                raise ValueError("المهمة غير موجودة")
            if task.status not in {"failed", "cancelled", "dependency_failed"}:
                raise ValueError("يمكن إعادة محاولة المهام الفاشلة أو الملغاة أو المتأثرة باعتمادية فقط")
            if not task.assigned_to:
                raise ValueError("المهمة غير مسندة إلى موظف")
            task.status = "queued"
            task.error = ""
            task.result = ""
            task.steps = 0
            task.started_at = None
            task.completed_at = None
            task.pending_action = ""
            db.commit()
            db.refresh(task)
            # A retried dependency may not release anything until it completes,
            # but its dependents should at least be re-evaluated honestly.
            self.scheduler.reevaluate_dependents(task_id)
            self.scheduler.evaluate_now(task_id)
            with SessionLocal() as db2:
                refreshed = db2.get(Task, task_id)
                if refreshed is not None and refreshed.status != "queued":
                    return refreshed
        self.enqueue(task_id)
        return refreshed  # type: ignore[return-value]

    def reassign_task(self, task_id: str, assignee: str, note: str = "") -> Task:
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            if not task:
                raise ValueError("المهمة غير موجودة")
            if task.status in {"completed", "cancelled"}:
                raise ValueError("لا يمكن إعادة إسناد مهمة منتهية")
            employee = resolve_assignee(db, assignee)
            if employee is None:
                raise ValueError(f"زميل غير معروف: {assignee}")
            task.assigned_to = employee.id
            task.model = employee.model
            task.status = "queued"
            task.error = ""
            task.steps = 0
            task.started_at = None
            task.completed_at = None
            db.commit()
            db.refresh(task)
        self.enqueue(task_id)
        return task

    def delete_task(self, task_id: str) -> bool:
        """Remove a task from the operating views without erasing its evidence.

        Tool executions, messages and activities are append-only audit data:
        deleting a task must never destroy the record of what agents did.
        """
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            if not task:
                return False
            if task.status == "running":
                raise ValueError("لا يمكن حذف مهمة قيد التنفيذ. أوقفها أولاً.")
            db.query(Task).filter(Task.parent_task_id == task_id).update(
                {"parent_task_id": None}
            )
            db.delete(task)
            db.commit()
            return True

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
        for task_id in failed_ids:
            self.scheduler.on_task_failed(task_id)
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

    async def start_meeting(
        self, title: str, participants: list[str], agenda: str = ""
    ) -> Meeting:
        with SessionLocal() as db:
            known = {
                employee.id
                for employee in db.scalars(
                    select(Employee).where(Employee.archived.is_(False))
                ).all()
            }
            valid = [pid for pid in participants if pid in known]
            if not valid:
                raise ValueError("لا يوجد مشاركون صالحون في الاجتماع")
            meeting = Meeting(
                title=title,
                participants=json.dumps(valid, ensure_ascii=False),
                agenda=agenda,
            )
            db.add(meeting)
            db.commit()
            db.refresh(meeting)
            meeting_id = meeting.id
        for employee_id in valid:
            await self.set_state(employee_id, status="meeting", animation="meeting", location="meeting")
        await self.publish(
            event(
                "agent.meeting_started",
                message=f"بدأ اجتماع: {title}",
                data={"meeting_id": meeting_id, "participants": valid, "agenda": agenda},
            )
        )
        model = self._conversation_model()
        if (
            agenda.strip()
            and len(valid) >= 2
            and model
            and self.setting("meetings_live_dialogue_enabled", True)
        ):
            self._spawn(
                self.conversations.generate_conversation(
                    trigger="meeting.started",
                    employee_ids=valid[:3],
                    topic=f"اجتماع: {title}"[:240],
                    context="جدول أعمال الاجتماع:\n" + agenda[:1500],
                    kind="meeting",
                    language=self.setting("conversations_language", "mixed"),
                    style="professional",
                    model=model,
                    max_turns=6,
                ),
                name=f"meeting-dialogue-{meeting_id}",
            )
        return meeting

    async def end_meeting(
        self,
        meeting_id: str,
        minutes: str = "",
        action_items: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        action_items = action_items or []
        with SessionLocal() as db:
            meeting = db.get(Meeting, meeting_id)
            if not meeting:
                raise ValueError("الاجتماع غير موجود")
            if meeting.ended_at is not None:
                raise ValueError("الاجتماع منتهٍ بالفعل")
            participants = json.loads(meeting.participants or "[]")
            meeting.ended_at = utcnow()
            meeting.minutes = minutes
            db.commit()
            title = meeting.title
        created: list[dict[str, Any]] = []
        skipped: list[str] = []
        for item in action_items:
            raw_assignee = str(item.get("assignee") or "")
            with SessionLocal() as db:
                assignee = resolve_assignee(db, raw_assignee)
            item_title = str(item.get("title") or "").strip()
            if not item_title:
                continue
            if assignee is None:
                skipped.append(raw_assignee or "—")
                continue
            task = self.create_task(
                title=item_title,
                description=(
                    f"بند تنفيذي من اجتماع «{title}».\n{item.get('description') or ''}".strip()
                ),
                acceptance=str(item.get("acceptance") or ""),
                assigned_to=assignee.id,
                created_by="ceo",
                priority=1,
            )
            created.append({"task_id": task.id, "assignee": assignee.id, "title": task.title})
            self.enqueue(task.id)
        for employee_id in participants:
            await self.set_state(employee_id, status="idle", animation="idle", location="desk")
        await self.publish(
            event(
                "agent.meeting_ended",
                message=f"انتهى الاجتماع: {title}",
                data={
                    "meeting_id": meeting_id,
                    "minutes": minutes[:4000],
                    "action_items": created,
                    "skipped_assignees": skipped,
                },
            )
        )
        await self.memory.remember_meeting(
            meeting_id=meeting_id,
            title=title,
            minutes=minutes,
            action_items=created,
        )
        return {
            "ok": True,
            "meeting_id": meeting_id,
            "minutes": minutes,
            "action_items": created,
            "skipped_assignees": skipped,
        }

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
        pod = {"pod_id": None, "pod_label": None, "pod_color": None, "pod_status": "none"}
        if getattr(employee, "origin", "seed") == "dynamic":
            try:
                with SessionLocal() as _db:
                    pod = pod_payload(_db, employee)
            except Exception:
                pass
        return {
            **pod,
            "memory_path": f"employees/{employee.id}/MEMORY.md",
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
            "origin": getattr(employee, "origin", "seed"),
            "role_key": getattr(employee, "role_key", ""),
            "lifecycle_status": getattr(employee, "lifecycle_status", "idle"),
            "goal_id": getattr(employee, "goal_id", None),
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
            "scheduled_at": Company._iso(task.scheduled_at),
            "workflow_run_id": task.workflow_run_id,
            "workflow_step_key": task.workflow_step_key,
            "goal_id": getattr(task, "goal_id", None),
            "created_at": Company._iso(task.created_at),
            "started_at": Company._iso(task.started_at),
            "completed_at": Company._iso(task.completed_at),
        }

    async def snapshot(self) -> dict[str, Any]:
        info = await self.refresh_ollama()
        with SessionLocal() as db:
            employees = db.scalars(
                select(Employee)
                .where(Employee.archived.is_(False))
                .order_by(Employee.created_at)
            ).all()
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
            pod_dtos = list_pods(db)
            db.commit()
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
                {
                    "id": m.id,
                    "title": m.title,
                    "participants": json.loads(m.participants or "[]"),
                    "agenda": m.agenda,
                    "minutes": m.minutes,
                    "started_at": self._iso(m.started_at),
                    "ended_at": self._iso(m.ended_at),
                    "active": m.ended_at is None,
                }
                for m in meetings
            ]

        try:
            conversation_dtos = self.conversations.list_conversations(active_only=False, limit=20)
        except Exception:
            conversation_dtos = []
        try:
            presentation_dtos = self.presentations.list(limit=30)
        except Exception:
            presentation_dtos = []
        try:
            workflow_runs = self.workflows.list_runs(limit=12)
        except Exception:
            workflow_runs = []
        try:
            memory_stats = self.memory.stats()
        except Exception:
            memory_stats = {"total": 0, "embedded": 0, "lexical_only": 0}

        return {
            "employees": employee_dtos,
            "pods": pod_dtos,
            "tasks": task_dtos,
            "current_tasks": current_tasks,
            "activities": activity_dtos,
            "messages": message_dtos,
            "meetings": meeting_dtos,
            "conversations": conversation_dtos,
            "presentations": presentation_dtos,
            "workflow_runs": workflow_runs,
            "memory": memory_stats,
            "settings": self.get_settings(),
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

    def _conversation_model(self) -> str:
        """Fast local model for short dialogue; discovered live from Ollama."""
        names = {str(m.get("name")) for m in self._models}
        for candidate in ("qwen2.5:3b", *PREFERRED_MODELS):
            if candidate in names:
                return candidate
        if self._conversation_model_name:
            return self._conversation_model_name
        return ""

    def _spawn(self, coro: Any, *, name: str) -> None:
        """Run a fire-and-forget coroutine with tracking for clean shutdown."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(coro, name=name)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def maybe_ambient_for_task(self, task: Any, *, outcome: str) -> None:
        """Event-driven work chat grounded in a real task outcome.

        Uses the real stored result/error as context, never invents facts, and
        runs generation in the background so task completion is not delayed.
        """
        if not self.setting("conversations_ambient_enabled", True):
            return
        if outcome not in {"completed", "failed"}:
            return
        model = self._conversation_model()
        if not model:
            return
        try:
            task_id = getattr(task, "id", None)
            with SessionLocal() as db:
                row = db.get(Task, task_id) if task_id else None
                assignee_id = row.assigned_to if row else getattr(task, "assigned_to", None)
                assignee = db.get(Employee, assignee_id) if assignee_id else None
                peer = None
                if assignee_id:
                    peer = db.scalars(
                        select(Employee).where(
                            Employee.id != assignee_id,
                            Employee.online == True,  # noqa: E712
                            Employee.archived == False,  # noqa: E712
                        )
                    ).first()
                title = ((row.title if row else getattr(task, "title", "")) or "").strip()[:120]
                result = ((row.result if row else "") or "").strip()
                error = ((row.error if row else "") or "").strip()
            if not assignee or not peer:
                return
            if outcome == "completed":
                topic = f"متابعة إنجاز: {title}"
                parts = [f"أنجز {assignee.name} مهمة «{title}»."]
                if result:
                    parts.append("ملخص حقيقي مسجّل من المهمة: " + result[:700])
                context = "\n".join(parts)
                style = "mixed"
            else:
                topic = f"مناقشة تعثّر مهمة: {title}"
                parts = [f"تعثّرت مهمة «{title}» لدى {assignee.name}."]
                if error:
                    parts.append("الخطأ المسجّل: " + error[:700])
                context = "\n".join(parts)
                style = "professional"
            self._spawn(
                self.conversations.generate_conversation(
                    trigger=f"task.{outcome}",
                    employee_ids=[assignee.id, peer.id],
                    topic=topic,
                    context=context,
                    task_id=task_id,
                    kind="ambient",
                    language=self.setting("conversations_language", "mixed"),
                    style=style,
                    model=model,
                ),
                name=f"ambient-conversation-{task_id or 'task'}",
            )
        except Exception:
            logger.debug("ambient conversation skipped", exc_info=True)

    async def shutdown(self) -> None:
        if self._scheduler_task is not None:
            self._scheduler_task.cancel()
            await asyncio.gather(self._scheduler_task, return_exceptions=True)
            self._scheduler_task = None
        for task in list(self._background):
            task.cancel()
        if self._background:
            await asyncio.gather(*self._background, return_exceptions=True)
        if self.runner:
            await self.runner.cancel_all()

    # ----------------------------------------------------- dependencies & workflows
    async def _scheduler_loop(self) -> None:
        """Periodic promotion of scheduled/unblocked tasks (real DB state only)."""
        while True:
            await asyncio.sleep(5.0)
            if self.stopped or self.paused:
                continue
            try:
                ready = self.scheduler.tick()
            except Exception:  # pragma: no cover - scheduler must not kill loop
                logger.exception("Scheduler tick failed")
                continue
            for task_id in ready:
                self.enqueue(task_id)
                await self.publish(
                    event(
                        "task.unblocked",
                        task_id=task_id,
                        message="أصبحت المهمة جاهزة للتنفيذ (اكتملت الاعتماديات أو حان موعدها)",
                        data={"scheduler": True},
                    )
                )

    def _release_pod_after_task(self, task_id: str) -> None:
        try:
            with SessionLocal() as db:
                task = db.get(Task, task_id)
                if task is None:
                    return
                result = maybe_release_after_task(db, task)
                db.commit()
            if result and result.get("released_pod") and task.assigned_to:
                markdown_memory.append_agent(
                    task.assigned_to, "تحرير المكتب المؤقت",
                    f"- حُرّر {result['released_pod']} بعد انتهاء كل المهام النشطة.\n"
                    "- الذاكرة باقية في هذا الملف للمهام القادمة.",
                )
                markdown_memory.append_company(
                    "تحرير مكتب مؤقت",
                    f"- الوكيل `{task.assigned_to}` حرّر {result['released_pod']}.",
                )
        except Exception:
            logger.debug("pod release skipped", exc_info=True)

    async def on_task_completed(self, task_id: str) -> None:
        self._release_pod_after_task(task_id)
        ready = self.scheduler.on_task_completed(task_id)
        for dependent_id in ready:
            self.enqueue(dependent_id)
            await self.publish(
                event(
                    "task.unblocked",
                    task_id=dependent_id,
                    message="أصبحت المهمة جاهزة بعد اكتمال اعتماديتها",
                    data={"dependency_completed": task_id},
                )
            )
        await self.workflows.handle_task_completed(task_id)

    async def on_task_failed(self, task_id: str) -> None:
        self._release_pod_after_task(task_id)
        affected = self.scheduler.on_task_failed(task_id)
        for dependent_id in affected:
            await self.publish(
                event(
                    "task.blocked",
                    task_id=dependent_id,
                    message="تعطّلت الاعتمادية؛ لم تُشغَّل المهمة التابعة",
                    data={"dependency_failed": task_id},
                )
            )
        await self.workflows.handle_task_failed(task_id)

    async def on_task_cancelled(self, task_id: str) -> None:
        self._release_pod_after_task(task_id)
        affected = self.scheduler.on_task_failed(task_id)
        for dependent_id in affected:
            await self.publish(
                event(
                    "task.blocked",
                    task_id=dependent_id,
                    message="أُلغيت الاعتمادية؛ لم تُشغَّل المهمة التابعة",
                    data={"dependency_cancelled": task_id},
                )
            )
        await self.workflows.handle_task_cancelled(task_id)

    async def remember_task(
        self,
        *,
        task: Task,
        employee: Employee | None,
        summary: str,
        detail: str = "",
        outcome: str = "completed",
    ) -> None:
        try:
            agent_id = employee.id if employee else task.assigned_to
            if agent_id:
                markdown_memory.append_agent(
                    agent_id,
                    "اكتملت مهمة" if outcome == "completed" else f"نتيجة مهمة: {outcome}",
                    f"- المهمة: {task.title} (`{task.id}`)\n"
                    f"- الملخص: {summary}\n"
                    + (f"- التفاصيل/الدرس: {detail}\n" if detail else ""),
                    name=employee.name if employee else "",
                    title=employee.title if employee else "",
                    role_key=employee.role_key if employee else "",
                )
                markdown_memory.append_company(
                    f"نتيجة مهمة — {task.title}",
                    f"- الوكيل: `{agent_id}` — النتيجة: {outcome}\n- {summary}",
                )
        except Exception:
            logger.debug("markdown memory capture failed", exc_info=True)
        try:
            await self.memory.remember_task_result(
                task_id=task.id,
                title=task.title,
                employee_id=employee.id if employee else task.assigned_to,
                summary=summary,
                detail=detail,
                outcome=outcome,
            )
        except Exception:  # memory must never break task completion
            logger.debug("task memory capture failed", exc_info=True)



company = Company()
