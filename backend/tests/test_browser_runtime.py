"""Isolated local-server browser: profile isolation, policy, lifecycle."""
from __future__ import annotations

import os

os.environ.setdefault("BROWSER_RUNTIME", "simulated")

from tests.conftest import client  # noqa: E402

ALICE = {"X-Tenant-Id": "acme", "X-User-Id": "alice"}
BOB = {"X-Tenant-Id": "acme", "X-User-Id": "bob"}
OTHER_TENANT = {"X-Tenant-Id": "globex", "X-User-Id": "alice"}


def _session(c, headers, **extra):
    response = c.post("/api/browser/sessions", json=extra, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_profiles_are_isolated_per_user_and_tenant():
    with client() as c:
        alice = _session(c, ALICE, agent_id="sales-agent")
        bob = _session(c, BOB)
        assert alice["profile_path"] != bob["profile_path"]
        assert "acme/alice" in alice["profile_path"].replace("\\", "/")
        # Cross-user and cross-tenant access is invisible (404).
        assert c.get(f"/api/browser/sessions/{alice['id']}", headers=BOB).status_code == 404
        assert c.get(f"/api/browser/sessions/{alice['id']}", headers=OTHER_TENANT).status_code == 404
        assert c.post(f"/api/browser/sessions/{alice['id']}/stop", headers=BOB).status_code == 404
        # Lists only show own sessions.
        assert {s["id"] for s in c.get("/api/browser/sessions", headers=BOB).json()} == {bob["id"]}
        c.post(f"/api/browser/sessions/{alice['id']}/stop", headers=ALICE)
        c.post(f"/api/browser/sessions/{bob['id']}/stop", headers=BOB)


def test_url_policy_blocks_ssrf_and_bad_schemes():
    with client() as c:
        session = _session(c, ALICE)
        for bad in ("http://127.0.0.1/admin", "http://192.168.1.1/", "file:///etc/passwd",
                    "http://localhost:8000/api", "javascript:alert(1)"):
            response = c.post(f"/api/browser/sessions/{session['id']}/open",
                              json={"url": bad}, headers=ALICE)
            assert response.status_code == 400, bad
        ok = c.post(f"/api/browser/sessions/{session['id']}/open",
                    json={"url": "https://example.com/pricing"}, headers=ALICE)
        assert ok.status_code == 200
        assert ok.json()["current_url"] == "https://example.com/pricing"
        assert ok.json()["tabs"]
        c.post(f"/api/browser/sessions/{session['id']}/stop", headers=ALICE)


def test_sensitive_actions_require_human_approval():
    with client() as c:
        session = _session(c, ALICE)
        blocked = c.post(f"/api/browser/sessions/{session['id']}/actions",
                         json={"action": "purchase"}, headers=ALICE)
        assert blocked.status_code == 409
        approved = c.post(f"/api/browser/sessions/{session['id']}/actions",
                          json={"action": "purchase", "approved": True,
                                "secret_ref": "vault://acme/alice/shop"},
                          headers=ALICE)
        assert approved.status_code == 200
        c.post(f"/api/browser/sessions/{session['id']}/stop", headers=ALICE)


def test_session_lifecycle_stop_and_resume():
    with client() as c:
        session = _session(c, ALICE)
        assert session["status"] in {"running", "queued"}
        assert session["runtime"] == "simulated"  # honest: no live Chromium in tests
        stopped = c.post(f"/api/browser/sessions/{session['id']}/stop", headers=ALICE).json()
        assert stopped["status"] == "stopped"
        resumed = c.post(f"/api/browser/sessions/{session['id']}/resume", headers=ALICE).json()
        assert resumed["status"] in {"running", "queued"}
        c.post(f"/api/browser/sessions/{session['id']}/stop", headers=ALICE)


def test_browser_health_reports_on_premise_runtime():
    with client() as c:
        health = c.get("/api/browser/health").json()
        assert health["deployment"] == "on-premise local server"
        assert health["max_concurrent"] >= 1
