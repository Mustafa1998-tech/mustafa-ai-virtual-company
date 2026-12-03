from __future__ import annotations

from tests.conftest import client


def test_health_endpoint() -> None:
    with client() as api:
        response = api.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "Mustafa AI Virtual Company"
    assert "ollama" in body


def test_state_has_real_company_shape() -> None:
    with client() as api:
        response = api.get("/api/state")
    assert response.status_code == 200
    data = response.json()
    assert data["stats"]["total_employees"] == 4
    assert len(data["employees"]) == 4
    ids = {employee["id"] for employee in data["employees"]}
    assert ids == {"ceo-assistant", "cto", "developer", "qa-engineer"}
    assert all(employee["model"] is not None for employee in data["employees"])
    for key in (
        "total_employees",
        "active_employees",
        "working_employees",
        "waiting_employees",
        "break_employees",
        "active_tasks",
        "completed_tasks",
        "failed_tasks",
    ):
        assert key in data["stats"]


def test_arabic_payload_is_utf8() -> None:
    with client() as api:
        response = api.get("/api/employees")
    assert response.status_code == 200
    names = [row["name"] for row in response.json()]
    assert any("مساعد" in name for name in names)


def test_employee_not_found() -> None:
    with client() as api:
        response = api.get("/api/employees/does-not-exist")
    assert response.status_code == 404


def test_employee_detail_returns_200() -> None:
    with client() as api:
        response = api.get("/api/employees/qa-engineer")
    assert response.status_code == 200
    assert response.json()["id"] == "qa-engineer"


def test_mission_validation() -> None:
    with client() as api:
        response = api.post("/api/tasks", json={"title": "x", "description": "too short"})
    assert response.status_code == 422


def test_pause_resume_controls() -> None:
    with client() as api:
        assert api.post("/api/control/pause").status_code == 200
        paused = api.get("/api/state").json()
        assert paused["system"]["paused"] is True
        assert paused["stats"]["waiting_employees"] >= 1
        assert api.post("/api/control/resume").status_code == 200
        resumed = api.get("/api/state").json()
        assert resumed["system"]["paused"] is False


def test_websocket_sends_snapshot() -> None:
    with client() as api:
        with api.websocket_connect("/api/ws") as websocket:
            message = websocket.receive_json()
    assert message["type"] == "snapshot"
    assert len(message["data"]["employees"]) == 4
