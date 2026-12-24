from __future__ import annotations

import csv
import io
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from sqlalchemy import func, or_, select, text

from app.agents.tooling import (
    TOOL_CATALOG,
    normalize_permissions,
    normalize_tool_name,
    parse_pending_action,
    resolve_assignee,
    tools_for_employee,
)
from app.config import DATABASE_URL, OLLAMA_BASE_URL, WORKSPACE_DIR
from app.security import auth_enabled, role_for_key
from app.database.db import SessionLocal
from app.database.models import (
    Activity,
    AttendanceRecord,
    Employee,
    EmployeePermission,
    EmployeeSkill,
    Meeting,
    Message,
    ProvisioningLog,
    ShiftSchedule,
    Skill,
    Task,
    ToolExecution,
    Workstation,
    new_id,
    utcnow,
)
from app.events.bus import bus, event
from app.models.schemas import (
    BreakUpdate,
    EmployeeUpdate,
    ConversationEnd,
    ConversationGenerate,
    ConversationMessageCreate,
    ConversationStart,
    PresentationAction,
    PresentationCreate,
    PresentationUpdate,
    HireEmployeeRequest,
    MeetingCreate,
    MeetingEnd,
    MemoryCreate,
    MessageCreate,
    OrchestrationCreate,
    MissionCreate,
    ModelUpdate,
    PermissionsUpdate,
    SettingsUpdate,
    SkillAttach,
    SkillCreate,
    TaskDecision,
    TaskDependencyCreate,
    TaskReassign,
    TaskScheduleUpdate,
    TaskUpdate,
    ShiftUpdate,
    WorkflowCancel,
    WorkflowCreate,
    WorkflowRunCreate,
    GoalCreate,
    BrowserAction,
    BrowserOpenUrl,
    BrowserSessionCreate,
)
from app.services.company import company
from app.services.goals import GoalError, GoalService
from app.services.browser_runtime import BrowserError, BrowserRuntimeManager
from app.services.employee_factory import EmployeeFactory, ProvisioningError
from app.services.office_manager import OfficeCapacityError
from app.services.ollama import OllamaError
from app.services.markdown_memory import markdown_memory
from app.services.memory import MemoryError
from app.services.pods import list_pods, release_pod
from app.orchestration.orchestrator import OrchestrationError, Orchestrator
from app.orchestration.scheduler import SchedulerError
from app.workflows.engine import WorkflowError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


# --------------------------------------------------------------------- goals
@router.post("/goals", status_code=201)
async def create_goal(body: GoalCreate) -> dict[str, Any]:
    """Goal -> generated/reused agents -> delegated tasks (automatic assignment)."""
    try:
        return await GoalService(company).create_goal(
            body.prompt,
            approve_over_limit=body.approve_over_limit,
            auto_execute=body.auto_execute,
        )
    except GoalError as exc:
        raise HTTPException(
            409 if exc.needs_approval else 400,
            {"message": str(exc), "needs_approval": exc.needs_approval},
        ) from exc


@router.get("/goals")
async def list_goals(limit: int = 30) -> list[dict[str, Any]]:
    return GoalService(company).list_goals(limit=max(1, min(limit, 100)))


@router.get("/pods")
async def pods() -> list[dict[str, Any]]:
    """Temporary agent pods: allocation, queue and release state."""
    with SessionLocal() as db:
        payload = list_pods(db)
        db.commit()
        return payload


