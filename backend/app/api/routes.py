from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.config import AGENT_MAX_CONCURRENCY
from app.config import WORKSPACE_DIR
from app.database.db import SessionLocal
from app.database.models import Activity, Employee, EmployeePermission, EmployeeSkill, Message, ProvisioningLog, Skill, Task, ToolExecution, Workstation, utcnow
from app.events.bus import bus, event
from app.models.schemas import BreakUpdate, HireEmployeeRequest, MeetingCreate, MessageCreate, MissionCreate, ModelUpdate, TaskDecision
from app.services.company import company
from app.services.employee_factory import EmployeeFactory, ProvisioningError
from app.services.office_manager import OfficeCapacityError
from app.services.ollama import OllamaError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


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
        "max_concurrency": AGENT_MAX_CONCURRENCY,
    }


@router.get("/models")
async def models() -> dict[str, Any]:
    info = await company.refresh_ollama()
    return info


@router.get("/state")
async def state() -> dict[str, Any]:
    return await company.snapshot()


# ------------------------------------------------------------------------- employees
@router.get("/employees")
async def employees() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.scalars(select(Employee).order_by(Employee.created_at)).all()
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
        return [{"id": s.id, "name": s.name, "description": s.description, "version": s.version, "category": s.category} for s in db.query(Skill).order_by(Skill.name).all()]


@router.get("/office/workstations")
async def workstations() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        return [{"id": w.id, "zone_id": w.zone_id, "x": w.position_x, "y": w.position_y, "z": w.position_z, "rotation": w.rotation, "status": w.status, "employee_id": w.employee_id} for w in db.query(Workstation).order_by(Workstation.id).all()]


@router.get("/employees/{employee_id}/provisioning-status")
async def provisioning_status(employee_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee:
            raise HTTPException(404, "الموظف غير موجود")
        logs = db.query(ProvisioningLog).filter(ProvisioningLog.employee_id == employee_id).order_by(ProvisioningLog.created_at).all()
        return {"employee_id": employee_id, "status": employee.provisioning_status, "logs": [{"operation": l.operation, "status": l.status, "details": l.details, "created_at": company._iso(l.created_at)} for l in logs]}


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
        tools = db.scalars(
            select(ToolExecution)
            .where(ToolExecution.agent_id == employee_id)
            .order_by(ToolExecution.created_at.desc())
            .limit(30)
        ).all()
        skill_rows = db.scalars(select(Skill).join(EmployeeSkill, EmployeeSkill.skill_id == Skill.id).where(EmployeeSkill.employee_id == employee_id)).all()
        permission_rows = db.scalars(select(EmployeePermission).where(EmployeePermission.employee_id == employee_id)).all()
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
                    "content": m.content,
                    "created_at": company._iso(m.created_at),
                }
                for m in messages
            ],
            "tool_executions": [
                {
                    "id": t.id,
                    "tool": t.tool,
                    "status": t.status,
                    "result": t.result[:1200],
                    "created_at": company._iso(t.created_at),
                }
                for t in tools
            ],
            "skills": [{"id": s.id, "name": s.name, "description": s.description, "version": s.version, "category": s.category} for s in skill_rows],
            "permissions": [{"tool_name": p.tool_name, "permission_level": p.permission_level} for p in permission_rows],
        }


