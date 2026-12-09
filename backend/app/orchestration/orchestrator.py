from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.database.db import SessionLocal
from app.database.models import Employee, Task


class OrchestrationError(ValueError):
    pass


@dataclass(frozen=True)
class PlanStep:
    key: str
    title: str
    role: str
    employee_id: str
    depends_on: tuple[str, ...] = ()


class Orchestrator:
    """Creates evidence-oriented plans using only real employees.

    Execution remains owned by AgentRunner; this class owns planning, role
    discovery, and task relationships so the two responsibilities stay apart.
    """

    REQUIRED_ROLES = ("project-manager", "cto", "developer", "qa-engineer")

    def _find_employee(self, db, role: str) -> Employee | None:
        employee = db.get(Employee, role)
        if employee and not employee.archived:
            return employee
        return db.query(Employee).filter(
            Employee.archived.is_(False),
            (Employee.id == role) | (Employee.title_en.ilike(f"%{role}%")),
        ).first()

    def build_plan(self, title: str, description: str, acceptance: str = "") -> list[PlanStep]:
        with SessionLocal() as db:
            found = {role: self._find_employee(db, role) for role in self.REQUIRED_ROLES}
        missing = [role for role, employee in found.items() if employee is None]
        if missing:
            raise OrchestrationError(
                "لا يمكن إنشاء الخطة؛ الموظفون الحقيقيون الناقصون: " + ", ".join(missing)
            )
        return [
            PlanStep("plan", f"إعداد خطة المشروع: {title}", "project-manager", found["project-manager"].id),
            PlanStep("architecture", "تحديد المعمارية والتصميم التقني", "cto", found["cto"].id, ("plan",)),
            PlanStep("implementation", "تنفيذ المهام التقنية المعتمدة", "developer", found["developer"].id, ("architecture",)),
            PlanStep("verification", "اختبار النتيجة وتوثيق الأدلة", "qa-engineer", found["qa-engineer"].id, ("implementation",)),
        ]

    def create_plan_tasks(self, company: Any, *, title: str, description: str, acceptance: str = "") -> dict[str, Any]:
        steps = self.build_plan(title, description, acceptance)
        root = company.create_task(
            title=title,
            description=description,
            acceptance=acceptance,
            assigned_to=steps[0].employee_id,
            created_by="ceo",
            priority=1,
        )
        task_ids: dict[str, str] = {"plan": root.id}
        payload_steps = [{"key": "plan", "task_id": root.id, "employee_id": steps[0].employee_id, "depends_on": []}]
        for step in steps[1:]:
            dependency_ids = [task_ids[key] for key in step.depends_on if key in task_ids]
            task = company.create_task(
                title=step.title,
                description=f"المشروع: {title}\n{description}",
                acceptance=acceptance,
                assigned_to=step.employee_id,
                created_by=steps[0].employee_id,
                parent_task_id=root.id,
                priority=2,
                dependency_ids=dependency_ids,
                status="blocked",
            )
            task_ids[step.key] = task.id
            payload_steps.append({"key": step.key, "task_id": task.id, "employee_id": step.employee_id, "depends_on": list(step.depends_on)})
        return {"root_task_id": root.id, "title": title, "steps": payload_steps}