@router.get("/employees/{employee_id}/memory-md")
async def employee_memory_md(employee_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        if not db.get(Employee, employee_id):
            raise HTTPException(404, "الموظف غير موجود")
    try:
        return markdown_memory.read_agent(employee_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/company/memory-md")
async def company_memory_md() -> dict[str, Any]:
    return markdown_memory.read_company()


# ------------------------------------------------- isolated local browser
def _browser_identity(request: Request) -> tuple[str, str, bool]:
    tenant = request.headers.get("x-tenant-id", "local")
    user = request.headers.get("x-user-id", "default")
    admin = getattr(request.state, "api_role", "") == "admin"
    return tenant, user, admin


def _browser_error(exc: BrowserError) -> HTTPException:
    return HTTPException(exc.status, {"message": str(exc), "needs_approval": exc.needs_approval})


@router.get("/browser/health")
async def browser_health() -> dict[str, Any]:
    return BrowserRuntimeManager(company).health()


@router.post("/browser/sessions", status_code=201)
async def create_browser_session(body: BrowserSessionCreate, request: Request) -> dict[str, Any]:
    tenant, user, _ = _browser_identity(request)
    try:
        return await BrowserRuntimeManager(company).create_session(
            tenant_id=tenant, user_id=user, agent_id=body.agent_id,
            goal_id=body.goal_id, task_id=body.task_id,
        )
    except BrowserError as exc:
        raise _browser_error(exc) from exc


@router.get("/browser/sessions")
async def list_browser_sessions(request: Request) -> list[dict[str, Any]]:
    tenant, user, admin = _browser_identity(request)
    return BrowserRuntimeManager(company).list_sessions(tenant_id=tenant, user_id=user, admin=admin)


@router.get("/browser/sessions/{session_id}")
async def get_browser_session(session_id: str, request: Request) -> dict[str, Any]:
    tenant, user, admin = _browser_identity(request)
    try:
        return BrowserRuntimeManager(company).get_session(
            session_id, tenant_id=tenant, user_id=user, admin=admin)
    except BrowserError as exc:
        raise _browser_error(exc) from exc


@router.post("/browser/sessions/{session_id}/open")
async def open_browser_url(session_id: str, body: BrowserOpenUrl, request: Request) -> dict[str, Any]:
    tenant, user, admin = _browser_identity(request)
    try:
        return await BrowserRuntimeManager(company).open_url(
            session_id, body.url, tenant_id=tenant, user_id=user, admin=admin, new_tab=body.new_tab)
    except BrowserError as exc:
        raise _browser_error(exc) from exc


@router.post("/browser/sessions/{session_id}/actions")
async def browser_action(session_id: str, body: BrowserAction, request: Request) -> dict[str, Any]:
    tenant, user, admin = _browser_identity(request)
    try:
        return await BrowserRuntimeManager(company).action(
            session_id, body.action, tenant_id=tenant, user_id=user, admin=admin,
            approved=body.approved, secret_ref=body.secret_ref)
    except BrowserError as exc:
        raise _browser_error(exc) from exc


@router.post("/browser/sessions/{session_id}/screenshot")
async def browser_screenshot(session_id: str, request: Request) -> dict[str, Any]:
    tenant, user, admin = _browser_identity(request)
    try:
        return await BrowserRuntimeManager(company).screenshot(
            session_id, tenant_id=tenant, user_id=user, admin=admin)
    except BrowserError as exc:
        raise _browser_error(exc) from exc


@router.post("/browser/sessions/{session_id}/stop")
async def stop_browser_session(session_id: str, request: Request) -> dict[str, Any]:
    tenant, user, admin = _browser_identity(request)
    try:
        return await BrowserRuntimeManager(company).stop(
            session_id, tenant_id=tenant, user_id=user, admin=admin)
    except BrowserError as exc:
        raise _browser_error(exc) from exc


@router.post("/browser/sessions/{session_id}/resume")
async def resume_browser_session(session_id: str, request: Request) -> dict[str, Any]:
    tenant, user, admin = _browser_identity(request)
    try:
        return await BrowserRuntimeManager(company).resume(
            session_id, tenant_id=tenant, user_id=user, admin=admin)
    except BrowserError as exc:
        raise _browser_error(exc) from exc


@router.post("/orchestration/plans", status_code=201)
async def create_orchestration_plan(body: OrchestrationCreate) -> dict[str, Any]:
    try:
        plan = Orchestrator().create_plan_tasks(
            company, title=body.title, description=body.description, acceptance=body.acceptance
        )
    except OrchestrationError as exc:
        raise HTTPException(409, str(exc)) from exc
    with SessionLocal() as db:
        root_task = db.get(Task, plan["root_task_id"])
    if root_task:
        await company.assign_task(root_task, message="تم إنشاء خطة Orchestrator مرتبطة بموظفين حقيقيين")
    return plan


# ------------------------------------------------------------------------- workflows
@router.get("/workflows/templates")
async def workflow_templates() -> list[dict[str, Any]]:
    return company.workflows.templates()


@router.get("/workflows/runs")
async def workflow_runs(workflow_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    return company.workflows.list_runs(workflow_id=workflow_id, limit=limit)


@router.get("/workflows/runs/{run_id}")
async def workflow_run(run_id: str) -> dict[str, Any]:
    try:
        return company.workflows.get_run(run_id)
    except WorkflowError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/workflows/runs/{run_id}/cancel")
async def cancel_workflow_run(run_id: str, body: WorkflowCancel | None = None) -> dict[str, Any]:
    try:
        return await company.workflows.cancel_run(run_id, (body.note if body else ""))
    except WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/workflows")
async def list_workflows(limit: int = 100) -> list[dict[str, Any]]:
    return company.workflows.list_workflows(limit=limit)


@router.post("/workflows", status_code=201)
async def create_workflow(body: WorkflowCreate) -> dict[str, Any]:
    steps = [step.model_dump() for step in body.steps] if body.steps else None
    try:
        workflow = company.workflows.create(
            name=body.name,
            description=body.description,
            steps=steps,
            template_key=body.template_key,
            created_by="ceo",
        )
    except WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc
    await company.publish(
        event(
            "workflow.created",
            message=f"أُنشئ سير عمل: {workflow['name']}",
            data={"workflow_id": workflow["id"]},
        )
    )
    return workflow


@router.get("/workflows/{workflow_id}")
async def get_workflow(workflow_id: str) -> dict[str, Any]:
    try:
        return company.workflows.get_workflow(workflow_id)
    except WorkflowError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.delete("/workflows/{workflow_id}")
async def delete_workflow(workflow_id: str) -> dict[str, Any]:
    try:
        deleted = company.workflows.delete_workflow(workflow_id)
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not deleted:
        raise HTTPException(404, "سير العمل غير موجود")
    return {"ok": True}


@router.post("/workflows/{workflow_id}/runs", status_code=201)
async def start_workflow_run(workflow_id: str, body: WorkflowRunCreate | None = None) -> dict[str, Any]:
    try:
        run = await company.workflows.start_run(
            workflow_id,
            triggered_by=(body.triggered_by if body else "ceo"),
            context=(body.context if body else ""),
        )
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc
    return run


@router.post("/workflows/templates/{template_key}/runs", status_code=201)
async def start_template_run(template_key: str, body: WorkflowRunCreate | None = None) -> dict[str, Any]:
    try:
        run = await company.workflows.start_template_run(
            template_key,
            triggered_by=(body.triggered_by if body else "ceo"),
            context=(body.context if body else ""),
        )
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc
    return run


@router.post("/workforce/attendance/clock-in/{employee_id}")
async def clock_in(employee_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee or employee.archived:
            raise HTTPException(404, "الموظف غير موجود")
        open_record = db.query(AttendanceRecord).filter(AttendanceRecord.employee_id == employee_id, AttendanceRecord.clock_out.is_(None)).first()
        if open_record:
            return {"id": open_record.id, "employee_id": employee_id, "status": "present", "clock_in": company._iso(open_record.clock_in)}
        record = AttendanceRecord(employee_id=employee_id, status="present")
        employee.online = True
        if employee.status in {"offline", "waiting"}:
            employee.status = "idle"
        db.add(record)
        db.commit()
        db.refresh(record)
        return {"id": record.id, "employee_id": employee_id, "status": "present", "clock_in": company._iso(record.clock_in)}


@router.post("/workforce/attendance/clock-out/{employee_id}")
async def clock_out(employee_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee or employee.archived:
            raise HTTPException(404, "الموظف غير موجود")
        record = db.query(AttendanceRecord).filter(AttendanceRecord.employee_id == employee_id, AttendanceRecord.clock_out.is_(None)).order_by(AttendanceRecord.clock_in.desc()).first()
        if not record:
            return {"employee_id": employee_id, "status": "off_duty", "clock_out": None}
        record.clock_out = utcnow()
        record.status = "off_duty"
        employee.online = False
        employee.status = "offline"
        employee.animation_state = "offline"
        db.commit()
        return {"id": record.id, "employee_id": employee_id, "status": "off_duty", "clock_out": company._iso(record.clock_out)}


def _shift_payload(schedule: ShiftSchedule, employee: Employee | None = None) -> dict[str, Any]:
    return {
        "id": schedule.id,
        "employee_id": schedule.employee_id,
        "employee_name": employee.name if employee else None,
        "start_time": schedule.start_time,
        "end_time": schedule.end_time,
        "timezone": schedule.timezone,
        "work_days": schedule.work_days,
        "active": schedule.active,
    }


@router.get("/workforce/shifts")
async def list_workforce_shifts() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        schedules = db.query(ShiftSchedule).order_by(ShiftSchedule.employee_id).all()
        employees = {employee.id: employee for employee in db.query(Employee).all()}
        return [_shift_payload(schedule, employees.get(schedule.employee_id)) for schedule in schedules]


@router.get("/workforce/shifts/{employee_id}")
async def get_workforce_shift(employee_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee or employee.archived:
            raise HTTPException(404, "الموظف غير موجود")
        schedule = db.query(ShiftSchedule).filter(ShiftSchedule.employee_id == employee_id).first()
        if not schedule:
            schedule = ShiftSchedule(employee_id=employee_id)
            db.add(schedule)
            db.commit()
            db.refresh(schedule)
        return _shift_payload(schedule, employee)


@router.put("/workforce/shifts/{employee_id}")
async def update_workforce_shift(employee_id: str, payload: ShiftUpdate) -> dict[str, Any]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee or employee.archived:
            raise HTTPException(404, "الموظف غير موجود")
        schedule = db.query(ShiftSchedule).filter(ShiftSchedule.employee_id == employee_id).first()
        if not schedule:
            schedule = ShiftSchedule(employee_id=employee_id)
            db.add(schedule)
        schedule.start_time = payload.start_time
        schedule.end_time = payload.end_time
        schedule.timezone = payload.timezone
        schedule.work_days = payload.work_days
        schedule.active = payload.active
        db.commit()
        db.refresh(schedule)
        return _shift_payload(schedule, employee)


# --------------------------------------------------------------------- websockets
class WebSocketHub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.clients.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self.clients.discard(websocket)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for client in list(self.clients):
            try:
                await client.send_json(payload)
            except Exception:
                dead.append(client)
        for client in dead:
            self.disconnect(client)


hub = WebSocketHub()


async def _broadcast_event(payload: dict[str, Any]) -> None:
    await hub.broadcast(payload)


bus.subscribe(_broadcast_event)


def _db_path() -> Path:
    if not DATABASE_URL.startswith("sqlite"):
        raise HTTPException(400, "النسخ الاحتياطي مدعوم لقاعدة SQLite فقط")
    raw = DATABASE_URL.split("sqlite:///", 1)[-1]
    return Path(raw)


def _parse_date(value: str | None, end: bool = False) -> datetime | None:
    if not value:
        return None
    try:
        if len(value) == 10:
            parsed = datetime.fromisoformat(value)
            if end:
                parsed = parsed.replace(hour=23, minute=59, second=59)
            return parsed.replace(tzinfo=timezone.utc)
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(400, f"تاريخ غير صالح: {value}") from exc


def _task_filters(
    query,
    *,
    status: str | None = None,
    assigned_to: str | None = None,
    created_by: str | None = None,
    search: str | None = None,
):
    if status:
        query = query.where(Task.status == status)
    if assigned_to:
        query = query.where(Task.assigned_to == assigned_to)
    if created_by:
        query = query.where(Task.created_by == created_by)
    if search:
        like = f"%{search.strip()}%"
        query = query.where(or_(Task.title.like(like), Task.description.like(like)))
    return query


def _result_payload(task: Task) -> dict[str, Any]:
    try:
        parsed = json.loads(task.result or "{}")
    except json.JSONDecodeError:
        parsed = {}
    return parsed if isinstance(parsed, dict) else {}


def _artifacts_for(tasks: list[Task]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    artifacts: list[dict[str, Any]] = []
    for task in tasks:
        for item in _result_payload(task).get("deliverables", []):
            relative = str(item).replace("\\", "/").lstrip("/")
            if not relative or relative in seen:
                continue
            candidate = (WORKSPACE_DIR / relative).resolve()
            if candidate.is_file() and WORKSPACE_DIR.resolve() in candidate.parents:
                seen.add(relative)
                artifacts.append(
                    {
                        "name": candidate.name,
                        "path": relative,
                        "size": candidate.stat().st_size,
                        "task_id": task.id,
                        "task_title": task.title,
                        "url": f"/api/tasks/{task.id}/artifacts/{relative}",
                    }
                )
    return artifacts


# --------------------------------------------------------------------------- health
@router.get("/health")
async def health() -> dict[str, Any]:
    info = await company.refresh_ollama()
    return {
        "status": "ok",
        "service": "Mustafa AI Virtual Company",
        "version": "1.0.0",
        "ollama": info["ollama"],
        "models": [m["name"] for m in info["models"]],
        "paused": company.paused,
        "stopped": company.stopped,
        "max_concurrency": company.setting("max_concurrency", 2),
        "settings": company.get_settings(),
        "auth": {
            "enabled": auth_enabled(),
            "mode": "api-keys" if auth_enabled() else "local-dev-open",
            "warning": None if auth_enabled() else "ENTERPRISE_API_KEYS غير مضبوط: المصادقة معطلة (وضع تطوير محلي فقط)",
        },
    }


@router.get("/ready")
async def ready() -> JSONResponse:
    """Readiness probe: database must answer; Ollama may be degraded.

    The office UI and stored data remain useful while Ollama restarts, so a
    missing Ollama reports ``degraded`` instead of failing readiness.
    """
    db_ok, db_error = True, None
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - exercised only on DB failure
        db_ok, db_error = False, str(exc)
    ollama_ok = False
    try:
        import httpx

        async with httpx.AsyncClient(timeout=httpx.Timeout(2.0, connect=1.0), trust_env=False) as client:
            response = await client.get(f"{OLLAMA_BASE_URL}/api/version")
            ollama_ok = response.status_code == 200
    except Exception:
        ollama_ok = False
    status = "ready" if db_ok and ollama_ok else ("degraded" if db_ok else "not_ready")
    return JSONResponse(
        {
            "status": status,
            "database": {"ok": db_ok, "error": db_error},
            "ollama": {"ok": ollama_ok, "base_url": OLLAMA_BASE_URL},
            "auth_enabled": auth_enabled(),
        },
        status_code=200 if db_ok else 503,
    )


@router.get("/metrics")
async def metrics() -> dict[str, Any]:
    """Enterprise KPIs computed from real stored data (no synthetic numbers)."""
    with SessionLocal() as db:
        by_status = {
            status: count
            for status, count in db.execute(
                select(Task.status, func.count(Task.id)).group_by(Task.status)
            ).all()
        }
        completed = by_status.get("completed", 0)
        failed = by_status.get("failed", 0)
        finished = completed + failed
        durations = [
            (t.completed_at - t.started_at).total_seconds()
            for t in db.scalars(
                select(Task).where(
                    Task.status == "completed",
                    Task.started_at.is_not(None),
                    Task.completed_at.is_not(None),
                )
            ).all()
            if t.completed_at and t.started_at and t.completed_at >= t.started_at
        ]
        tool_by_status = {
            status: count
            for status, count in db.execute(
                select(ToolExecution.status, func.count(ToolExecution.id)).group_by(ToolExecution.status)
            ).all()
        }
        employees_total = db.scalar(
            select(func.count(Employee.id)).where(Employee.archived.is_(False))
        ) or 0
        employees_online = db.scalar(
            select(func.count(Employee.id)).where(
                Employee.archived.is_(False), Employee.online.is_(True)
            )
        ) or 0
        employees_working = db.scalar(
            select(func.count(Employee.id)).where(
                Employee.archived.is_(False),
                Employee.online.is_(True),
                Employee.current_task_id.is_not(None),
            )
        ) or 0
    tool_total = sum(tool_by_status.values())
    tool_errors = sum(c for st, c in tool_by_status.items() if st not in {"ok", "pending_approval"})
    return {
        "generated_at": utcnow().isoformat(),
        "tasks": {
            "total": sum(by_status.values()),
            "by_status": by_status,
            "success_rate": round(completed / finished, 4) if finished else None,
            "pending_approvals": by_status.get("awaiting_approval", 0),
            "avg_completion_seconds": round(sum(durations) / len(durations), 1) if durations else None,
            "completed_with_timing": len(durations),
        },
        "employees": {
            "total": employees_total,
            "online": employees_online,
            "working": employees_working,
        },
        "tool_executions": {
            "total": tool_total,
            "by_status": tool_by_status,
            "error_rate": round(tool_errors / tool_total, 4) if tool_total else None,
        },
    }


@router.get("/models")
async def models() -> dict[str, Any]:
    info = await company.refresh_ollama()
    return info


@router.get("/state")
async def state() -> dict[str, Any]:
    return await company.snapshot()


@router.get("/tools")
async def tools() -> list[dict[str, Any]]:
    return [{"name": name, "description": description} for name, description in TOOL_CATALOG.items()]


# ------------------------------------------------------------------------- employees
@router.get("/employees")
async def employees(include_archived: bool = False) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        query = select(Employee).order_by(Employee.created_at)
        if not include_archived:
            query = query.where(Employee.archived.is_(False))
        rows = db.scalars(query).all()
        return [company.employee_dto(row) for row in rows]


@router.post("/employees", status_code=201)
async def hire_employee(body: HireEmployeeRequest) -> dict[str, Any]:
    try:
        employee = await EmployeeFactory(company).provision(body)
    except (ProvisioningError, OfficeCapacityError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return company.employee_dto(employee)


@router.get("/skills")
async def skills() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        return [
            {
                "id": s.id,
                "name": s.name,
                "description": s.description,
                "version": s.version,
                "category": s.category,
                "content": s.content[:2000],
            }
            for s in db.query(Skill).order_by(Skill.name).all()
        ]


@router.post("/skills", status_code=201)
async def create_skill(body: SkillCreate) -> dict[str, Any]:
    with SessionLocal() as db:
        if db.query(Skill).filter(Skill.name == body.name).one_or_none():
            raise HTTPException(409, "يوجد مهارة بهذا الاسم بالفعل")
        skill = Skill(
            id=new_id("skill"),
            name=body.name,
            description=body.description,
            version=body.version,
            category=body.category,
            content=body.content,
        )
        db.add(skill)
        db.commit()
        db.refresh(skill)
        payload = {
            "id": skill.id,
            "name": skill.name,
            "description": skill.description,
            "version": skill.version,
            "category": skill.category,
        }
    await company.publish(event("skill.created", message=f"أُضيفت مهارة: {body.name}"))
    return payload


@router.delete("/skills/{skill_id}")
async def delete_skill(skill_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        skill = db.get(Skill, skill_id)
        if not skill:
            raise HTTPException(404, "المهارة غير موجودة")
        name = skill.name
        db.query(EmployeeSkill).filter(EmployeeSkill.skill_id == skill_id).delete()
        db.delete(skill)
        db.commit()
    await company.publish(event("skill.deleted", message=f"حُذفت مهارة: {name}"))
    return {"ok": True}


@router.get("/office/workstations")
async def workstations() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        return [
            {
                "id": w.id,
                "zone_id": w.zone_id,
                "x": w.position_x,
                "y": w.position_y,
                "z": w.position_z,
                "rotation": w.rotation,
                "status": w.status,
                "employee_id": w.employee_id,
            }
            for w in db.query(Workstation).order_by(Workstation.id).all()
        ]


@router.get("/employees/{employee_id}/provisioning-status")
async def provisioning_status(employee_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee:
            raise HTTPException(404, "الموظف غير موجود")
        logs = (
            db.query(ProvisioningLog)
            .filter(ProvisioningLog.employee_id == employee_id)
            .order_by(ProvisioningLog.created_at)
            .all()
        )
        return {
            "employee_id": employee_id,
            "status": employee.provisioning_status,
            "logs": [
                {
                    "operation": l.operation,
                    "status": l.status,
                    "details": l.details,
                    "created_at": company._iso(l.created_at),
                }
                for l in logs
            ],
        }


@router.get("/employees/{employee_id}")
async def employee_detail(employee_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee:
            raise HTTPException(404, "الموظف غير موجود")
        tasks = db.scalars(
            select(Task)
            .where((Task.assigned_to == employee_id) | (Task.created_by == employee_id))
            .order_by(Task.created_at.desc())
            .limit(40)
        ).all()
        activities = db.scalars(
            select(Activity)
            .where(Activity.employee_id == employee_id)
            .order_by(Activity.created_at.desc())
            .limit(40)
        ).all()
        messages = db.scalars(
            select(Message)
            .where((Message.sender_id == employee_id) | (Message.recipient_id == employee_id))
            .order_by(Message.created_at.desc())
            .limit(30)
        ).all()
        tool_rows = db.scalars(
            select(ToolExecution)
            .where(ToolExecution.agent_id == employee_id)
            .order_by(ToolExecution.created_at.desc())
            .limit(30)
        ).all()
        skill_rows = db.scalars(
            select(Skill)
            .join(EmployeeSkill, EmployeeSkill.skill_id == Skill.id)
            .where(EmployeeSkill.employee_id == employee_id)
        ).all()
        permission_rows = db.scalars(
            select(EmployeePermission).where(EmployeePermission.employee_id == employee_id)
        ).all()
        return {
            **company.employee_dto(employee),
            "tasks": [company.task_dto(t) for t in tasks],
            "activities": [
                {
                    "id": a.id,
                    "type": a.type,
                    "task_id": a.task_id,
                    "message": a.message,
                    "created_at": company._iso(a.created_at),
                }
                for a in activities
            ],
            "messages": [
                {
                    "id": m.id,
                    "sender_id": m.sender_id,
                    "recipient_id": m.recipient_id,
                    "task_id": m.task_id,
                    "content": m.content,
                    "conversation_id": m.conversation_id,
                    "message_type": m.message_type,
                    "parent_message_id": m.parent_message_id,
                    "created_at": company._iso(m.created_at),
                }
                for m in messages
            ],
            "tool_executions": [
                {
                    "id": t.id,
                    "tool": t.tool,
                    "status": t.status,
                    "requires_approval": t.requires_approval,
                    "approved": t.approved,
                    "result": t.result[:1200],
                    "created_at": company._iso(t.created_at),
                }
                for t in tool_rows
            ],
            "skills": [
                {
                    "id": s.id,
                    "name": s.name,
                    "description": s.description,
                    "version": s.version,
                    "category": s.category,
                }
                for s in skill_rows
            ],
            "permissions": [
                {"tool_name": p.tool_name, "permission_level": p.permission_level}
                for p in permission_rows
            ],
            "effective_tools": sorted(tools_for_employee(db, employee)),
        }


@router.patch("/employees/{employee_id}")
async def update_employee(employee_id: str, body: EmployeeUpdate) -> dict[str, Any]:
    values = body.model_dump(exclude_none=True)
    if values.get("office_type") not in {None, "shared", "private", "none"}:
        raise HTTPException(400, "نوع المكتب غير صالح")
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee:
            raise HTTPException(404, "الموظف غير موجود")
        for key, value in values.items():
            setattr(employee, key, value)
        db.commit()
        db.refresh(employee)
        payload = company.employee_dto(employee)
    await company.publish(
        event("employee.updated", employee_id=employee_id, message="تم تحديث بيانات الموظف")
    )
    return payload


@router.post("/employees/{employee_id}/archive")
async def archive_employee(employee_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee:
            raise HTTPException(404, "الموظف غير موجود")
        employee.archived = True
        employee.online = False
        employee.provisioning_status = "archived"
        release_pod(db, employee, archive=True)
        workstation = (
            db.query(Workstation).filter(Workstation.employee_id == employee_id).one_or_none()
        )
        if workstation:
            workstation.employee_id = None
            workstation.status = "available"
            workstation.goal_id = None
        db.commit()
        markdown_memory.append_agent(
            employee_id, "أرشفة الوكيل وتحرير المكتب",
            "- أُرشف الوكيل وحُرّر مكتبه المؤقت.\n"
            "- ملف MEMORY.md هذا باقٍ كاملاً للمهام القادمة.",
            name=employee.name, title=employee.title, role_key=employee.role_key,
        )
        markdown_memory.append_company(
            "أرشفة وكيل", f"- `{employee_id}` أُرشف وحُرّر مكتبه المؤقت؛ ذاكرته باقية.")
    await company.publish(
        event("employee.archived", employee_id=employee_id, message="تمت أرشفة الموظف وتحرير المكتب")
    )
    return {"ok": True, "employee_id": employee_id, "archived": True}


@router.post("/employees/{employee_id}/restore")
async def restore_employee(employee_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee:
            raise HTTPException(404, "الموظف غير موجود")
        employee.archived = False
        employee.online = True
        employee.status = "idle"
        employee.animation_state = "idle"
        employee.provisioning_status = "active"
        db.commit()
        db.refresh(employee)
        payload = company.employee_dto(employee)
    await company.publish(
        event("employee.restored", employee_id=employee_id, message="أُعيد الموظف إلى العمل")
    )
    return payload


@router.get("/employees/{employee_id}/permissions")
async def employee_permissions(employee_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        if not db.get(Employee, employee_id):
            raise HTTPException(404, "الموظف غير موجود")
        return [
            {"tool_name": p.tool_name, "permission_level": p.permission_level}
            for p in db.query(EmployeePermission)
            .filter(EmployeePermission.employee_id == employee_id)
            .all()
        ]


@router.put("/employees/{employee_id}/permissions")
async def update_permissions(employee_id: str, body: PermissionsUpdate) -> dict[str, Any]:
    normalized = normalize_permissions(body.tools)
    unknown = [tool for tool in body.tools if normalize_tool_name(tool) not in TOOL_CATALOG]
    with SessionLocal() as db:
        if not db.get(Employee, employee_id):
            raise HTTPException(404, "الموظف غير موجود")
        db.query(EmployeePermission).filter(
            EmployeePermission.employee_id == employee_id
        ).delete()
        for tool in normalized:
            db.add(
                EmployeePermission(
                    employee_id=employee_id, tool_name=tool, permission_level="allow"
                )
            )
        db.commit()
    await company.publish(
        event(
            "employee.permissions_updated",
            employee_id=employee_id,
            message=f"حُدّثت صلاحيات الموظف ({len(normalized)} أداة)",
            data={"tools": normalized, "ignored": unknown},
        )
    )
    return {"ok": True, "tools": normalized, "ignored": unknown}


@router.post("/employees/{employee_id}/skills")
async def attach_skill(employee_id: str, body: SkillAttach) -> dict[str, Any]:
    with SessionLocal() as db:
        if not db.get(Employee, employee_id):
            raise HTTPException(404, "الموظف غير موجود")
        skill = db.get(Skill, body.skill_id)
        if not skill:
            raise HTTPException(404, "المهارة غير موجودة")
        existing = (
            db.query(EmployeeSkill)
            .filter(
                EmployeeSkill.employee_id == employee_id,
                EmployeeSkill.skill_id == body.skill_id,
            )
            .one_or_none()
        )
        if existing:
            raise HTTPException(409, "المهارة مرتبطة بالموظف بالفعل")
        db.add(EmployeeSkill(employee_id=employee_id, skill_id=body.skill_id))
        db.commit()
        name = skill.name
    await company.publish(
        event("employee.skill_attached", employee_id=employee_id, message=f"أُضيفت مهارة: {name}")
    )
    return {"ok": True, "skill_id": body.skill_id}


@router.delete("/employees/{employee_id}/skills/{skill_id}")
async def detach_skill(employee_id: str, skill_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        deleted = (
            db.query(EmployeeSkill)
            .filter(
                EmployeeSkill.employee_id == employee_id,
                EmployeeSkill.skill_id == skill_id,
            )
            .delete()
        )
        db.commit()
    if not deleted:
        raise HTTPException(404, "الارتباط غير موجود")
    await company.publish(
        event("employee.skill_detached", employee_id=employee_id, message="أُزيلت مهارة عن الموظف")
    )
    return {"ok": True}


@router.patch("/employees/{employee_id}/model")
async def update_model(employee_id: str, body: ModelUpdate) -> dict[str, Any]:
    try:
        employee = await company.set_model(employee_id, body.model)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return company.employee_dto(employee)


@router.post("/employees/{employee_id}/break")
async def set_break(employee_id: str, body: BreakUpdate) -> dict[str, Any]:
    with SessionLocal() as db:
        if not db.get(Employee, employee_id):
            raise HTTPException(404, "الموظف غير موجود")
    await company.set_break(employee_id, body.on_break)
    return {"ok": True, "on_break": body.on_break}


@router.post("/employees/{employee_id}/break/end")
async def end_break(employee_id: str) -> dict[str, Any]:
    await company.set_break(employee_id, False)
    return {"ok": True}


# ------------------------------------------------------------------------------ tasks
@router.get("/tasks")
async def tasks(
    status_filter: str | None = None,
    assigned_to: str | None = None,
    created_by: str | None = None,
    search: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        query = select(Task).order_by(Task.created_at.desc()).limit(min(max(limit, 1), 500))
        query = _task_filters(
            query,
            status=status_filter,
            assigned_to=assigned_to,
            created_by=created_by,
            search=search,
        )
        rows = db.scalars(query).all()
        return [company.task_dto(t) for t in rows]


@router.post("/tasks")
async def create_mission(body: MissionCreate) -> dict[str, Any]:
    if company.stopped:
        raise HTTPException(409, "الوكلاء متوقفون. اضغط استئناف أولاً.")
    task = await company.create_mission(body.title, body.description, body.acceptance)
    return company.task_dto(task)


@router.get("/approvals")
async def approvals() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.scalars(
            select(Task)
            .where(Task.status == "awaiting_approval")
            .order_by(Task.created_at.desc())
        ).all()
        return [
            {
                **company.task_dto(t),
                "pending_action": parse_pending_action(t.pending_action),
                "employee": (db.get(Employee, t.assigned_to).name if t.assigned_to else None),
            }
            for t in rows
        ]


@router.get("/tasks/{task_id}")
async def task_detail(task_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        task = db.get(Task, task_id)
        if not task:
            raise HTTPException(404, "المهمة غير موجودة")
        children = db.scalars(select(Task).where(Task.parent_task_id == task_id)).all()
        tool_rows = db.scalars(
            select(ToolExecution)
            .where(ToolExecution.task_id == task_id)
            .order_by(ToolExecution.created_at)
        ).all()
        artifacts = _artifacts_for([task])
        return {
            **company.task_dto(task),
            "pending_action": parse_pending_action(task.pending_action),
            "artifacts": artifacts,
            "dependencies": company.scheduler.dependencies(task_id),
            "dependents": company.scheduler.dependents(task_id),
            "children": [company.task_dto(c) for c in children],
            "tool_executions": [
                {
                    "id": t.id,
                    "tool": t.tool,
                    "status": t.status,
                    "requires_approval": t.requires_approval,
                    "approved": t.approved,
                    "result": t.result[:1200],
                    "created_at": company._iso(t.created_at),
                }
                for t in tool_rows
            ],
        }


@router.patch("/tasks/{task_id}")
async def update_task(task_id: str, body: TaskUpdate) -> dict[str, Any]:
    try:
        task = company.update_task(task_id, **body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    await company.publish(
        event("task.updated", task_id=task_id, message="تم تحديث بيانات المهمة")
    )
    return company.task_dto(task)


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str) -> dict[str, Any]:
    if not company.runner:
        raise HTTPException(409, "المنفذ غير جاهز")
    cancelled = await company.runner.cancel(task_id)
    if not cancelled:
        raise HTTPException(409, "لا يمكن إلغاء هذه المهمة في حالتها الحالية")
    return {"ok": True, "task_id": task_id, "status": "cancelled"}


@router.post("/tasks/{task_id}/retry")
async def retry_task(task_id: str) -> dict[str, Any]:
    try:
        task = company.retry_task(task_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    await company.publish(
        event("task.retried", task_id=task_id, message="أُعيدت المهمة إلى قائمة الانتظار")
    )
    return company.task_dto(task)


@router.post("/tasks/{task_id}/reassign")
async def reassign_task(task_id: str, body: TaskReassign) -> dict[str, Any]:
    try:
        task = company.reassign_task(task_id, body.assignee, body.note)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    await company.publish(
        event(
            "task.reassigned",
            employee_id=task.assigned_to,
            task_id=task_id,
            message=f"أُعيد إسناد المهمة إلى {task.assigned_to}",
        )
    )
    return company.task_dto(task)


@router.delete("/tasks/{task_id}")
async def delete_task(task_id: str) -> dict[str, Any]:
    try:
        deleted = company.delete_task(task_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not deleted:
        raise HTTPException(404, "المهمة غير موجودة")
    await company.publish(event("task.deleted", task_id=task_id, message="حُذفت المهمة"))
    return {"ok": True, "task_id": task_id}


@router.get("/tasks/{task_id}/dependencies")
async def task_dependencies(task_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        if not db.get(Task, task_id):
            raise HTTPException(404, "المهمة غير موجودة")
    return {
        "task_id": task_id,
        "depends_on": company.scheduler.dependencies(task_id),
        "dependents": company.scheduler.dependents(task_id),
    }


@router.post("/tasks/{task_id}/dependencies", status_code=201)
async def add_task_dependency(task_id: str, body: TaskDependencyCreate) -> dict[str, Any]:
    try:
        result = company.scheduler.add_dependency(task_id, body.depends_on_task_id)
    except SchedulerError as exc:
        raise HTTPException(400, str(exc)) from exc
    await company.publish(
        event(
            "task.dependency_added",
            task_id=task_id,
            message="أُضيفت اعتمادية حقيقية بين المهمتين",
            data={"depends_on_task_id": body.depends_on_task_id},
        )
    )
    with SessionLocal() as db:
        task = db.get(Task, task_id)
    return {**result, "status": task.status if task else result.get("status")}


@router.delete("/tasks/{task_id}/dependencies/{depends_on_task_id}")
async def remove_task_dependency(task_id: str, depends_on_task_id: str) -> dict[str, Any]:
    removed = company.scheduler.remove_dependency(task_id, depends_on_task_id)
    if not removed:
        raise HTTPException(404, "الاعتمادية غير موجودة")
    await company.publish(
        event("task.dependency_removed", task_id=task_id, message="أُزيلت الاعتمادية")
    )
    return {"ok": True}


@router.post("/tasks/{task_id}/schedule")
async def schedule_task(task_id: str, body: TaskScheduleUpdate) -> dict[str, Any]:
    try:
        result = company.scheduler.schedule_task(task_id, body.scheduled_at)
    except SchedulerError as exc:
        raise HTTPException(400, str(exc)) from exc
    await company.publish(
        event(
            "task.scheduled",
            task_id=task_id,
            message=(
                f"جُدولت المهمة للتنفيذ في {body.scheduled_at.isoformat()}"
                if body.scheduled_at
                else "أُزيلت جدولة المهمة"
            ),
            data={"scheduled_at": result.get("scheduled_at")},
        )
    )
    if result.get("status") == "queued":
        company.enqueue(task_id)
    return result


@router.get("/planning/graph")
async def planning_graph(limit: int = 200) -> dict[str, Any]:
    from app.database.models import TaskDependency

    with SessionLocal() as db:
        tasks = db.scalars(
            select(Task).order_by(Task.created_at.desc()).limit(max(1, min(limit, 500)))
        ).all()
        task_ids = {task.id for task in tasks}
        edges = [
            {
                "task_id": row.task_id,
                "depends_on_task_id": row.depends_on_task_id,
            }
            for row in db.scalars(select(TaskDependency)).all()
            if row.task_id in task_ids and row.depends_on_task_id in task_ids
        ]
        return {
            "tasks": [company.task_dto(task) for task in tasks],
            "dependencies": edges,
            "waiting": [
                company.task_dto(task)
                for task in tasks
                if task.status in {"blocked", "scheduled", "dependency_failed"}
            ],
            "scheduled": [
                company.task_dto(task)
                for task in tasks
                if task.scheduled_at is not None
            ],
        }


@router.get("/tasks/{task_id}/artifacts/{file_path:path}")
async def task_artifact(task_id: str, file_path: str) -> FileResponse:
    with SessionLocal() as db:
        if not db.get(Task, task_id):
            raise HTTPException(404, "المهمة غير موجودة")
    candidate = (WORKSPACE_DIR / file_path).resolve()
    if WORKSPACE_DIR.resolve() not in candidate.parents or not candidate.is_file():
        raise HTTPException(404, "الملف غير موجود ضمن مخرجات المهمة")
    return FileResponse(candidate, filename=candidate.name)


@router.post("/tasks/{task_id}/approve")
async def approve_task(task_id: str, body: TaskDecision) -> dict[str, Any]:
    if not company.runner:
        raise HTTPException(409, "المنفذ غير جاهز")
    try:
        result = await company.runner.resolve_approval(task_id, True, body.note)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return result


@router.post("/tasks/{task_id}/reject")
async def reject_task(task_id: str, body: TaskDecision) -> dict[str, Any]:
    if not company.runner:
        raise HTTPException(409, "المنفذ غير جاهز")
    try:
        result = await company.runner.resolve_approval(task_id, False, body.note)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return result


# --------------------------------------------------------------------------- memory
@router.get("/memory/stats")
async def memory_stats() -> dict[str, Any]:
    return company.memory.stats()


@router.get("/memory")
async def memory_entries(
    query: str | None = None,
    kind: str | None = None,
    employee_id: str | None = None,
    limit: int = 30,
) -> dict[str, Any]:
    if query and query.strip():
        return await company.memory.search(
            query, limit=limit, kind=kind, employee_id=employee_id
        )
    return {
        "entries": company.memory.list_entries(
            limit=limit, kind=kind, employee_id=employee_id
        ),
        "embedding_used": False,
        "model": company.memory.stats().get("embedding_model", ""),
        "query": "",
    }


@router.post("/memory", status_code=201)
async def create_memory(body: MemoryCreate) -> dict[str, Any]:
    try:
        entry = await company.memory.capture(
            kind=body.kind,
            title=body.title,
            content=body.content,
            employee_id=body.employee_id,
            task_id=body.task_id,
            source_type="manual",
            tags=body.tags,
            importance=body.importance,
            embed=body.embed,
        )
    except MemoryError as exc:
        raise HTTPException(400, str(exc)) from exc
    await company.publish(
        event(
            "memory.captured",
            employee_id=body.employee_id,
            task_id=body.task_id,
            message=f"حُفظت ذكرى طويلة المدى: {body.title[:120]}",
            data={"entry_id": entry["id"], "kind": entry["kind"]},
        )
    )
    return entry


@router.delete("/memory/{entry_id}")
async def delete_memory(entry_id: str) -> dict[str, Any]:
    if not company.memory.delete(entry_id):
        raise HTTPException(404, "الذكرى غير موجودة")
    return {"ok": True, "entry_id": entry_id}


# ------------------------------------------------------------------------- activity
@router.get("/activity")
async def activity(limit: int = 50) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.scalars(
            select(Activity).order_by(Activity.created_at.desc()).limit(min(limit, 300))
        ).all()
        return [
            {
                "id": a.id,
                "type": a.type,
                "employee_id": a.employee_id,
                "task_id": a.task_id,
                "message": a.message,
                "data": json.loads(a.payload or "{}"),
                "created_at": company._iso(a.created_at),
            }
            for a in rows
        ]


@router.get("/messages")
async def messages(
    limit: int = 50,
    employee_id: str | None = None,
    conversation_id: str | None = None,
) -> list[dict[str, Any]]:
    query = select(Message).order_by(Message.created_at.desc()).limit(min(limit, 300))
    if employee_id:
        query = query.where(
            (Message.sender_id == employee_id) | (Message.recipient_id == employee_id)
        )
    if conversation_id:
        query = query.where(Message.conversation_id == conversation_id)
    with SessionLocal() as db:
        rows = db.scalars(query).all()
        return [
            {
                "id": m.id,
                "sender_id": m.sender_id,
                "recipient_id": m.recipient_id,
                "task_id": m.task_id,
                "content": m.content,
                "conversation_id": m.conversation_id,
                "message_type": m.message_type,
                "parent_message_id": m.parent_message_id,
                "created_at": company._iso(m.created_at),
            }
            for m in rows
        ]


@router.post("/messages", status_code=201)
async def send_message(body: MessageCreate) -> dict[str, Any]:
    with SessionLocal() as db:
        if body.idempotency_key:
            existing = db.query(Message).filter(Message.idempotency_key == body.idempotency_key).one_or_none()
            if existing:
                return JSONResponse(status_code=200, content={"id": existing.id, "task_id": existing.task_id, "recipient_id": existing.recipient_id, "content": existing.content, "conversation_id": existing.conversation_id, "message_type": existing.message_type, "hop_count": existing.hop_count})
        recipient = db.get(Employee, body.recipient_id)
        if not recipient or recipient.archived:
            raise HTTPException(404, "الموظف المستلم غير موجود")
    task = company.create_task(
        title=f"رسالة من {body.sender_id}: {body.content[:80]}",
        description=body.content,
        acceptance="الرد على الرسالة وتنفيذ المطلوب إن وُجد",
        assigned_to=body.recipient_id,
        created_by=body.sender_id,
        priority=1,
    )
    with SessionLocal() as db:
        message = Message(
            sender_id=body.sender_id,
            recipient_id=body.recipient_id,
            task_id=task.id,
            content=body.content,
            conversation_id=body.conversation_id or f"conv_{task.id}",
            message_type=body.message_type,
            hop_count=body.hop_count,
            parent_message_id=body.parent_message_id,
            idempotency_key=body.idempotency_key,
        )
        db.add(message)
        db.commit()
        db.refresh(message)
    await company.assign_task(task, message=f"رسالة جديدة من {body.sender_id}")
    return {
        "id": message.id,
        "task_id": task.id,
        "recipient_id": body.recipient_id,
        "content": body.content,
        "conversation_id": message.conversation_id,
        "message_type": message.message_type,
        "hop_count": message.hop_count,
    }


# ------------------------------------------------------------------------ controls
@router.post("/control/pause")
async def pause() -> dict[str, Any]:
    await company.pause()
    return {"ok": True, "paused": True}


@router.post("/control/resume")
async def resume() -> dict[str, Any]:
    await company.resume()
    return {"ok": True, "paused": False}


@router.post("/control/stop")
async def stop() -> dict[str, Any]:
    await company.stop_all()
    return {"ok": True, "stopped": True}


# ------------------------------------------------------------------------- meetings
def _meeting_dto(meeting: Meeting) -> dict[str, Any]:
    return {
        "id": meeting.id,
        "title": meeting.title,
        "participants": json.loads(meeting.participants or "[]"),
        "agenda": meeting.agenda,
        "minutes": meeting.minutes,
        "started_at": company._iso(meeting.started_at),
        "ended_at": company._iso(meeting.ended_at),
        "active": meeting.ended_at is None,
    }


@router.get("/meetings")
async def list_meetings(limit: int = 100, active_only: bool = False) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        query = (
            select(Meeting).order_by(Meeting.started_at.desc()).limit(min(max(limit, 1), 500))
        )
        if active_only:
            query = query.where(Meeting.ended_at.is_(None))
        return [_meeting_dto(m) for m in db.scalars(query).all()]


@router.post("/meetings")
async def start_meeting(body: MeetingCreate) -> dict[str, Any]:
    with SessionLocal() as db:
        participants: list[str] = []
        for raw in body.participants:
            employee = resolve_assignee(db, raw)
            if employee and employee.id not in participants:
                participants.append(employee.id)
        if not participants:
            seed = ["ceo-assistant", "cto"]
            participants = [
                e.id
                for e in db.scalars(
                    select(Employee).where(Employee.id.in_(seed), Employee.archived.is_(False))
                ).all()
            ]
    if not participants:
        raise HTTPException(400, "لا يوجد مشاركون صالحون في الاجتماع")
    try:
        meeting = await company.start_meeting(body.title, participants, body.agenda)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _meeting_dto(meeting)


@router.post("/meetings/{meeting_id}/end")
async def end_meeting(meeting_id: str, body: MeetingEnd) -> dict[str, Any]:
    try:
        result = await company.end_meeting(
            meeting_id,
            minutes=body.minutes,
            action_items=[item.model_dump() for item in body.action_items],
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return result


# --------------------------------------------------------------------------- audit
@router.get("/audit")
async def audit(
    agent_id: str | None = None,
    tool: str | None = None,
    status_filter: str | None = None,
    start: str | None = None,
    end: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    start_dt = _parse_date(start)
    end_dt = _parse_date(end, end=True)
    with SessionLocal() as db:
        query = select(ToolExecution)
        if agent_id:
            query = query.where(ToolExecution.agent_id == agent_id)
        if tool:
            query = query.where(ToolExecution.tool == tool)
        if status_filter:
            query = query.where(ToolExecution.status == status_filter)
        if start_dt:
            query = query.where(ToolExecution.created_at >= start_dt)
        if end_dt:
            query = query.where(ToolExecution.created_at <= end_dt)
        total = len(db.scalars(query).all())
        rows = db.scalars(
            query.order_by(ToolExecution.created_at.desc())
            .offset(max(offset, 0))
            .limit(min(max(limit, 1), 500))
        ).all()
        employees = {e.id: e.name for e in db.scalars(select(Employee)).all()}
        return {
            "total": total,
            "items": [
                {
                    "id": t.id,
                    "agent_id": t.agent_id,
                    "agent_name": employees.get(t.agent_id, t.agent_id),
                    "task_id": t.task_id,
                    "tool": t.tool,
                    "status": t.status,
                    "requires_approval": t.requires_approval,
                    "approved": t.approved,
                    "args": json.loads(t.args or "{}"),
                    "result": t.result[:2000],
                    "created_at": company._iso(t.created_at),
                }
                for t in rows
            ],
        }


@router.get("/audit.csv")
async def audit_csv(
    agent_id: str | None = None,
    tool: str | None = None,
    status_filter: str | None = None,
) -> StreamingResponse:
    data = await audit(agent_id=agent_id, tool=tool, status_filter=status_filter, limit=500)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["id", "agent_id", "agent_name", "task_id", "tool", "status", "requires_approval", "approved", "created_at"]
    )
    for item in data["items"]:
        writer.writerow(
            [
                item["id"],
                item["agent_id"],
                item["agent_name"],
                item["task_id"] or "",
                item["tool"],
                item["status"],
                item["requires_approval"],
                item["approved"],
                item["created_at"] or "",
            ]
        )
    content = "\ufeff" + buffer.getvalue()
    return StreamingResponse(
        io.BytesIO(content.encode("utf-8")),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=audit.csv"},
    )



# ------------------------------------------------------------------------- conversations
@router.get("/conversations")
async def list_conversations(active_only: bool = False, limit: int = 50) -> dict[str, Any]:
    return {"conversations": company.conversations.list_conversations(active_only=active_only, limit=limit)}


@router.post("/conversations", status_code=201)
async def start_conversation(body: ConversationStart) -> dict[str, Any]:
    try:
        conv = await company.conversations.start_conversation(
            kind=body.kind,
            topic=body.topic,
            context=body.context,
            participants=body.participants,
            started_by=body.started_by,
            task_id=body.task_id,
            project_ref=body.project_ref,
            max_turns=body.max_turns,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return conv


@router.post("/conversations/generate", status_code=201)
async def generate_conversation(body: ConversationGenerate) -> dict[str, Any]:
    model = company._conversation_model()
    if not model:
        raise HTTPException(503, "لا يوجد نموذج محلي متاح لتوليد الحوار.")
    conv = await company.conversations.generate_conversation(
        trigger=body.trigger,
        employee_ids=body.participants,
        topic=body.topic,
        context=body.context,
        task_id=body.task_id,
        kind=body.kind,
        language=body.language,
        style=body.style,
        model=model,
        max_turns=body.max_turns,
    )
    if not conv:
        raise HTTPException(
            409,
            "تعذّر توليد محادثة صالحة الآن (النموذج غير متاح أو حارس المحادثات رفض أو الناتج غير مطابق).",
        )
    return conv


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str) -> dict[str, Any]:
    conv = company.conversations.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(404, "المحادثة غير موجودة")
    return conv


@router.post("/conversations/{conversation_id}/messages", status_code=201)
async def add_conversation_message(conversation_id: str, body: ConversationMessageCreate) -> dict[str, Any]:
    try:
        msg = await company.conversations.add_message(
            conversation_id,
            speaker_id=body.speaker_id,
            content=body.content,
            kind=body.kind,
            meta=body.meta,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return msg


@router.post("/conversations/{conversation_id}/end")
async def end_conversation(conversation_id: str, body: ConversationEnd | None = None) -> dict[str, Any]:
    try:
        conv = await company.conversations.end_conversation(conversation_id, reason=(body.reason if body else "completed"))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return conv


# ------------------------------------------------------------------------- presentations / showcase
@router.get("/presentations")
async def list_presentations(status: str | None = None, limit: int = 100) -> dict[str, Any]:
    return {"presentations": company.presentations.list(status=status, limit=limit)}


@router.post("/presentations", status_code=201)
async def create_presentation(body: PresentationCreate) -> dict[str, Any]:
    try:
        return await company.presentations.create(body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/presentations/{presentation_id}")
async def get_presentation(presentation_id: str) -> dict[str, Any]:
    row = company.presentations.get(presentation_id)
    if not row:
        raise HTTPException(404, "العرض غير موجود")
    return row


@router.patch("/presentations/{presentation_id}")
async def update_presentation(presentation_id: str, body: PresentationUpdate) -> dict[str, Any]:
    try:
        return await company.presentations.update(presentation_id, body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/presentations/{presentation_id}/schedule")
async def schedule_presentation(presentation_id: str) -> dict[str, Any]:
    try:
        return await company.presentations.schedule(presentation_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/presentations/{presentation_id}/ready")
async def ready_presentation(presentation_id: str) -> dict[str, Any]:
    try:
        return await company.presentations.mark_ready(presentation_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/presentations/{presentation_id}/start")
async def start_presentation(presentation_id: str) -> dict[str, Any]:
    try:
        return await company.presentations.start(presentation_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/presentations/{presentation_id}/slide")
async def set_presentation_slide(presentation_id: str, body: PresentationAction) -> dict[str, Any]:
    if body.slide_index is None:
        raise HTTPException(400, "slide_index مطلوب")
    try:
        return await company.presentations.set_slide(presentation_id, body.slide_index)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


async def _route_presentation_feedback(
    presentation: dict[str, Any],
    *,
    note: str,
    decision: str | None,
) -> str | None:
    """Deliver CEO notes on a showcase to its real presenter as a task.

    The presenter (the developer by default) receives the notes as actionable
    work instead of a dead comment. Returns the created task id, if any.
    """
    cleaned = (note or "").strip()
    if not cleaned and decision not in {"changes_requested", "rejected"}:
        return None
    presenter_id = str(presentation.get("presenter_employee_id") or "")
    if not presenter_id or company.stopped:
        return None
    with SessionLocal() as db:
        presenter = db.get(Employee, presenter_id)
        if presenter is None or presenter.archived:
            return None
        presenter_name = presenter.name
    task = company.create_task(
        title=f"ملاحظات على العرض: {presentation.get('title', '')}"[:240],
        description=(
            f"ملاحظات المدير التنفيذي على العرض «{presentation.get('title', '')}» "
            f"({presentation.get('id', '')}) المقدّم من {presenter_name}.\n"
            f"القرار: {decision or presentation.get('ceo_decision') or 'pending'}\n"
            f"الملاحظات: {cleaned or 'طلب تعديلات دون نص إضافي'}\n"
            f"رابط العرض: {presentation.get('app_url') or 'غير متوفر'}\n"
            "عالج الملاحظات، حدّث العرض أو الملفات المعنية، ثم أبلغ المدير التنفيذي بالنتيجة."
        ),
        acceptance="معالجة كل ملاحظة موثقة وتحديث العرض أو الملفات المعنية.",
        assigned_to=presenter_id,
        created_by="ceo",
        priority=1,
    )
    await company.assign_task(task, message=f"ملاحظات المدير التنفيذي على العرض: {presentation.get('title', '')}")
    return task.id


@router.post("/presentations/{presentation_id}/complete")
async def complete_presentation(presentation_id: str, body: PresentationAction | None = None) -> dict[str, Any]:
    note = body.note if body else ""
    decision = body.decision if body else None
    try:
        presentation = await company.presentations.complete(
            presentation_id,
            note=note,
            decision=decision,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    feedback_task_id = await _route_presentation_feedback(
        presentation, note=note, decision=decision
    )
    return {**presentation, "feedback_task_id": feedback_task_id}


@router.post("/presentations/{presentation_id}/cancel")
async def cancel_presentation(presentation_id: str, body: PresentationAction | None = None) -> dict[str, Any]:
    note = body.note if body else ""
    try:
        presentation = await company.presentations.cancel(presentation_id, note=note)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    feedback_task_id = await _route_presentation_feedback(
        presentation, note=note, decision=None
    )
    return {**presentation, "feedback_task_id": feedback_task_id}

# ------------------------------------------------------------------------- settings
@router.get("/settings")
async def get_settings() -> dict[str, Any]:
    return {
        "values": company.get_settings(),
        "limits": {
            "max_steps": {"min": 1, "max": 20, "type": "int"},
            "temperature": {"min": 0.0, "max": 1.0, "type": "float"},
            "num_ctx": {"min": 1024, "max": 65536, "type": "int"},
            "max_concurrency": {"min": 1, "max": 8, "type": "int"},
            "reports_limit": {"min": 20, "max": 1000, "type": "int"},
            "auto_recover": {"type": "bool"},
            "run_tests_requires_approval": {"type": "bool"},
            "conversations_ambient_enabled": {"type": "bool"},
            "conversations_ambient_level": {"type": "enum", "options": ["low", "medium", "high"]},
            "conversations_spatial_range": {"min": 2, "max": 30, "type": "int"},
            "conversations_dialogue_style": {"type": "enum", "options": ["natural", "professional", "mixed"]},
            "conversations_language": {"type": "enum", "options": ["ar", "en", "mixed"]},
            "conversations_mode": {"type": "enum", "options": ["event-driven"]},
            "voice_enabled": {"type": "bool"},
        },
    }


@router.put("/settings")
async def update_settings(body: SettingsUpdate) -> dict[str, Any]:
    try:
        values = await company.update_settings(body.values)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "values": values}


# -------------------------------------------------------------------------- backup
@router.get("/backups")
async def list_backups() -> list[dict[str, Any]]:
    folder = _db_path().parent / "backups"
    if not folder.exists():
        return []
    return [
        {"name": path.name, "size": path.stat().st_size, "created_at": company._iso(datetime.fromtimestamp(path.stat().st_mtime, timezone.utc))}
        for path in sorted(folder.glob("company-*.db"), reverse=True)
    ]


@router.post("/backups", status_code=201)
async def create_backup() -> dict[str, Any]:
    source = _db_path()
    if not source.exists():
        raise HTTPException(404, "قاعدة البيانات غير موجودة")
    folder = source.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    destination = folder / f"company-{stamp}.db"
    with sqlite3.connect(source) as src, sqlite3.connect(destination) as dst:
        src.backup(dst)
    await company.publish(
        event("system.backup_created", message=f"أُنشئ نسخ احتياطي: {destination.name}")
    )
    return {
        "ok": True,
        "name": destination.name,
        "size": destination.stat().st_size,
    }


@router.get("/backups/{name}")
async def download_backup(name: str) -> FileResponse:
    folder = (_db_path().parent / "backups").resolve()
    candidate = (folder / name).resolve()
    if folder not in candidate.parents or candidate.suffix != ".db" or not candidate.is_file():
        raise HTTPException(404, "النسخة الاحتياطية غير موجودة")
    return FileResponse(candidate, filename=candidate.name)


# -------------------------------------------------------------------------- reports
def _report_data(
    db,
    *,
    start_dt: datetime | None,
    end_dt: datetime | None,
    employee_id: str | None,
) -> dict[str, Any]:
    query = select(Task).where(Task.status.in_(["completed", "failed"]))
    if start_dt:
        query = query.where(Task.completed_at >= start_dt)
    if end_dt:
        query = query.where(Task.completed_at <= end_dt)
    if employee_id:
        query = query.where(Task.assigned_to == employee_id)
    limit = int(company.setting("reports_limit", 200))
    rows = db.scalars(query.order_by(Task.completed_at.desc()).limit(limit)).all()
    employees = db.scalars(select(Employee)).all()
    by_agent: list[dict[str, Any]] = []
    for employee in employees:
        completed = [t for t in rows if t.assigned_to == employee.id and t.status == "completed"]
        failed = [t for t in rows if t.assigned_to == employee.id and t.status == "failed"]
        by_agent.append(
            {
                "employee_id": employee.id,
                "name": employee.name,
                "completed": len(completed),
                "failed": len(failed),
                "latest": company.task_dto(completed[0]) if completed else None,
            }
        )
    recent = [company.task_dto(t) for t in rows][:40]
    artifacts = _artifacts_for([t for t in rows if t.status == "completed"])
    return {
        "generated_at": utcnow().isoformat(),
        "by_agent": by_agent,
        "recent": recent,
        "artifacts": artifacts,
        "totals": {
            "completed": sum(1 for t in rows if t.status == "completed"),
            "failed": sum(1 for t in rows if t.status == "failed"),
        },
        "filters": {
            "start": start_dt.isoformat() if start_dt else None,
            "end": end_dt.isoformat() if end_dt else None,
            "employee_id": employee_id,
        },
    }


@router.get("/reports")
async def reports(
    start: str | None = None,
    end: str | None = None,
    employee_id: str | None = None,
) -> dict[str, Any]:
    start_dt = _parse_date(start)
    end_dt = _parse_date(end, end=True)
    with SessionLocal() as db:
        return _report_data(db, start_dt=start_dt, end_dt=end_dt, employee_id=employee_id)


@router.get("/reports.csv")
async def reports_csv(
    start: str | None = None,
    end: str | None = None,
    employee_id: str | None = None,
) -> StreamingResponse:
    data = await reports(start=start, end=end, employee_id=employee_id)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["task_id", "title", "assignee", "status", "completed_at", "summary"])
    for task in data["recent"]:
        summary = _result_payload_for_dto(task).get("summary", "")
        writer.writerow(
            [
                task["id"],
                task["title"],
                task["assigned_to"] or "",
                task["status"],
                task["completed_at"] or "",
                summary,
            ]
        )
    content = "\ufeff" + buffer.getvalue()
    return StreamingResponse(
        io.BytesIO(content.encode("utf-8")),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=reports.csv"},
    )


def _result_payload_for_dto(task: dict[str, Any]) -> dict[str, Any]:
    try:
        parsed = json.loads(task.get("result") or "{}")
    except (json.JSONDecodeError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


# ------------------------------------------------------------------------- websocket
@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    if auth_enabled():
        candidate = (
            websocket.headers.get("x-api-key")
            or websocket.query_params.get("api_key")
        )
        if role_for_key(candidate) is None:
            await websocket.close(code=4401)
            return
    await hub.connect(websocket)
    try:
        await websocket.send_json({"type": "snapshot", "data": await company.snapshot()})
        while True:
            message = await websocket.receive_text()
            if message == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        hub.disconnect(websocket)
    except Exception:  # pragma: no cover
        hub.disconnect(websocket)
