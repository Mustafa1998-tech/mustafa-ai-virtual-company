"""Temporary agent pods: a visible desk for every dynamic agent.

A generated agent is allocated the first free pod (glass cubicle in the front
Agent Pods zone) the moment its goal is created, keeps it while any of its
tasks are active (including waiting for human approval), and releases it when
the work ends or the agent is archived.  When all pods are busy the agent
waits in a visible queue row and is promoted automatically on release.
Markdown memory is independent of the pod and is never deleted here.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass

from sqlalchemy import select

from app.database.models import Employee, Task, Workstation

POD_COLORS = [
    "#2fbf71", "#4aa8ff", "#ffb84d", "#ff8a5c",
    "#7c5cff", "#38c6c6", "#e85d8a", "#9be15d",
]
ACTIVE_TASK_STATUSES = {"queued", "running", "awaiting_approval", "blocked", "scheduled"}


@dataclass(frozen=True)
class PodSpec:
    id: str
    label: str
    color: str
    x: float
    z: float
    facing: float = math.pi


def pod_specs() -> list[PodSpec]:
    try:
        count = int(os.getenv("AGENT_POD_COUNT", "8"))
    except ValueError:
        count = 8
    count = max(1, min(8, count))
    return [
        PodSpec(
            id=f"pod_{i + 1:02d}",
            label=f"POD-{i + 1:02d}",
            color=POD_COLORS[i],
            x=-10.5 + i * 3.0,
            z=6.35,
        )
        for i in range(count)
    ]


def ensure_pods(db) -> list[Workstation]:
    rows = []
    for spec in pod_specs():
        row = db.get(Workstation, spec.id)
        if row is None:
            row = Workstation(
                id=spec.id, zone_id="agent-pods", kind="pod", label=spec.label,
                color=spec.color, position_x=spec.x, position_y=0.0,
                position_z=spec.z, rotation=spec.facing, status="available",
            )
            db.add(row)
            db.flush()
        else:
            row.kind, row.label, row.color = "pod", spec.label, spec.color
            row.position_x, row.position_z, row.rotation = spec.x, spec.z, spec.facing
        rows.append(row)
    return rows


def pod_for_employee(db, employee_id: str) -> Workstation | None:
    return db.scalars(
        select(Workstation).where(
            Workstation.employee_id == employee_id, Workstation.kind == "pod"
        )
    ).first()


def pod_payload(db, employee: Employee) -> dict:
    pod = pod_for_employee(db, employee.id)
    if pod is not None:
        return {
            "pod_id": pod.id, "pod_label": pod.label, "pod_color": pod.color,
            "pod_status": "assigned",
        }
    if employee.origin == "dynamic" and not employee.archived \
            and employee.lifecycle_status == "waiting_pod":
        return {"pod_id": None, "pod_label": None, "pod_color": None,
                "pod_status": "queued"}
    return {"pod_id": None, "pod_label": None, "pod_color": None,
            "pod_status": "none"}


def allocate_pod(db, employee: Employee, goal_id: str | None = None) -> dict:
    """Assign the first free pod, or place the agent in the visible queue."""
    existing = pod_for_employee(db, employee.id)
    if existing is not None:
        if goal_id:
            existing.goal_id = goal_id
        return pod_payload(db, employee)
    for pod in ensure_pods(db):
        if pod.employee_id is None:
            pod.employee_id = employee.id
            pod.status = "occupied"
            pod.goal_id = goal_id
            employee.desk_x, employee.desk_y, employee.desk_z = (
                pod.position_x, 0.0, pod.position_z)
            employee.facing = pod.rotation
            employee.location = "pod"
            if employee.lifecycle_status == "waiting_pod":
                employee.lifecycle_status = "assigned"
            db.flush()
            return pod_payload(db, employee)
    # All pods busy: visible queue row in front of the pods zone.
    queued = db.scalars(
        select(Employee).where(
            Employee.lifecycle_status == "waiting_pod",
            Employee.archived.is_(False), Employee.id != employee.id,
        )
    ).all()
    slot = len(queued)
    employee.desk_x = -10.5 + (slot % 8) * 3.0
    employee.desk_y = 0.0
    employee.desk_z = 8.15
    employee.facing = math.pi
    employee.location = "pod-queue"
    employee.lifecycle_status = "waiting_pod"
    employee.status = "waiting"
    employee.animation_state = "waiting"
    db.flush()
    return pod_payload(db, employee)


def _promote_queue(db) -> Employee | None:
    waiting = db.scalars(
        select(Employee)
        .where(Employee.lifecycle_status == "waiting_pod",
               Employee.archived.is_(False))
        .order_by(Employee.created_at)
    ).first()
    if waiting is None:
        return None
    payload = allocate_pod(db, waiting, waiting.goal_id)
    if payload["pod_status"] != "assigned":
        return None
    waiting.status = "waiting" if waiting.status == "waiting" else waiting.status
    waiting.animation_state = "idle"
    return waiting


def release_pod(db, employee: Employee, *, archive: bool = False) -> dict:
    """Free the agent's pod and promote the queue head. Memory is untouched."""
    pod = pod_for_employee(db, employee.id)
    released = None
    if pod is not None:
        released = pod.label
        pod.employee_id = None
        pod.status = "available"
        pod.goal_id = None
    employee.current_task_id = None
    employee.location = "archive"
    employee.lifecycle_status = "archived" if archive else "idle"
    employee.status = "offline" if archive else "idle"
    employee.animation_state = "idle"
    db.flush()
    promoted = _promote_queue(db) if released else None
    return {
        "released_pod": released,
        "promoted_employee_id": promoted.id if promoted else None,
    }


