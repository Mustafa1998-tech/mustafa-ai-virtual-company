from __future__ import annotations

from sqlalchemy import select

from app.agents.prompts import ALLOWED_TOOLS
from app.database.db import SessionLocal
from app.database.models import Employee, EmployeePermission

VALID_TOOL_NAMES = {
    "delegate_task", "send_message", "write_file", "read_file", "list_files",
    "run_tests", "http_check", "request_approval", "finish_task",
}
TOOL_ALIASES = {"read_workspace_file": "read_file"}

def default_dynamic_permissions(*, job_title: str, is_manager: bool, requested: list[str]) -> set[str]:
    title = (job_title or "").lower()
    defaults = {"read_file", "list_files", "send_message", "finish_task"}
    if is_manager:
        defaults.add("delegate_task")
    if any(word in title for word in ("developer", "programmer", "مطور", "مبرمج", "مهندس برمجيات")):
        defaults.update({"write_file", "run_tests"})
    if any(word in title for word in ("qa", "quality", "اختبار", "جودة")):
        defaults.update({"run_tests", "http_check"})
    normalized = {TOOL_ALIASES.get(name, name) for name in requested}
    return defaults | (normalized & VALID_TOOL_NAMES)

def allowed_tools_for_employee(employee_id: str) -> set[str]:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if employee is None or employee.archived:
            return set()
        rows = db.scalars(
            select(EmployeePermission).where(EmployeePermission.employee_id == employee_id)
        ).all()
        if not rows:
            return set(ALLOWED_TOOLS.get(employee_id, set())) if employee_id in ALLOWED_TOOLS else set()
        allowed = {row.tool_name for row in rows if row.permission_level == "allow"}
        denied = {row.tool_name for row in rows if row.permission_level == "deny"}
        return (allowed & VALID_TOOL_NAMES) - denied

def is_active_employee(employee_id: str) -> bool:
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        return bool(employee and not employee.archived)
