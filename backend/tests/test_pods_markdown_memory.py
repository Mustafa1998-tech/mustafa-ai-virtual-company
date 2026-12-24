"""Agent pods + persistent Markdown memory.

A dynamic agent gets a temporary pod and a MEMORY.md the moment its goal is
created; the pod is released when work ends/archiving happens, the memory
file stays, and later tasks read a bounded summary back into context.
"""
from __future__ import annotations

import os

os.environ.setdefault("GOAL_PLANNER", "heuristic")

from tests.conftest import client  # noqa: E402


def _goal(c, prompt):
    r = c.post("/api/goals", json={"prompt": prompt, "auto_execute": False})
    assert r.status_code == 201, r.text
    return r.json()


def test_sales_goal_allocates_pods_and_creates_markdown_memory():
    with client() as c:
        goal = _goal(c, "عيّن وكيل مبيعات لمنتج جديد واجلب عملاء")
        assert goal["agents"]
        for agent in goal["agents"]:
            assert agent["pod_status"] == "assigned"
            assert agent["pod_label"].startswith("POD-")
            assert agent["memory_path"].endswith("/MEMORY.md")
            memory = c.get(f"/api/employees/{agent['employee_id']}/memory-md")
            assert memory.status_code == 200
            body = memory.json()
            assert body["exists"] is True
            assert "المكتب المؤقت" in body["content"]
            assert agent["pod_label"] in body["content"]
        pods = c.get("/api/pods").json()
        occupied = {p["employee_id"] for p in pods if p["status"] == "occupied"}
        assert {a["employee_id"] for a in goal["agents"]} <= occupied
        state = c.get("/api/state").json()
        assert state["pods"]
        sales = next(e for e in state["employees"]
                     if e.get("role_key") == "sales-agent")
        assert sales["pod_status"] == "assigned"
        assert sales["location"] == "pod"
        company_memory = c.get("/api/company/memory-md").json()
        assert company_memory["exists"] is True
        assert "MEMORY.md" in company_memory["content"]


def test_radiologist_waits_for_approval_inside_pod():
    with client() as c:
        goal = _goal(c, "عين وكيل دكتور أشعة ينظم الدراسات ويحضر مسودة تقرير")
        doctor = next(a for a in goal["agents"] if a["role_key"] == "radiologist")
        assert doctor["pod_status"] == "assigned"
        employees = c.get("/api/employees").json()
        row = next(e for e in employees if e["id"] == doctor["employee_id"])
        assert row["lifecycle_status"] == "waiting_approval"
        assert row["pod_label"] == doctor["pod_label"]
        assert all(t["status"] == "awaiting_approval" for t in goal["tasks"])


def test_archive_releases_pod_but_keeps_memory():
    with client() as c:
        goal = _goal(c, "خطة مبيعات لمنتج جديد في السوق السعودي")
        sales = next(a for a in goal["agents"] if a["role_key"] == "sales-agent")
        pod_label = sales["pod_label"]
        r = c.post(f"/api/employees/{sales['employee_id']}/archive")
        assert r.status_code == 200, r.text
        pods = c.get("/api/pods").json()
        freed = next(p for p in pods if p["label"] == pod_label)
        assert freed["status"] == "available"
        assert freed["employee_id"] is None
        memory = c.get(f"/api/employees/{sales['employee_id']}/memory-md").json()
        assert memory["exists"] is True
        assert "أرشفة الوكيل" in memory["content"]


def test_reuse_reads_and_updates_memory_and_gets_new_pod():
    with client() as c:
        first = _goal(c, "مبيعات اشتراكات سنوية لعملاء حاليين")
        second = _goal(c, "مبيعات إضافية لعملاء جدد في الرياض")
        a1 = next(a for a in first["agents"] if a["role_key"] == "sales-agent")
        a2 = next(a for a in second["agents"] if a["role_key"] == "sales-agent")
        assert a2["employee_id"] == a1["employee_id"]
        assert a2["reused"] is True
        assert a2["pod_status"] == "assigned"
        content = c.get(
            f"/api/employees/{a1['employee_id']}/memory-md").json()["content"]
        assert "إعادة استخدام" in content


def test_pod_queue_and_promotion_and_secret_redaction(tmp_path):
    from app.database.db import SessionLocal, ensure_schema
    from app.database.models import Employee
    from app.services.markdown_memory import MarkdownMemory, redact
    from app.services.pods import allocate_pod, release_pod

    ensure_schema()
    with SessionLocal() as db:
        # Free pods held by earlier tests in the shared test database.
        from app.database.models import Workstation
        for station in db.query(Workstation).filter(Workstation.kind == "pod").all():
            station.employee_id = None
            station.status = "available"
            station.goal_id = None
        db.commit()
        agents = []
        for i in range(9):
            agent = Employee(
                id=f"agent_queue_{i}", name=f"وكيل {i}", name_en=f"Agent {i}",
                title="وكيل", title_en="Agent", origin="dynamic",
                role_key="sales-agent", lifecycle_status="created",
            )
            db.add(agent)
            db.flush()
            agents.append(agent)
        payloads = [allocate_pod(db, a, "goal_queue") for a in agents]
        db.commit()
        assert [p["pod_status"] for p in payloads[:8]] == ["assigned"] * 8
        assert payloads[8]["pod_status"] == "queued"
        assert agents[8].location == "pod-queue"
        result = release_pod(db, agents[0])
        db.commit()
        assert result["promoted_employee_id"] == agents[8].id
        assert agents[8].lifecycle_status != "waiting_pod"
        for agent in agents:
            release_pod(db, agent, archive=True)
            agent.archived = True
        # Leave the shared test DB clean for goal tests that expect creation.
        for agent in db.query(Employee).filter(
                Employee.origin == "dynamic", Employee.archived.is_(False)).all():
            release_pod(db, agent, archive=True)
            agent.archived = True
        db.commit()

    memory = MarkdownMemory(tmp_path)
    memory.append_agent("agent_x", "اختبار", "password=hunter2 api_key=abc123")
    text = memory.read_agent("agent_x")["content"]
    assert "hunter2" not in text and "abc123" not in text
    assert "[redacted]" in text
    assert "hunter2" not in redact("token: hunter2")
    try:
        memory.agent_path("../escape")
        raise AssertionError("path traversal must fail")
    except ValueError:
        pass
    summary = memory.summary_for_prompt("agent_x", max_chars=200)
    assert len(summary) <= 260
