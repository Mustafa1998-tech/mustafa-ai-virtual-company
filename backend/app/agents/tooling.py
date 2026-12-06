"""Dynamic capability resolution for AI employees.

The four seeded roles keep their curated tool presets. Every employee hired
through the UI gets an allowlist derived from their stored permissions, and
falls back to a capability profile inferred from their title and department.
Nothing here trusts free text coming from the model.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.agents.prompts import ALLOWED_TOOLS
from app.database.models import Employee, EmployeePermission, EmployeeSkill, Skill

TOOL_CATALOG: dict[str, str] = {
    "delegate_task": "إنشاء مهمة حقيقية لزميل مختص",
    "send_message": "إرسال رسالة عمل مسجلة لزميل",
    "write_file": "كتابة ملف داخل مساحة العمل المعزولة",
    "read_file": "قراءة ملف من مساحة العمل",
    "list_files": "عرض محتويات مساحة العمل",
    "run_tests": "تشغيل pytest داخل مساحة العمل",
    "http_check": "فحص نقطة نهاية محلية (localhost)",
    "request_approval": "طلب موافقة قبل عملية حساسة",
    "finish_task": "إغلاق المهمة بتقرير نهائي",
}

# Legacy names that older UI builds or skills used to emit.
LEGACY_ALIASES = {
    "read_workspace_file": "read_file",
    "write_workspace_file": "write_file",
    "list_workspace_files": "list_files",
    "list_workspace": "list_files",
    "run_pytest": "run_tests",
    "run_tests_workspace": "run_tests",
    "http_probe": "http_check",
    "delegate": "delegate_task",
    "assign_task": "delegate_task",
    "message": "send_message",
    "approval": "request_approval",
    "finish": "finish_task",
}

DEFAULT_TOOLSET = {"read_file", "list_files", "send_message"}

# Tools that must never be granted through a permission row by accident.
PROTECTED_TOOLS = {"request_approval", "finish_task"}


def normalize_tool_name(raw: str | None) -> str:
    name = (raw or "").strip().lower()
    if not name:
        return ""
    return LEGACY_ALIASES.get(name, name)


def normalize_permissions(names: list[str] | set[str] | None) -> list[str]:
    seen: list[str] = []
    for raw in names or []:
        tool = normalize_tool_name(raw)
        # Protected tools are derived from role policy, never granted by a row.
        if tool in TOOL_CATALOG and tool not in PROTECTED_TOOLS and tool not in seen:
            seen.append(tool)
    return seen


def _role_text(employee: Employee) -> str:
    return " ".join(
        [
            employee.title or "",
            employee.title_en or "",
            employee.department or "",
            employee.description or "",
            employee.system_prompt or "",
        ]
    ).lower()


def derive_capabilities(employee: Employee) -> set[str]:
    """Infer a safe, least-privilege toolset from the employee's role text."""
    caps = set(DEFAULT_TOOLSET)
    role = _role_text(employee)
    lowered = role.lower()

    is_manager = bool(employee.is_manager) or any(
        key in lowered
        for key in ("manager", "lead", "head", "director", "chief", "مدير", "قائد", "رئيس")
    )
    if is_manager:
        caps |= {"delegate_task", "request_approval"}

    if any(
        key in lowered
        for key in (
            "develop",
            "engineer",
            "software",
            "backend",
            "frontend",
            "programmer",
            "مطور",
            "برمج",
            "هندس",
        )
    ):
        caps |= {"write_file", "run_tests", "request_approval"}

    if any(key in lowered for key in ("qa", "quality", "test", "جودة", "اختبار", "فحص")):
        caps |= {"run_tests", "http_check", "delegate_task", "request_approval"}

    if any(key in lowered for key in ("data", "analyst", "analytics", "بيانات", "تحليل")):
        caps |= {"write_file", "request_approval"}

    if any(
        key in lowered
        for key in ("design", "content", "writer", "marketing", "research", "تصميم", "محتوى", "تسويق", "بحث")
    ):
        caps |= {"write_file"}

    if any(key in lowered for key in ("ops", "operations", "support", "عمليات", "دعم")):
        caps |= {"read_file", "list_files", "write_file", "send_message"}

    return caps


