"""Enterprise hardening: API-key roles, headers, rate limit, ready/metrics."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import app
from tests.conftest import client

KEYS = "admin:admin-key-123456,operator:operator-key-123,viewer:viewer-key-12345"


@pytest.fixture()
def secured(monkeypatch):
    monkeypatch.setenv("ENTERPRISE_API_KEYS", KEYS)
    return client()


def test_local_dev_open_and_health_warns(monkeypatch):
    monkeypatch.delenv("ENTERPRISE_API_KEYS", raising=False)
    with client() as c:
        assert c.get("/api/tools").status_code == 200
        health = c.get("/api/health").json()
        assert health["auth"]["enabled"] is False
        assert health["auth"]["warning"]


def test_auth_required_and_roles(secured):
    with secured as c:
        assert c.get("/api/tools").status_code == 401
        assert c.get("/api/tools", headers={"X-API-Key": "wrong-key-123"}).status_code == 401
        # viewer: read-only
        assert c.get("/api/tools", headers={"X-API-Key": "viewer-key-12345"}).status_code == 200
        assert c.post(
            "/api/tasks", json={"title": "x"}, headers={"X-API-Key": "viewer-key-12345"}
        ).status_code == 403
        # operator cannot use admin control endpoints
        assert c.post(
            "/api/control/pause", headers={"X-API-Key": "operator-key-123"}
        ).status_code == 403
        # bearer form works for admin reads
        assert c.get(
            "/api/metrics", headers={"Authorization": "Bearer admin-key-123456"}
        ).status_code == 200
        # health/ready stay public for probes
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/ready").status_code == 200


def test_security_headers_and_request_id():
    with client() as c:
        response = c.get("/api/tools", headers={"X-Request-ID": "req-test-1"})
        assert response.headers["x-request-id"] == "req-test-1"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert "x-response-time-ms" in response.headers


def test_rate_limit(monkeypatch):
    monkeypatch.delenv("ENTERPRISE_API_KEYS", raising=False)
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    with client() as c:
        codes = [c.get("/api/tools").status_code for _ in range(5)]
        assert codes[:3] == [200, 200, 200]
        assert 429 in codes[3:]


def test_ready_and_metrics_shape():
    with client() as c:
        ready = c.get("/api/ready")
        assert ready.status_code == 200
        body = ready.json()
        assert body["database"]["ok"] is True
        assert body["status"] in {"ready", "degraded"}  # Ollama may be absent in CI
        metrics = c.get("/api/metrics").json()
        assert set(metrics) >= {"tasks", "employees", "tool_executions", "generated_at"}
        assert "by_status" in metrics["tasks"]
        assert "success_rate" in metrics["tasks"]
        assert metrics["employees"]["total"] >= 0


def test_websocket_requires_key_when_secured(secured):
    with secured as c:
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/api/ws"):
                pass
        with c.websocket_connect("/api/ws?api_key=viewer-key-12345") as ws:
            assert ws.receive_json()["type"] == "snapshot"
