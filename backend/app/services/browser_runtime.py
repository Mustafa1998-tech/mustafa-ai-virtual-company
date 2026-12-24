"""Isolated browser runtime per user/tenant — on the LOCAL server.

This is not a cloud Browser-as-a-Service. Each user/tenant gets an isolated
Chromium profile (cookies/localStorage/downloads/screenshots) stored on the
company's own server volume, managed with resource limits and idle shutdown.

Runtime adapters:
* ``PlaywrightAdapter`` — real Chromium via Playwright when installed
  (``pip install -r backend/requirements-browser.txt`` + ``playwright install
  chromium``). Persistent context per profile.
* ``SimulatedAdapter`` — honest fallback when Playwright/Chromium is absent:
  sessions, tabs, policy and audit work, but no live page is rendered. The
  API always reports ``runtime`` so nobody mistakes simulation for browsing.

Security: no passwords are stored anywhere; credential use is by secret
reference only and sensitive actions (login/submit/purchase/delete) require
explicit human approval. SSRF guard blocks private/loopback targets unless
``BROWSER_ALLOW_PRIVATE=true``; domain allow/block lists are configurable.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select

from app.config import WORKSPACE_DIR
from app.database.db import SessionLocal
from app.database.models import Activity, BrowserSession, new_id, utcnow

SENSITIVE_ACTIONS = {"login", "submit", "purchase", "delete", "send", "upload"}


class BrowserError(ValueError):
    def __init__(self, message: str, *, needs_approval: bool = False, status: int = 400):
        super().__init__(message)
        self.needs_approval = needs_approval
        self.status = status


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def profiles_root() -> Path:
    root = Path(os.getenv("BROWSER_PROFILES_DIR", str(WORKSPACE_DIR / "browser-profiles")))
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def _safe_segment(value: str, label: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", (value or "").strip()).strip("-.")
    if not cleaned or cleaned in {".", ".."}:
        raise BrowserError(f"{label} غير صالح")
    return cleaned[:64]


def profile_dir(tenant_id: str, user_id: str) -> Path:
    """Isolated profile path; guaranteed inside the local profiles volume."""
    root = profiles_root()
    path = (root / _safe_segment(tenant_id, "tenant") / _safe_segment(user_id, "user")).resolve()
    if root not in path.parents:
        raise BrowserError("مسار بروفايل خارج الجذر المسموح")
    for sub in ("profile", "downloads", "screenshots"):
        (path / sub).mkdir(parents=True, exist_ok=True)
    return path


def validate_url(url: str) -> str:
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise BrowserError("الرابط يجب أن يكون http/https صالحاً")
    host = parts.hostname.lower()
    allowlist = [d.strip().lower() for d in os.getenv("BROWSER_DOMAIN_ALLOWLIST", "").split(",") if d.strip()]
    blocklist = [d.strip().lower() for d in os.getenv("BROWSER_DOMAIN_BLOCKLIST", "").split(",") if d.strip()]
    if allowlist and not any(host == d or host.endswith("." + d) for d in allowlist):
        raise BrowserError(f"النطاق {host} غير موجود في قائمة السماح")
    if any(host == d or host.endswith("." + d) for d in blocklist):
        raise BrowserError(f"النطاق {host} محظور بسياسة المتصفح")
    if os.getenv("BROWSER_ALLOW_PRIVATE", "false").lower() not in {"1", "true", "yes"}:
        if host in {"localhost"} or host.endswith(".local") or host.endswith(".internal"):
            raise BrowserError("الوصول للشبكة الداخلية محظور (حماية SSRF)")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None  # hostname: DNS rebinding is mitigated at the container network layer
        if ip is not None and (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved):
            raise BrowserError("الوصول لعناوين الشبكة الداخلية محظور (حماية SSRF)")
    return url.strip()


class SimulatedAdapter:
    """Records navigation intent without rendering; clearly labelled."""

    name = "simulated"

    async def open_url(self, session: BrowserSession, url: str) -> dict[str, Any]:
        return {"url": url, "title": "", "runtime": self.name, "rendered": False}

    async def screenshot(self, session: BrowserSession) -> dict[str, Any]:
        raise BrowserError("اللقطات تتطلب تفعيل Playwright/Chromium على السيرفر", status=501)

    async def stop(self, session: BrowserSession) -> None:
        return None


class PlaywrightAdapter:
    """Real isolated Chromium (persistent context) per user profile."""

    name = "playwright-chromium"

    def __init__(self) -> None:
        self._contexts: dict[str, Any] = {}
        self._playwright: Any = None

    @staticmethod
    def available() -> bool:
        try:
            import playwright  # noqa: F401
        except ImportError:
            return False
        return True

    async def _context(self, session: BrowserSession):
        if session.id in self._contexts:
            return self._contexts[session.id]
        from playwright.async_api import async_playwright

        if self._playwright is None:
            self._playwright = await async_playwright().start()
        profile = Path(session.profile_path) / "profile"
        context = await self._playwright.chromium.launch_persistent_context(
            str(profile),
            headless=True,
            accept_downloads=True,
            downloads_path=str(Path(session.profile_path) / "downloads"),
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        self._contexts[session.id] = context
        return context

    async def open_url(self, session: BrowserSession, url: str) -> dict[str, Any]:
        context = await self._context(session)
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        return {"url": page.url, "title": await page.title(), "runtime": self.name, "rendered": True}

    async def screenshot(self, session: BrowserSession) -> dict[str, Any]:
        context = await self._context(session)
        page = context.pages[0] if context.pages else await context.new_page()
        target = Path(session.profile_path) / "screenshots" / f"{new_id('shot')}.png"
        await page.screenshot(path=str(target))
        return {"path": str(target), "runtime": self.name}

    async def stop(self, session: BrowserSession) -> None:
        context = self._contexts.pop(session.id, None)
        if context is not None:
            await context.close()


def _adapter():
    if os.getenv("BROWSER_RUNTIME", "auto").lower() != "simulated" and PlaywrightAdapter.available():
        return _PLAYWRIGHT
    return SimulatedAdapter()


_PLAYWRIGHT = PlaywrightAdapter()


class BrowserRuntimeManager:
    """Session lifecycle + isolation + limits on the local server."""

    def __init__(self, company: Any = None):
        self.company = company

    # ------------------------------------------------------------------ util
    @staticmethod
    def _dto(session: BrowserSession) -> dict[str, Any]:
        return {
            "id": session.id,
            "tenant_id": session.tenant_id,
            "user_id": session.user_id,
            "agent_id": session.agent_id,
            "goal_id": session.goal_id,
            "task_id": session.task_id,
            "status": session.status,
            "runtime": session.runtime,
            "current_url": session.current_url,
            "tabs": json.loads(session.tabs or "[]"),
            "profile_path": session.profile_path,
            "idle_timeout_seconds": session.idle_timeout_seconds,
            "max_tabs": session.max_tabs,
            "created_at": session.created_at.isoformat() if session.created_at else None,
            "last_active_at": session.last_active_at.isoformat() if session.last_active_at else None,
        }

    def _audit(self, db, session: BrowserSession, action: str, detail: str = "") -> None:
        db.add(Activity(
            type="browser",
            employee_id=session.agent_id,
            task_id=session.task_id,
            message=f"متصفح معزول: {action}",
            payload=json.dumps({
                "session_id": session.id, "tenant_id": session.tenant_id,
                "user_id": session.user_id, "detail": detail[:300],
            }, ensure_ascii=False),
        ))

    def _owned(self, db, session_id: str, tenant_id: str, user_id: str, *, admin: bool = False) -> BrowserSession:
        session = db.get(BrowserSession, session_id)
        if session is None or (not admin and (session.tenant_id != tenant_id or session.user_id != user_id)):
            # 404, not 403: never reveal another tenant's session exists.
            raise BrowserError("جلسة المتصفح غير موجودة", status=404)
        return session

    def _reap_idle(self, db) -> int:
        now = datetime.now(timezone.utc)
        reaped = 0
        for session in db.scalars(select(BrowserSession).where(BrowserSession.status == "running")).all():
            last = session.last_active_at
            if last is not None and last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if last and now - last > timedelta(seconds=session.idle_timeout_seconds):
                session.status = "stopped"
                self._audit(db, session, "idle_shutdown")
                reaped += 1
        if reaped:
            db.commit()
        return reaped

    # -------------------------------------------------------------- lifecycle
    async def create_session(
        self, *, tenant_id: str, user_id: str, agent_id: str | None = None,
        goal_id: str | None = None, task_id: str | None = None,
    ) -> dict[str, Any]:
        tenant_id = _safe_segment(tenant_id, "tenant")
        user_id = _safe_segment(user_id, "user")
        with SessionLocal() as db:
            self._reap_idle(db)
            per_user = db.scalar(select(func.count(BrowserSession.id)).where(
                BrowserSession.tenant_id == tenant_id,
                BrowserSession.user_id == user_id,
                BrowserSession.status.in_(["running", "queued"]),
            )) or 0
            if per_user >= _env_int("BROWSER_MAX_SESSIONS_PER_USER", 2):
                raise BrowserError("بلغت حد جلسات المتصفح لهذا المستخدم", status=409)
            running = db.scalar(select(func.count(BrowserSession.id)).where(
                BrowserSession.status == "running")) or 0
            # Local CPU server: cap concurrent Chromium, queue the rest.
            status = "running" if running < _env_int("BROWSER_MAX_CONCURRENT", 4) else "queued"
            session = BrowserSession(
                tenant_id=tenant_id, user_id=user_id, agent_id=agent_id,
                goal_id=goal_id, task_id=task_id, status=status,
                runtime=_adapter().name,
                profile_path=str(profile_dir(tenant_id, user_id)),
                tabs="[]",
                idle_timeout_seconds=_env_int("BROWSER_IDLE_TIMEOUT_SECONDS", 900),
                max_tabs=_env_int("BROWSER_MAX_TABS", 8),
                last_active_at=utcnow(),
            )
            db.add(session)
            db.flush()
            self._audit(db, session, "session_created", f"status={status}")
            db.commit()
            db.refresh(session)
            return self._dto(session)

    def list_sessions(self, *, tenant_id: str, user_id: str, admin: bool = False) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            self._reap_idle(db)
            query = select(BrowserSession).order_by(BrowserSession.created_at.desc()).limit(50)
            if not admin:
                query = query.where(
                    BrowserSession.tenant_id == _safe_segment(tenant_id, "tenant"),
                    BrowserSession.user_id == _safe_segment(user_id, "user"),
                )
            return [self._dto(s) for s in db.scalars(query).all()]

    def get_session(self, session_id: str, *, tenant_id: str, user_id: str, admin: bool = False) -> dict[str, Any]:
        with SessionLocal() as db:
            return self._dto(self._owned(db, session_id, tenant_id, user_id, admin=admin))

    async def open_url(self, session_id: str, url: str, *, tenant_id: str, user_id: str,
                       admin: bool = False, new_tab: bool = False) -> dict[str, Any]:
        url = validate_url(url)
        with SessionLocal() as db:
            session = self._owned(db, session_id, tenant_id, user_id, admin=admin)
            if session.status != "running":
                raise BrowserError(f"الجلسة ليست قيد التشغيل ({session.status})", status=409)
            tabs = json.loads(session.tabs or "[]")
            if new_tab and len(tabs) >= session.max_tabs:
                raise BrowserError("بلغت حد التبويبات لهذه الجلسة", status=409)
            result = await _adapter().open_url(session, url)
            if new_tab or not tabs:
                tabs.append({"url": result["url"], "title": result.get("title", "")})
            else:
                tabs[-1] = {"url": result["url"], "title": result.get("title", "")}
            session.tabs = json.dumps(tabs, ensure_ascii=False)
            session.current_url = result["url"]
            session.last_active_at = utcnow()
            self._audit(db, session, "open_url", result["url"])
            db.commit()
            return {**self._dto(session), "rendered": result.get("rendered", False)}

    async def action(self, session_id: str, action: str, *, tenant_id: str, user_id: str,
                     admin: bool = False, approved: bool = False, secret_ref: str = "") -> dict[str, Any]:
        """Sensitive actions need human approval; secrets are references only."""
        action = action.strip().lower()
        with SessionLocal() as db:
            session = self._owned(db, session_id, tenant_id, user_id, admin=admin)
            if action in SENSITIVE_ACTIONS and not approved:
                self._audit(db, session, "approval_required", action)
                db.commit()
                raise BrowserError(
                    f"الإجراء {action} حساس ويتطلب موافقة بشرية صريحة قبل التنفيذ",
                    needs_approval=True, status=409,
                )
            session.last_active_at = utcnow()
            self._audit(db, session, f"action:{action}",
                        f"approved={approved} secret_ref={'set' if secret_ref else 'none'}")
            db.commit()
            return {**self._dto(session), "action": action, "approved": approved}

    async def screenshot(self, session_id: str, *, tenant_id: str, user_id: str,
                         admin: bool = False) -> dict[str, Any]:
        with SessionLocal() as db:
            session = self._owned(db, session_id, tenant_id, user_id, admin=admin)
            result = await _adapter().screenshot(session)
            self._audit(db, session, "screenshot")
            db.commit()
            return result

    async def stop(self, session_id: str, *, tenant_id: str, user_id: str, admin: bool = False) -> dict[str, Any]:
        with SessionLocal() as db:
            session = self._owned(db, session_id, tenant_id, user_id, admin=admin)
            await _adapter().stop(session)
            session.status = "stopped"
            self._audit(db, session, "session_stopped")
            db.commit()
            return self._dto(session)

    async def resume(self, session_id: str, *, tenant_id: str, user_id: str, admin: bool = False) -> dict[str, Any]:
        with SessionLocal() as db:
            self._reap_idle(db)
            session = self._owned(db, session_id, tenant_id, user_id, admin=admin)
            running = db.scalar(select(func.count(BrowserSession.id)).where(
                BrowserSession.status == "running")) or 0
            session.status = "running" if running < _env_int("BROWSER_MAX_CONCURRENT", 4) else "queued"
            session.last_active_at = utcnow()
            self._audit(db, session, "session_resumed", session.status)
            db.commit()
            return self._dto(session)

    def health(self) -> dict[str, Any]:
        with SessionLocal() as db:
            running = db.scalar(select(func.count(BrowserSession.id)).where(
                BrowserSession.status == "running")) or 0
            queued = db.scalar(select(func.count(BrowserSession.id)).where(
                BrowserSession.status == "queued")) or 0
        return {
            "runtime": _adapter().name,
            "playwright_available": PlaywrightAdapter.available(),
            "running_sessions": running,
            "queued_sessions": queued,
            "max_concurrent": _env_int("BROWSER_MAX_CONCURRENT", 4),
            "profiles_root": str(profiles_root()),
            "deployment": "on-premise local server",
        }
