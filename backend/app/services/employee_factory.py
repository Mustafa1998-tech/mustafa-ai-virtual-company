from __future__ import annotations

import json
import re

from app.config import PREFERRED_MODELS, WORKSPACE_DIR
from app.database.db import SessionLocal
from app.database.models import Employee, EmployeePermission, EmployeeSkill, ProvisioningLog, Skill, Workstation, new_id
from app.events.bus import event
from app.services.office_manager import OfficeCapacityError, OfficeManager
from app.services.skills import SkillManager
from app.services.workspaces import WorkspaceManager


class ProvisioningError(ValueError):
    pass


class EmployeeFactory:
    def __init__(self, company):
        self.company = company

    async def provision(self, request):
        info = await self.company.refresh_ollama()
        available = {item["name"] for item in info.get("models", [])}
        # On-prem resilience: if Ollama is unreachable (no models reported),
        # still provision the employee; execution waits until a model exists.
        # Only reject when Ollama answered and the model is genuinely absent.
        if request.model not in available and (available or request.model not in PREFERRED_MODELS):
            raise ProvisioningError(f"النموذج المحلي غير متاح: {request.model}")
        safe_base = re.sub(r"[^a-z0-9]+", "-", (request.name_en or request.name).lower()).strip("-") or "employee"
        with SessionLocal() as db:
            if db.query(Employee).filter(Employee.name == request.name, Employee.archived.is_(False)).first():
                raise ProvisioningError("يوجد موظف نشط بهذا الاسم بالفعل")
            employee_id = f"emp_{safe_base}_{new_id('x').split('_', 1)[1]}"
            occupied = {row.id for row in db.query(Workstation).filter(Workstation.employee_id.is_not(None)).all()}
            positions = OfficeManager().positions
            requested_office = request.office_type if request.office_type in {"shared", "private"} else "shared"
            candidates = [
                item
                for item in positions
                if item.id not in occupied
                and ((item.zone_id == "private") if requested_office == "private" else (item.zone_id != "private"))
            ]
            position = candidates[0] if candidates else None
            if position is None and requested_office == "private":
                raise OfficeCapacityError("لا توجد مكاتب خاصة متاحة حاليًا")
            if position is None:
                raise OfficeCapacityError("لا توجد مكاتب متاحة إضافية في المكتب الافتراضي")
            employee = Employee(
                id=employee_id,
                name=request.name,
                name_en=request.name_en or request.name,
                title=request.job_title,
                title_en=request.job_title,
                model=request.model,
                department=request.department,
                description=request.description,
                status="idle",
                animation_state="idle",
                online=False,
                provisioning_status="provisioning",
                avatar_key=request.avatar_key,
                is_manager=request.is_manager,
                office_type=requested_office,
            )
            db.add(employee)
            db.add(ProvisioningLog(employee_id=employee_id, operation="employee_created", status="ok", details="created"))
            db.flush()
            try:
                workspace = WorkspaceManager(WORKSPACE_DIR).create_employee_workspace(employee_id)
                employee.workspace_path = str(workspace)
                for item in request.skills:
                    draft = SkillManager.validate_markdown(item.filename, item.content.encode("utf-8"))
                    skill = db.query(Skill).filter(Skill.name == draft.name).one_or_none()
                    if skill is None:
                        skill = Skill(name=draft.name, content=draft.content)
                        db.add(skill)
                        db.flush()
                    skill.description, skill.version, skill.category, skill.content = draft.description, draft.version, draft.category, draft.content
                    db.add(EmployeeSkill(employee_id=employee_id, skill_id=skill.id))
                for tool in sorted(set(request.permissions)):
                    db.add(EmployeePermission(employee_id=employee_id, tool_name=tool, permission_level="allow"))
                station = db.get(Workstation, position.id)
                if station is None:
                    station = Workstation(id=position.id, zone_id=position.zone_id, position_x=position.x, position_y=position.y, position_z=position.z, rotation=position.rotation)
                    db.add(station)
                station.status = "occupied"
                station.employee_id = employee_id
                employee.desk_x, employee.desk_y, employee.desk_z, employee.facing = position.x, position.y, position.z, position.rotation
                employee.online = True
                employee.provisioning_status = "ready"
                employee.system_prompt = f"أنت موظف جديد باسم {employee.name}. المسمى: {employee.title}. القسم: {employee.department}."
                db.add(ProvisioningLog(employee_id=employee_id, operation="provisioning_completed", status="ok", details="workspace, skills, permissions, workstation ready"))
                db.commit()
                db.refresh(employee)
                await self.company.publish(event("employee.provisioning_completed", employee_id=employee_id, message="تم تجهيز الموظف والمكتب", data={"workstation_id": position.id}))
                return employee
            except Exception as exc:
                db.rollback()
                raise ProvisioningError(str(exc)) from exc
