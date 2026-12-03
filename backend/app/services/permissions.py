from __future__ import annotations


class PermissionDenied(PermissionError):
    pass


class PermissionManager:
    def __init__(self, allowed_tools: set[str] | None = None):
        self.allowed_tools = allowed_tools or set()

    def assert_allowed(self, permissions: list[str] | set[str], tool_name: str) -> None:
        if tool_name not in permissions or tool_name not in self.allowed_tools:
            raise PermissionDenied(f"Tool is not authorized: {tool_name}")
