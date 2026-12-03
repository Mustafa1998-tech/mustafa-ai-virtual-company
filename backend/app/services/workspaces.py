from __future__ import annotations

from pathlib import Path


class WorkspaceManager:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def create_employee_workspace(self, employee_id: str) -> Path:
        if not employee_id or "/" in employee_id or "\\" in employee_id or ".." in employee_id:
            raise ValueError("Invalid employee workspace id")
        path = (self.root / "employees" / employee_id).resolve()
        if self.root not in path.parents:
            raise ValueError("Workspace path escapes the configured root")
        for name in ("input", "output", "working", "reports", "logs"):
            (path / name).mkdir(parents=True, exist_ok=True)
        return path
