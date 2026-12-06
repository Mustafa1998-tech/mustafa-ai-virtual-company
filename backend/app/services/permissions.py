"""Permission engine for tool execution.

One gate decides whether an employee may run a tool. The allowlist itself is
resolved by :mod:`app.agents.tooling`; this module only enforces the decision
and keeps the legacy ``PermissionManager`` API used by older tests.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.agents.tooling import TOOL_CATALOG


class PermissionDenied(PermissionError):
    pass


@dataclass(frozen=True)
class PermissionDecision:
    allowed: bool
    reason: str = ""


class PermissionEngine:
    """Checks a resolved tool allowlist. It never widens permissions."""

    def __init__(self, allowed_tools: set[str] | None = None) -> None:
        self.allowed_tools: set[str] = set(allowed_tools or set())

    def check(self, tool_name: str) -> PermissionDecision:
        name = (tool_name or "").strip().lower()
        if not name:
            return PermissionDecision(False, "لم تُحدَّد أداة")
        if name not in TOOL_CATALOG:
            return PermissionDecision(False, f"أداة غير معروفة: {name}")
        if name not in self.allowed_tools:
            return PermissionDecision(False, f"الأداة {name} غير مصرح بها لهذا الموظف")
        return PermissionDecision(True)

    def assert_allowed(self, tool_name: str) -> None:
        decision = self.check(tool_name)
        if not decision.allowed:
            raise PermissionDenied(decision.reason)


class PermissionManager:
    """Legacy wrapper kept for existing callers and tests."""

    def __init__(self, allowed_tools: set[str] | None = None):
        self.allowed_tools = allowed_tools or set()

    def assert_allowed(self, permissions: list[str] | set[str], tool_name: str) -> None:
        if tool_name not in permissions or tool_name not in self.allowed_tools:
            raise PermissionDenied(f"Tool is not authorized: {tool_name}")