def maybe_release_after_task(db, task: Task) -> dict | None:
    """Goal/root completion + pod release once an agent has no active work."""
    # Complete the goal root when every delegated subtask is terminal.
    goal_id = task.goal_id
    if goal_id:
        goal_tasks = db.scalars(select(Task).where(Task.goal_id == goal_id)).all()
        subtasks = [t for t in goal_tasks if t.parent_task_id]
        roots = [t for t in goal_tasks if not t.parent_task_id]
        if subtasks and all(t.status not in ACTIVE_TASK_STATUSES for t in subtasks):
            from app.database.models import Goal, utcnow
            for root in roots:
                if root.status in ACTIVE_TASK_STATUSES:
                    root.status = "completed"
                    root.completed_at = utcnow()
                    root.result = root.result or "اكتملت جميع المهام الفرعية للهدف."
            goal = db.get(Goal, goal_id)
            if goal is not None and goal.status in {"active", "awaiting_approval"}:
                failed = any(t.status in {"failed", "dependency_failed"} for t in subtasks)
                goal.status = "failed" if failed else "completed"
    if not task.assigned_to:
        return None
    employee = db.get(Employee, task.assigned_to)
    if employee is None or employee.origin != "dynamic" or employee.archived:
        return None
    active = db.scalars(
        select(Task).where(
            Task.assigned_to == employee.id,
            Task.status.in_(ACTIVE_TASK_STATUSES),
        )
    ).first()
    if active is not None:
        return None
    return release_pod(db, employee)


def list_pods(db) -> list[dict]:
    ensure_pods(db)
    pods = db.scalars(
        select(Workstation).where(Workstation.kind == "pod").order_by(Workstation.id)
    ).all()
    payload = []
    for pod in pods:
        employee = db.get(Employee, pod.employee_id) if pod.employee_id else None
        payload.append({
            "id": pod.id, "label": pod.label, "color": pod.color,
            "x": pod.position_x, "y": pod.position_y, "z": pod.position_z,
            "facing": pod.rotation,
            "status": "occupied" if employee else "available",
            "employee_id": employee.id if employee else None,
            "employee_name": employee.name if employee else None,
            "title": employee.title if employee else None,
            "role_key": employee.role_key if employee else None,
            "lifecycle_status": employee.lifecycle_status if employee else None,
            "goal_id": pod.goal_id,
        })
    queue = db.scalars(
        select(Employee).where(
            Employee.lifecycle_status == "waiting_pod",
            Employee.archived.is_(False),
        ).order_by(Employee.created_at)
    ).all()
    return payload + [{
        "id": None, "label": "قائمة انتظار المكاتب", "color": "#f5a623",
        "x": e.desk_x, "y": 0.0, "z": e.desk_z, "facing": e.facing,
        "status": "queued", "employee_id": e.id, "employee_name": e.name,
        "title": e.title, "role_key": e.role_key,
        "lifecycle_status": e.lifecycle_status, "goal_id": e.goal_id,
    } for e in queue]
