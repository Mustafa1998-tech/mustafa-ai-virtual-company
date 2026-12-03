from app.database.db import engine
from app.database.models import Base, Employee, EmployeePermission, EmployeeSkill, Skill, Workstation
from sqlalchemy import inspect
from sqlalchemy.orm import Session


def test_dynamic_hiring_tables_exist_and_support_relationship_rows():
    Base.metadata.create_all(engine)
    tables = set(inspect(engine).get_table_names())
    assert {"skills", "employee_skills", "workstations", "employee_permissions", "provisioning_logs"} <= tables

    with Session(engine) as db:
        employee = Employee(
            id="dynamic_test",
            name="أحمد",
            name_en="Ahmed",
            title="محلل بيانات",
            title_en="Data Analyst",
            department="Data & Analytics",
            provisioning_status="ready",
        )
        skill = Skill(name="model-test-skill", description="Data analysis", version="1.0.0", content="# Skill")
        db.add_all([employee, skill])
        db.flush()
        db.add(EmployeeSkill(employee_id=employee.id, skill_id=skill.id))
        db.add(EmployeePermission(employee_id=employee.id, tool_name="read_workspace_file", permission_level="allow"))
        db.add(Workstation(id="ws_test", zone_id="analytics", position_x=1, position_y=0, position_z=2, employee_id=employee.id))
        db.commit()

        assert db.get(Skill, skill.id).name == "model-test-skill"
        assert db.get(Workstation, "ws_test").employee_id == employee.id
