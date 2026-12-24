"""Dynamic Agent Factory: goals generate/reuse agents and delegate tasks.

No live Ollama: the heuristic planner is deterministic and auto_execute is
disabled where execution is not the subject of the test.
"""
from __future__ import annotations

import os

os.environ.setdefault("GOAL_PLANNER", "heuristic")

from tests.conftest import client  # noqa: E402


def _create_goal(c, prompt, **extra):
    response = c.post("/api/goals", json={"prompt": prompt, "auto_execute": False, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def test_sales_goal_generates_sales_agent_not_in_seed():
    with client() as c:
        before = {e["id"] for e in c.get("/api/employees").json()}
        goal = _create_goal(c, "عاوز أبيع منتج SaaS لشركات صغيرة وأجيب عملاء جدد")
        roles = {a["role_key"] for a in goal["agents"]}
        assert "sales-agent" in roles
        sales = next(a for a in goal["agents"] if a["role_key"] == "sales-agent")
        assert sales["created"] is True
        assert sales["employee_id"] not in before
        # Delegation: subtasks have parent + assignees + dependencies.
        assert goal["tasks"]
        assert all(t["parent_task_id"] == goal["root_task_id"] for t in goal["tasks"])
        assert all(t["assigned_to"] for t in goal["tasks"])
        assert any(t["depends_on"] for t in goal["tasks"])
        # Generated agent is visible in the roster / 3D snapshot data.
        employees = c.get("/api/employees").json()
        generated = next(e for e in employees if e["id"] == sales["employee_id"])
        assert generated["origin"] == "dynamic"
        assert generated["role_key"] == "sales-agent"


def test_second_sales_goal_reuses_agent_without_duplicates():
    with client() as c:
        first = _create_goal(c, "خطة مبيعات لمنتج جديد في السوق السعودي")
        second = _create_goal(c, "مبيعات إضافية: بيع اشتراكات سنوية لعملاء حاليين")
        first_sales = next(a for a in first["agents"] if a["role_key"] == "sales-agent")
        second_sales = next(a for a in second["agents"] if a["role_key"] == "sales-agent")
        assert second_sales["employee_id"] == first_sales["employee_id"]
        assert second_sales["reused"] is True
        employees = c.get("/api/employees").json()
        assert sum(1 for e in employees if e.get("role_key") == "sales-agent") == 1


def test_radiologist_goal_is_regulated_with_approval_gate():
    with client() as c:
        goal = _create_goal(c, "عين وكيل دكتور أشعة ينظم الدراسات ويحضر مسودة تقرير")
        assert goal["regulated"] is True
        assert goal["status"] == "awaiting_approval"
        radiologist = next(a for a in goal["agents"] if a["role_key"] == "radiologist")
        assert radiologist["title"] == "طبيب أشعة مساعد"
        assert radiologist["regulated"] is True
        # Restricted tools: no code execution / network checks for patient data.
        assert "run_tests" not in radiologist["tools"]
        assert "http_check" not in radiologist["tools"]
        assert "request_approval" in radiologist["tools"]
        # Every task waits for qualified human approval before execution.
        assert all(t["status"] == "awaiting_approval" for t in goal["tasks"])
        employees = c.get("/api/employees").json()
        doctor = next(e for e in employees if e["id"] == radiologist["employee_id"])
        assert doctor["lifecycle_status"] == "waiting_approval"
        assert "مرخص" in doctor["description"]


def test_different_prompt_generates_different_profession():
    with client() as c:
        goal = _create_goal(c, "عاوز وكيل معلم يشرح الرياضيات لطلاب الثانوي")
        roles = {a["role_key"] for a in goal["agents"]}
        assert "teacher" in roles
        assert "sales-agent" not in roles


def test_agent_cap_requires_human_approval(monkeypatch):
    monkeypatch.setenv("GOAL_MAX_AGENTS", "1")
    with client() as c:
        response = c.post(
            "/api/goals",
            json={"prompt": "خطة مبيعات كاملة بفريق", "auto_execute": False},
        )
        assert response.status_code == 409
        # With explicit approval the same goal proceeds.
        approved = _create_goal(c, "خطة مبيعات كاملة بفريق", approve_over_limit=True)
        assert len(approved["agents"]) >= 2


def test_goals_are_listed_with_tasks():
    with client() as c:
        created = _create_goal(c, "حلل بيانات المبيعات واعمل تقرير شهري")
        goals = c.get("/api/goals").json()
        match = next(g for g in goals if g["id"] == created["goal_id"])
        assert match["tasks"]
        assert all(t["goal_id"] == created["goal_id"] for t in match["tasks"])
