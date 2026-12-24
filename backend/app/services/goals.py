"""Dynamic Agent Factory + Goal execution.

A natural-language goal is planned into agents and tasks. Existing suitable
agents are reused (least loaded first); missing professions are generated as
real employees with skills, tool permissions, workspace, desk and 3D avatar.
Guardrails: per-goal agent/task caps, a global dynamic-agent cap, restricted
tools + human approval gate for regulated professions, and full parent/child
task + dependency tracking for automatic delegation.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Awaitable, Callable

from sqlalchemy import func, select

from app.config import PREFERRED_MODELS, WORKSPACE_DIR
from app.database.db import SessionLocal
from app.database.models import (
    Employee,
    EmployeePermission,
    EmployeeSkill,
    Goal,
    ProvisioningLog,
    Skill,
    Task,
    Workstation,
    new_id,
)
from app.events.bus import event
from app.services.goal_planner import AgentSpec, GoalPlan, plan_goal
from app.services.markdown_memory import markdown_memory
from app.services.pods import allocate_pod, pod_payload
from app.services.workspaces import WorkspaceManager

logger = logging.getLogger(__name__)


class GoalError(ValueError):
    """Raised when a goal exceeds guardrails and needs human approval."""

    def __init__(self, message: str, *, needs_approval: bool = False):
        super().__init__(message)
        self.needs_approval = needs_approval


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


class GoalService:
    def __init__(self, company: Any):
        self.company = company

    # ------------------------------------------------------------ agent factory
    def _find_reusable(self, db, spec: AgentSpec) -> Employee | None:
        candidates = db.scalars(
            select(Employee).where(
                Employee.archived.is_(False),
                (Employee.role_key == spec.role_key)
                | (Employee.title_en.ilike(spec.title_en)),
            )
        ).all()
        if not candidates:
            return None
        # Least loaded first: idle agents before busy ones.
        return sorted(candidates, key=lambda e: (e.current_task_id is not None, e.created_at))[0]

    def _create_agent(self, db, spec: AgentSpec, goal_id: str, model: str) -> Employee:
        dynamic_count = db.scalar(
            select(func.count(Employee.id)).where(
                Employee.origin == "dynamic", Employee.archived.is_(False)
            )
        ) or 0
        cap = _env_int("DYNAMIC_AGENT_LIMIT", 20)
        if dynamic_count >= cap:
            raise GoalError(
                f"تم بلوغ حد الوكلاء المولّدين ({cap}). أرشف وكلاء غير مستخدمين أو ارفع DYNAMIC_AGENT_LIMIT.",
                needs_approval=True,
            )
        employee_id = f"agent_{spec.role_key}_{new_id('x').split('_', 1)[1]}"[:40]
        same_name = db.scalar(
            select(func.count(Employee.id)).where(Employee.name == spec.name)
        ) or 0
        name = spec.name if same_name == 0 else f"{spec.name} {same_name + 1}"

        employee = Employee(
            id=employee_id,
            name=name,
            name_en=spec.name_en,
            title=spec.title,
            title_en=spec.title_en,
            model=model,
            department=spec.department,
            description=spec.description,
            responsibilities=json.dumps(spec.skills, ensure_ascii=False),
            status="idle",
            animation_state="idle",
            online=True,
            location="desk",
            avatar_key=spec.avatar_key,
            desk_x=0.0,
            desk_y=0.0,
            desk_z=8.15,
            facing=3.141592653589793,
            provisioning_status="ready",
            origin="dynamic",
            role_key=spec.role_key,
            lifecycle_status="created",
            goal_id=goal_id,
            system_prompt=(
                f"أنت {name}، {spec.title} ({spec.title_en}) في قسم {spec.department}. "
                f"{spec.description} مهاراتك: {', '.join(spec.skills)}. "
                f"سبب إنشائك: {spec.reason} مؤشرات نجاحك: {', '.join(spec.success_metrics)}. "
                "اعمل ضمن أدواتك المسموحة فقط، واطلب موافقة بشرية قبل أي إجراء حساس."
            ),
        )
        db.add(employee)
        db.flush()
        workspace = WorkspaceManager(WORKSPACE_DIR).create_employee_workspace(employee_id)
        employee.workspace_path = str(workspace)
        for skill_name in spec.skills:
            skill = db.query(Skill).filter(Skill.name == skill_name).one_or_none()
            if skill is None:
                skill = Skill(
                    name=skill_name,
                    description=f"مهارة {spec.title}",
                    category=spec.department,
                    content=f"# {skill_name}\n\nمهارة مهنية لدور {spec.title} ضمن الهدف الحالي.",
                )
                db.add(skill)
                db.flush()
            db.add(EmployeeSkill(employee_id=employee_id, skill_id=skill.id))
        for tool in sorted(set(spec.tools)):
            db.add(EmployeePermission(employee_id=employee_id, tool_name=tool, permission_level="allow"))
        pod = allocate_pod(db, employee, goal_id)
        db.add(ProvisioningLog(
            employee_id=employee_id, operation="dynamic_agent_created", status="ok",
            details=f"role={spec.role_key} goal={goal_id} reason={spec.reason}",
        ))
        memory_path = markdown_memory.append_agent(
            employee_id, "إنشاء الوكيل والمكتب المؤقت",
            f"- الهدف: `{goal_id}`\n- سبب الإنشاء: {spec.reason}\n"
            f"- المهارات: {', '.join(spec.skills)}\n"
            f"- مؤشرات النجاح: {', '.join(spec.success_metrics)}\n"
            f"- المكتب المؤقت: {pod.get('pod_label') or 'قائمة انتظار المكاتب'} "
            f"({pod.get('pod_status')})",
            name=name, title=spec.title, role_key=spec.role_key,
            department=spec.department,
        )
        employee._memory_path = markdown_memory.relative(memory_path)  # type: ignore[attr-defined]
        employee._pod = pod  # type: ignore[attr-defined]
        return employee

    # ------------------------------------------------------------------- goals
    async def create_goal(
        self,
        prompt: str,
        *,
        created_by: str = "ceo",
        approve_over_limit: bool = False,
        auto_execute: bool = True,
        planner: Callable[[str], Awaitable[GoalPlan]] | None = None,
    ) -> dict[str, Any]:
        prompt = prompt.strip()
        if len(prompt) < 3:
            raise GoalError("اكتب هدفاً واضحاً أولاً")

        if planner is not None:
            plan = await planner(prompt)
        else:
            async def _llm_chat(text: str) -> str:
                from app.services.ollama import ollama

                info = await self.company.refresh_ollama()
                models = [m["name"] for m in info.get("models", [])]
                if not models:
                    raise RuntimeError("no local model")
                model = next((m for m in PREFERRED_MODELS if m in models), models[0])
                return await ollama.chat(
                    model=model,
                    messages=[{"role": "user", "content": text}],
                    json_mode=True,
                )

            plan = await plan_goal(prompt, llm_chat=_llm_chat)

        max_agents = _env_int("GOAL_MAX_AGENTS", 5)
        max_tasks = _env_int("GOAL_MAX_TASKS", 12)
        if (len(plan.agents) > max_agents or len(plan.tasks) > max_tasks) and not approve_over_limit:
            raise GoalError(
                f"الخطة تحتاج {len(plan.agents)} وكلاء و{len(plan.tasks)} مهام، "
                f"والحد {max_agents} وكلاء/{max_tasks} مهام. أعد الإرسال مع approve_over_limit=true للموافقة.",
                needs_approval=True,
            )
        plan.agents = plan.agents[: max_agents if not approve_over_limit else len(plan.agents)]
        plan.tasks = plan.tasks[: max_tasks if not approve_over_limit else len(plan.tasks)]

        info = await self.company.refresh_ollama()
        available = [m["name"] for m in info.get("models", [])]
        model = next(
            (m for m in PREFERRED_MODELS if m in available),
            available[0] if available else os.getenv("DEFAULT_AGENT_MODEL", "qwen2.5:3b"),
        )

        goal = Goal(
            title=plan.title, prompt=prompt, summary=plan.summary,
            status="awaiting_approval" if plan.regulated else "active",
            regulated=plan.regulated, planner=plan.planner,
            plan=json.dumps(plan.to_dict(), ensure_ascii=False), created_by=created_by,
        )
        agents_payload: list[dict[str, Any]] = []
        role_to_employee: dict[str, Employee] = {}
        with SessionLocal() as db:
            db.add(goal)
            db.flush()
            for spec in plan.agents:
                existing = self._find_reusable(db, spec)
                if existing is not None:
                    employee, created = existing, False
                    pod = allocate_pod(db, employee, goal.id)
                    memory_path = markdown_memory.append_agent(
                        employee.id, "إعادة استخدام في هدف جديد",
                        f"- الهدف: `{goal.id}` — {plan.title}\n"
                        f"- طلب المستخدم: {prompt}\n"
                        f"- المكتب المؤقت: {pod.get('pod_label') or 'قائمة انتظار المكاتب'} "
                        f"({pod.get('pod_status')})\n"
                        "- قبل التنفيذ تُقرأ ذاكرة Markdown هذه وتُحقن ملخصاً في السياق.",
                        name=employee.name, title=employee.title,
                        role_key=employee.role_key, department=employee.department,
                    )
                    employee._memory_path = markdown_memory.relative(memory_path)  # type: ignore[attr-defined]
                    employee._pod = pod  # type: ignore[attr-defined]
                else:
                    employee, created = self._create_agent(db, spec, goal.id, model), True
                role_to_employee[spec.role_key] = employee
                agents_payload.append({
                    "employee_id": employee.id,
                    "name": employee.name,
                    "title": employee.title,
                    "title_en": employee.title_en,
                    "role_key": spec.role_key,
                    "created": created,
                    "reused": not created,
                    "regulated": spec.regulated,
                    "tools": spec.tools,
                    "skills": spec.skills,
                    "reason": spec.reason,
                    **getattr(employee, "_pod", {}),
                    "memory_path": getattr(employee, "_memory_path", ""),
                })
            db.commit()
            goal_id = goal.id

        # Tasks: root goal task for the lead agent, then delegated subtasks
        # with parent/child links and dependency edges (automatic delegation).
        lead = role_to_employee[plan.tasks[0].agent_role]
        root = self.company.create_task(
            title=f"هدف: {plan.title}",
            description=prompt,
            acceptance="اكتمال جميع المهام الفرعية ومراجعة النتائج",
            assigned_to=lead.id,
            created_by=created_by,
            priority=1,
            status="awaiting_approval" if plan.regulated else "queued",
            goal_id=goal_id,
        )
        task_ids: dict[str, str] = {}
        tasks_payload: list[dict[str, Any]] = []
        for spec in plan.tasks:
            assignee = role_to_employee[spec.agent_role]
            dependency_ids = [task_ids[d] for d in spec.depends_on if d in task_ids]
            status = "awaiting_approval" if plan.regulated else ("blocked" if dependency_ids else "queued")
            task = self.company.create_task(
                title=spec.title,
                description=spec.description,
                acceptance=spec.acceptance,
                assigned_to=assignee.id,
                created_by=lead.id if assignee.id != lead.id else created_by,
                parent_task_id=root.id,
                priority=2,
                status=status,
                dependency_ids=dependency_ids,
                goal_id=goal_id,
            )
            task_ids[spec.key] = task.id
            tasks_payload.append({
                "key": spec.key, "task_id": task.id, "title": spec.title,
                "assigned_to": assignee.id, "assigned_name": assignee.name,
                "status": task.status, "depends_on": list(spec.depends_on),
                "parent_task_id": root.id,
            })

        with SessionLocal() as db:
            for employee in role_to_employee.values():
                row = db.get(Employee, employee.id)
                if row is not None:
                    if row.lifecycle_status != "waiting_pod":
                        row.lifecycle_status = "waiting_approval" if plan.regulated else "assigned"
                    row.status = "waiting" if plan.regulated else row.status
                    if row.current_task_id is None:
                        first = next((t for t in tasks_payload if t["assigned_to"] == row.id), None)
                        if first:
                            row.current_task_id = first["task_id"]
            db.commit()

        for agent in agents_payload:
            own = [t for t in tasks_payload if t["assigned_to"] == agent["employee_id"]]
            markdown_memory.append_agent(
                agent["employee_id"], "تعيين مهام الهدف",
                f"- الهدف: {plan.title} (`{goal_id}`)\n"
                + "\n".join(f"- [{t['status']}] {t['title']} (`{t['task_id']}`)" for t in own)
                + ("\n- مهنة منظمة: لا تنفيذ قبل موافقة مختص مرخص." if plan.regulated else ""),
                name=agent["name"], title=agent["title"], role_key=agent["role_key"],
            )
        markdown_memory.append_company(
            f"هدف جديد — {plan.title}",
            f"- الطلب: {prompt}\n- الهدف: `{goal_id}` "
            f"({'بانتظار موافقة' if plan.regulated else 'نشط'})\n"
            + "\n".join(
                f"- {a['name']} ({a['title']}) — {a.get('pod_label') or 'قائمة انتظار'} — "
                f"ذاكرة: `employees/{a['employee_id']}/MEMORY.md`"
                for a in agents_payload)
            + "\n- المهام: " + "؛ ".join(t["title"] for t in tasks_payload),
        )
        for agent in agents_payload:
            if agent["created"]:
                await self.company.publish(event(
                    "employee.provisioning_completed",
                    employee_id=agent["employee_id"],
                    message=f"تم إنشاء وكيل جديد تلقائياً: {agent['name']} ({agent['title']})",
                    data={"goal_id": goal_id, "role_key": agent["role_key"]},
                ))
        await self.company.publish(event(
            "goal.created", employee_id=lead.id, task_id=root.id,
            message=f"هدف جديد: {plan.title} — {len(agents_payload)} وكلاء، {len(tasks_payload)} مهام",
            data={"goal_id": goal_id, "regulated": plan.regulated},
        ))

        if auto_execute and not plan.regulated:
            for task in tasks_payload:
                if task["status"] == "queued":
                    with SessionLocal() as db:
                        row = db.get(Task, task["task_id"])
                    if row is not None:
                        await self.company.assign_task(
                            row, message=f"تعيين تلقائي من الهدف: {task['title']}"
                        )

        return {
            "goal_id": goal_id,
            "title": plan.title,
            "summary": plan.summary,
            "status": "awaiting_approval" if plan.regulated else "active",
            "regulated": plan.regulated,
            "planner": plan.planner,
            "root_task_id": root.id,
            "agents": agents_payload,
            "tasks": tasks_payload,
        }

    def list_goals(self, limit: int = 30) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            goals = db.scalars(select(Goal).order_by(Goal.created_at.desc()).limit(limit)).all()
            payload = []
            for goal in goals:
                tasks = db.scalars(select(Task).where(Task.goal_id == goal.id)).all()
                payload.append({
                    "id": goal.id, "title": goal.title, "prompt": goal.prompt,
                    "summary": goal.summary, "status": goal.status,
                    "regulated": goal.regulated, "planner": goal.planner,
                    "created_at": goal.created_at.isoformat() if goal.created_at else None,
                    "tasks": [self.company.task_dto(t) for t in tasks],
                })
            return payload
