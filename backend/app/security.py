"""Enterprise API-key authentication, authorization and rate limiting.

Local-first by default: when ``ENTERPRISE_API_KEYS`` is not configured the API
stays open for local development (with a loud warning in logs and /api/health).
For any shared/production deployment configure keys, for example::

    ENTERPRISE_API_KEYS=admin:<long-random>,operator:<long-random>,viewer:<long-random>

Clients send the key as ``X-API-Key: <key>`` or ``Authorization: Bearer <key>``.
Roles are hierarchical: ``viewer`` (read) < ``operator`` (read/write) <
``admin`` (everything, including control, settings, backups and deletes).
"""
from __future__ import annotations

import hmac
import os
import time
from collections import defaultdict, deque
from threading import Lock

ROLE_RANK = {"viewer": 1, "operator": 2, "admin": 3}
PUBLIC_API_PATHS = {"/api/health", "/api/ready"}


def parse_api_keys(raw: str | None = None) -> dict[str, str]:
    """Parse ``role:key`` pairs into a ``{key: role}`` mapping."""
    value = os.getenv("ENTERPRISE_API_KEYS", "") if raw is None else raw
    keys: dict[str, str] = {}
    for item in value.split(","):
        item = item.strip()
        if not item or ":" not in item:
            continue
        role, key = item.split(":", 1)
        role, key = role.strip().lower(), key.strip()
        if role in ROLE_RANK and len(key) >= 8:
            keys[key] = role
    return keys


def auth_enabled() -> bool:
    return bool(parse_api_keys())


def role_for_key(candidate: str | None) -> str | None:
    if not candidate:
        return None
    for key, role in parse_api_keys().items():
        if hmac.compare_digest(candidate, key):
            return role
    return None


def required_role(method: str, path: str) -> str:
    """Minimum role for an API request."""
    if method in {"GET", "HEAD", "OPTIONS"}:
        # Backup downloads expose the whole database: admin only.
        if path.startswith("/api/backups/"):
            return "admin"
        return "viewer"
    if method == "DELETE":
        return "admin"
    if path.startswith(("/api/control/", "/api/settings", "/api/backups")):
        return "admin"
    if path.endswith("/permissions"):
        return "admin"
    return "operator"


def authorize(method: str, path: str, candidate: str | None) -> tuple[bool, str | None, int]:
    """Return (allowed, role, http_status_if_denied)."""
    if not path.startswith("/api/") or path in PUBLIC_API_PATHS:
        return True, None, 200
    if not auth_enabled():
        return True, "local-dev", 200
    role = role_for_key(candidate)
    if role is None:
        return False, None, 401
    if ROLE_RANK[role] < ROLE_RANK[required_role(method, path)]:
        return False, role, 403
    return True, role, 200


class RateLimiter:
    """Small in-memory sliding-window limiter (single-process deployments).

    Behind a load balancer / multiple replicas, enforce limits at the gateway
    as well; this limiter still protects a single node from abuse bursts.
    """

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, bucket: str, limit_per_minute: int) -> bool:
        if limit_per_minute <= 0:
            return True
        now = time.monotonic()
        with self._lock:
            hits = self._hits[bucket]
            while hits and hits[0] <= now - 60.0:
                hits.popleft()
            if len(hits) >= limit_per_minute:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:  # pragma: no cover - test helper
        with self._lock:
            self._hits.clear()


rate_limiter = RateLimiter()


def rate_limit_per_minute() -> int:
    try:
        return int(os.getenv("RATE_LIMIT_PER_MINUTE", "1200"))
    except ValueError:
        return 1200
