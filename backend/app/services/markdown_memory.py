"""Persistent Markdown memory for agents and the company.

Every generated agent owns ``workspace/employees/<agent-id>/MEMORY.md`` and
the company keeps an index at ``workspace/company/MEMORY.md``.  The files are
plain Markdown on the local server: they survive pod release/archiving, are
appended at goal/task/approval/outcome boundaries, and a bounded summary is
injected into the agent context on later tasks.  Secrets are redacted before
anything is written; patient/customer identifiers must never be passed in.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from app.config import WORKSPACE_DIR

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_SECRET_PATTERNS = [
    re.compile(r"(?i)\b(password|passwd|api[_-]?key|access[_-]?token|token|secret|authorization)\b\s*[:=]\s*\S+"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
]


def redact(text: str) -> str:
    value = str(text or "")
    for pattern in _SECRET_PATTERNS:
        value = pattern.sub(lambda m: (m.group(0).split("=")[0].split(":")[0] + "=[redacted]")
                            if ("=" in m.group(0) or ":" in m.group(0)) else "[redacted]", value)
    return value


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


class MarkdownMemory:
    def __init__(self, root: Path | None = None):
        self.root = (root or WORKSPACE_DIR).resolve()

    # ------------------------------------------------------------------ paths
    def agent_path(self, agent_id: str) -> Path:
        if not _SAFE_ID.match(agent_id or ""):
            raise ValueError("معرّف وكيل غير صالح")
        path = (self.root / "employees" / agent_id / "MEMORY.md").resolve()
        if self.root not in path.parents:
            raise ValueError("مسار الذاكرة خارج مساحة العمل")
        return path

    def company_path(self) -> Path:
        return (self.root / "company" / "MEMORY.md").resolve()

    def relative(self, path: Path) -> str:
        try:
            return str(path.resolve().relative_to(self.root))
        except ValueError:
            return path.name

    # ------------------------------------------------------------------ write
    def ensure_agent(self, agent_id: str, *, name: str = "", title: str = "",
                     role_key: str = "", department: str = "") -> Path:
        path = self.agent_path(agent_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(
                f"# ذاكرة الوكيل — {redact(name) or agent_id}\n\n"
                f"- المعرّف: `{agent_id}`\n"
                f"- الدور: {redact(title)} ({redact(role_key)})\n"
                f"- القسم: {redact(department)}\n"
                f"- أُنشئت الذاكرة: {_now()}\n\n"
                "## السجل\n\n",
                encoding="utf-8",
            )
        return path

    def ensure_company(self) -> Path:
        path = self.company_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(
                "# ذاكرة الشركة — Mustafa AI Virtual Company\n\n"
                "فهرس الأهداف والوكلاء والمكاتب المؤقتة والقرارات والدروس.\n"
                "ذاكرة كل وكيل التفصيلية في `employees/<agent-id>/MEMORY.md`.\n\n"
                "## السجل\n\n",
                encoding="utf-8",
            )
        return path

    @staticmethod
    def _append(path: Path, heading: str, body: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = f"\n### {_now()} — {redact(heading).strip()}\n\n{redact(body).strip()}\n"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(entry)

    def append_agent(self, agent_id: str, heading: str, body: str, **identity) -> Path:
        path = self.ensure_agent(agent_id, **identity)
        self._append(path, heading, body)
        return path

    def append_company(self, heading: str, body: str) -> Path:
        path = self.ensure_company()
        self._append(path, heading, body)
        return path

    # ------------------------------------------------------------------- read
    def read_agent(self, agent_id: str) -> dict:
        path = self.agent_path(agent_id)
        return self._read(path)

    def read_company(self) -> dict:
        return self._read(self.company_path())

    def _read(self, path: Path) -> dict:
        exists = path.exists()
        return {
            "path": self.relative(path),
            "exists": exists,
            "content": path.read_text(encoding="utf-8") if exists else "",
            "updated_at": (
                datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
                if exists else None
            ),
        }

    def summary_for_prompt(self, agent_id: str, *, max_chars: int = 3500) -> str:
        """Bounded recall: identity header + most recent entries."""
        try:
            path = self.agent_path(agent_id)
        except ValueError:
            return ""
        if not path.exists():
            return ""
        text = path.read_text(encoding="utf-8")
        if len(text) <= max_chars:
            return text.strip()
        head = text[:700]
        tail = text[-(max_chars - len(head) - 40):]
        return (head.rstrip() + "\n\n…[ذاكرة أقدم مختصرة]…\n\n" + tail.lstrip()).strip()


markdown_memory = MarkdownMemory()