def tools_for_employee(db: Session, employee: Employee) -> set[str]:
    """Resolve the exact set of executable tools for this employee right now."""
    allowed: set[str] = set(ALLOWED_TOOLS.get(employee.id, set()))
    denied: set[str] = set()
    explicit_rows = (
        db.query(EmployeePermission).filter(EmployeePermission.employee_id == employee.id).all()
    )
    explicit = False
    for row in explicit_rows:
        tool = normalize_tool_name(row.tool_name)
        if not tool or tool not in TOOL_CATALOG:
            continue
        # A stored row must never grant or deny a protected tool: approval and
        # task closure follow the execution flow, not the permission table.
        if tool in PROTECTED_TOOLS:
            continue
        explicit = True
        if (row.permission_level or "allow").lower() == "deny":
            denied.add(tool)
        else:
            allowed.add(tool)

    if not allowed and not explicit:
        allowed = derive_capabilities(employee)
    if not allowed and not explicit:
        allowed = set(DEFAULT_TOOLSET)

    # Coordination is inherent to the manager role: a manager who cannot
    # delegate or message is not a manager.
    if employee.is_manager:
        allowed |= {"delegate_task", "send_message"}
    allowed.add("finish_task")
    allowed -= denied
    # Never let a stored row grant approval bypass: approval still goes through
    # the explicit request/decision flow.
    return {tool for tool in allowed if tool in TOOL_CATALOG}


def active_assignees(db: Session) -> list[Employee]:
    return (
        db.query(Employee)
        .filter(Employee.archived.is_(False))
        .order_by(Employee.created_at)
        .all()
    )


def resolve_assignee(db: Session, raw: str) -> Employee | None:
    """Resolve an assignee by id, exact name, English name, or unique prefix."""
    value = (raw or "").strip()
    if not value:
        return None
    candidates = active_assignees(db)
    by_id = {employee.id: employee for employee in candidates}
    if value in by_id:
        return by_id[value]
    lowered = value.lower()
    for employee in candidates:
        if employee.name.strip().lower() == lowered:
            return employee
        if (employee.name_en or "").strip().lower() == lowered:
            return employee
    prefix_matches = [employee for employee in candidates if employee.id.lower().startswith(lowered)]
    if len(prefix_matches) == 1:
        return prefix_matches[0]
    return None


def assignee_directory(db: Session, limit: int = 24) -> str:
    rows = active_assignees(db)[:limit]
    if not rows:
        return "لا يوجد زملاء متاحون حالياً."
    return "\n".join(
        f"- {employee.id} — {employee.name} ({employee.title})"
        for employee in rows
    )


def skills_for_employee(db: Session, employee_id: str, per_skill: int = 1200, total: int = 6000) -> list[str]:
    rows = (
        db.query(Skill)
        .join(EmployeeSkill, EmployeeSkill.skill_id == Skill.id)
        .filter(EmployeeSkill.employee_id == employee_id)
        .all()
    )
    chunks: list[str] = []
    used = 0
    for skill in rows:
        content = (skill.content or "").strip()
        if not content:
            continue
        chunk = f"### {skill.name} (v{skill.version})\n{content[:per_skill]}"
        if used + len(chunk) > total:
            break
        chunks.append(chunk)
        used += len(chunk)
    return chunks


def parse_pending_action(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def dump_pending_action(tool: str, args: dict) -> str:
    return json.dumps({"tool": tool, "args": args}, ensure_ascii=False, default=str)


@dataclass(frozen=True)
class ToolProfile:
    allowed: set[str]
    directory: str
    skills: list[str]
    assignees: list[Employee]

    @property
    def can_delegate(self) -> bool:
        return "delegate_task" in self.allowed

    @property
    def is_coordinator(self) -> bool:
        return self.can_delegate and not ({"write_file", "run_tests"} & self.allowed)


def build_profile(db: Session, employee: Employee) -> ToolProfile:
    return ToolProfile(
        allowed=tools_for_employee(db, employee),
        directory=assignee_directory(db),
        skills=skills_for_employee(db, employee.id),
        assignees=active_assignees(db),
    )


def slugify_skill_name(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return slug or "skill"