@router.post("/employees/{employee_id}/archive")
async def archive_employee(employee_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if not employee:
            raise HTTPException(404, "الموظف غير موجود")
        employee.archived = True
        employee.online = False
        employee.status = "offline"
        employee.provisioning_status = "archived"
        workstation = db.query(Workstation).filter(Workstation.employee_id == employee_id).one_or_none()
        if workstation:
            workstation.employee_id = None
            workstation.status = "available"
        db.commit()
    await company.publish(event("employee.archived", employee_id=employee_id, message="تمت أرشفة الموظف وتحرير المكتب"))
    return {"ok": True, "employee_id": employee_id, "archived": True}


@router.get("/employees/{employee_id}/permissions")
async def employee_permissions(employee_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        if not db.get(Employee, employee_id):
            raise HTTPException(404, "الموظف غير موجود")
        return [{"tool_name": p.tool_name, "permission_level": p.permission_level} for p in db.query(EmployeePermission).filter(EmployeePermission.employee_id == employee_id).all()]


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
async def tasks(status_filter: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        query = select(Task).order_by(Task.created_at.desc()).limit(min(limit, 300))
        if status_filter:
            query = query.where(Task.status == status_filter)
        rows = db.scalars(query).all()
        return [company.task_dto(t) for t in rows]


@router.post("/tasks")
async def create_mission(body: MissionCreate) -> dict[str, Any]:
    if company.stopped:
        raise HTTPException(409, "الوكلاء متوقفون. اضغط استئناف أولاً.")
    task = await company.create_mission(body.title, body.description, body.acceptance)
    return company.task_dto(task)


@router.get("/tasks/{task_id}")
async def task_detail(task_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        task = db.get(Task, task_id)
        if not task:
            raise HTTPException(404, "المهمة غير موجودة")
        children = db.scalars(select(Task).where(Task.parent_task_id == task_id)).all()
        tools = db.scalars(
            select(ToolExecution).where(ToolExecution.task_id == task_id).order_by(ToolExecution.created_at)
        ).all()
        result_payload: dict[str, Any] = {}
        try:
            parsed = json.loads(task.result or "{}")
            if isinstance(parsed, dict):
                result_payload = parsed
        except json.JSONDecodeError:
            pass
        artifacts = []
        for item in result_payload.get("deliverables", []):
            relative = str(item).replace("\\", "/").lstrip("/")
            candidate = (WORKSPACE_DIR / relative).resolve()
            if candidate.is_file() and WORKSPACE_DIR.resolve() in candidate.parents:
                artifacts.append({"name": candidate.name, "path": relative, "url": f"/api/tasks/{task_id}/artifacts/{relative}"})
        return {
            **company.task_dto(task),
            "artifacts": artifacts,
            "children": [company.task_dto(c) for c in children],
            "tool_executions": [
                {"id": t.id, "tool": t.tool, "status": t.status, "result": t.result[:1200]} for t in tools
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
    with SessionLocal() as db:
        task = db.get(Task, task_id)
        if not task:
            raise HTTPException(404, "المهمة غير موجودة")
        if task.status != "awaiting_approval":
            raise HTTPException(409, "المهمة ليست بانتظار الموافقة")
        task.status = "completed"
        task.result = json.dumps(
            {"summary": "وافق المدير التنفيذي على العملية", "verification": body.note}, ensure_ascii=False
        )
        task.completed_at = utcnow()
        db.commit()
        dto = company.task_dto(task)
    await company.publish(
        event("agent.approval_granted", task_id=task_id, message="وافق المدير التنفيذي على العملية المطلوبة")
    )
    return dto


@router.post("/tasks/{task_id}/reject")
async def reject_task(task_id: str, body: TaskDecision) -> dict[str, Any]:
    with SessionLocal() as db:
        task = db.get(Task, task_id)
        if not task:
            raise HTTPException(404, "المهمة غير موجودة")
        task.status = "failed"
        task.error = "رفض المدير التنفيذي: " + (body.note or "بدون ملاحظات")
        task.completed_at = utcnow()
        db.commit()
        dto = company.task_dto(task)
    await company.publish(event("agent.approval_rejected", task_id=task_id, message="رفض المدير التنفيذي العملية"))
    return dto


# ------------------------------------------------------------------------- activity
@router.get("/activity")
async def activity(limit: int = 50) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.scalars(select(Activity).order_by(Activity.created_at.desc()).limit(min(limit, 200))).all()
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
async def messages(limit: int = 50) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.scalars(select(Message).order_by(Message.created_at.desc()).limit(min(limit, 200))).all()
        return [
            {
                "id": m.id,
                "sender_id": m.sender_id,
                "recipient_id": m.recipient_id,
                "task_id": m.task_id,
                "content": m.content,
                "created_at": company._iso(m.created_at),
            }
            for m in rows
        ]


@router.post("/messages", status_code=201)
async def send_message(body: MessageCreate) -> dict[str, Any]:
    with SessionLocal() as db:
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
        message = Message(sender_id=body.sender_id, recipient_id=body.recipient_id, task_id=task.id, content=body.content)
        db.add(message)
        db.commit()
        db.refresh(message)
    await company.assign_task(task, message=f"رسالة جديدة من {body.sender_id}")
    return {"id": message.id, "task_id": task.id, "recipient_id": body.recipient_id, "content": body.content}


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
@router.post("/meetings")
async def start_meeting(body: MeetingCreate) -> dict[str, Any]:
    participants = [p for p in body.participants if p in {"ceo-assistant", "cto", "developer", "qa-engineer"}]
    if not participants:
        participants = ["ceo-assistant", "cto"]
    meeting = await company.start_meeting(body.title, participants)
    return {"id": meeting.id, "title": meeting.title, "participants": participants}


@router.post("/meetings/{meeting_id}/end")
async def end_meeting(meeting_id: str) -> dict[str, Any]:
    await company.end_meeting(meeting_id)
    return {"ok": True}


# -------------------------------------------------------------------------- reports
@router.get("/reports")
async def reports() -> dict[str, Any]:
    with SessionLocal() as db:
        employees = db.scalars(select(Employee)).all()
        tasks = db.scalars(select(Task).order_by(Task.completed_at.desc()).limit(200)).all()
        by_agent: list[dict[str, Any]] = []
        for employee in employees:
            completed = [t for t in tasks if t.assigned_to == employee.id and t.status == "completed"]
            failed = [t for t in tasks if t.assigned_to == employee.id and t.status == "failed"]
            by_agent.append(
                {
                    "employee_id": employee.id,
                    "name": employee.name,
                    "completed": len(completed),
                    "failed": len(failed),
                    "latest": company.task_dto(completed[0]) if completed else None,
                }
            )
        recent = [
            company.task_dto(t)
            for t in tasks
            if t.status in {"completed", "failed"} and t.assigned_to is not None
        ][:30]
        return {
            "generated_at": utcnow().isoformat(),
            "by_agent": by_agent,
            "recent": recent,
            "totals": {
                "completed": sum(1 for t in tasks if t.status == "completed"),
                "failed": sum(1 for t in tasks if t.status == "failed"),
            },
        }


# ------------------------------------------------------------------------- websocket
@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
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
