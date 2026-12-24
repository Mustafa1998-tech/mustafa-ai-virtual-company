from __future__ import annotations

import asyncio
import fnmatch
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import HTTP_CHECK_ALLOWED_PATHS, WORKSPACE_DIR

MAX_FILE_BYTES = 200_000
MAX_LIST_ENTRIES = 200
BLOCKED_SUFFIXES = {".exe", ".dll", ".bat", ".cmd", ".ps1", ".msi", ".scr", ".com"}
PYTEST_TIMEOUT_SECONDS = 90
HTTP_PORTS = {8000}


class ToolError(ValueError):
    pass


def workspace_root() -> Path:
    """Shared workspace root. Employee tools never use this directly."""
    root = WORKSPACE_DIR.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_root(root: str | Path | None = None) -> Path:
    """Resolve a workspace root and refuse anything outside the sandbox.

    ``None`` means the shared root, which is only for backward-compatible
    direct calls and tests. Agents always get an employee-scoped root.
    """
    base = workspace_root()
    if root is None:
        return base
    candidate = Path(root)
    if not candidate.is_absolute():
        candidate = base / candidate
    resolved = candidate.resolve()
    if resolved != base and base not in resolved.parents:
        raise ToolError("جذر مساحة العمل خارج الجذر المسموح")
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def employee_root(employee_id: str, workspace_path: str | None = None) -> Path:
    """Return the isolated workspace for one employee.

    Uses the stored ``Employee.workspace_path`` when it is valid and inside the
    sandbox, otherwise falls back to ``workspace/employees/<id>``.
    """
    key = (employee_id or "").strip()
    if not key or "/" in key or "\\" in key or ".." in key:
        raise ToolError("معرّف الموظف غير صالح لمساحة العمل")
    if workspace_path:
        try:
            return resolve_root(workspace_path)
        except ToolError:
            pass
    return resolve_root(Path("employees") / key)


def safe_path(relative: str, root: str | Path | None = None) -> Path:
    base = resolve_root(root)
    if not relative or relative.strip() in {"", "."}:
        return base
    # Reject Windows drive/UNC/backslash forms even on Linux, where Path
    # would otherwise treat "C:\\Windows\\system.ini" as a relative name.
    if "\\" in relative or re.match(r"^[A-Za-z]:", relative):
        raise ToolError("المسار غير مسموح: يجب أن يكون نسبياً داخل مساحة العمل")
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ToolError("المسار غير مسموح: يجب أن يكون نسبياً داخل مساحة العمل")
    resolved = (base / candidate).resolve()
    if base != resolved and base not in resolved.parents:
        raise ToolError("المسار خارج مساحة العمل المعزولة")
    if resolved.suffix.lower() in BLOCKED_SUFFIXES:
        raise ToolError("نوع الملف غير مسموح")
    return resolved


@dataclass(slots=True)
class ToolResult:
    ok: bool
    output: str
    data: dict[str, Any] | None = None


def list_files(relative: str = ".", root: str | Path | None = None) -> ToolResult:
    base = resolve_root(root)
    target = safe_path(relative, base)
    if not target.exists():
        return ToolResult(False, f"المسار غير موجود: {relative}")
    if target.is_file():
        return ToolResult(True, f"ملف: {relative} ({target.stat().st_size} بايت)")
    entries: list[str] = []
    for item in sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
        if item.name.startswith(".git"):
            continue
        kind = "DIR " if item.is_dir() else "FILE"
        entries.append(f"{kind} {item.relative_to(base).as_posix()}")
        if len(entries) >= MAX_LIST_ENTRIES:
            entries.append("... (تم اقتطاع القائمة)")
            break
    return ToolResult(True, "\n".join(entries) if entries else "(مساحة العمل فارغة)")


def read_file(relative: str, root: str | Path | None = None) -> ToolResult:
    target = safe_path(relative, root)
    if not target.is_file():
        return ToolResult(False, f"الملف غير موجود: {relative}")
    if target.stat().st_size > MAX_FILE_BYTES:
        return ToolResult(False, "الملف أكبر من الحد المسموح (200KB)")
    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ToolResult(False, "الملف ليس نصياً UTF-8")
    return ToolResult(True, content)


def write_file(relative: str, content: str, root: str | Path | None = None) -> ToolResult:
    base = resolve_root(root)
    if not isinstance(content, str):
        return ToolResult(False, "content يجب أن يكون نصاً")
    if len(content.encode("utf-8")) > MAX_FILE_BYTES:
        return ToolResult(False, "المحتوى أكبر من الحد المسموح (200KB)")
    target = safe_path(relative, base)
    if target == base or target.is_dir():
        return ToolResult(False, "المسار يجب أن يكون ملفاً")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="\n")
    return ToolResult(True, f"تمت كتابة {relative} ({len(content)} حرفاً)", {"path": relative, "bytes": len(content)})


def _pytest_environment() -> dict[str, str]:
    """Sanitized environment for a test run inside one workspace."""
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTEST_ADDOPTS"):
        env.pop(key, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    # Do not load globally installed pytest plugins from the host machine.
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    return env


async def run_pytest(relative: str = ".", root: str | Path | None = None) -> ToolResult:
    base = resolve_root(root)
    target = safe_path(relative, base)
    if not target.exists():
        return ToolResult(False, f"المسار غير موجود: {relative}")
    cwd = target if target.is_dir() else target.parent
    if cwd != base and base not in cwd.parents:
        return ToolResult(False, "تشغيل الاختبارات مسموح داخل مساحة العمل فقط")
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "--maxfail=5",
        "-p",
        "no:cacheprovider",
        # A hostile conftest.py must not execute before the tests are collected.
        "--noconftest",
    ]
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            cwd=str(cwd),
            env=_pytest_environment(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=PYTEST_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            return ToolResult(False, f"انتهت مهلة تشغيل الاختبارات ({PYTEST_TIMEOUT_SECONDS} ثانية)")
    except FileNotFoundError:
        return ToolResult(False, "pytest غير مثبت في بيئة المشروع")
    output = stdout.decode("utf-8", errors="replace")[-12000:]
    return ToolResult(proc.returncode == 0, output or "(لا مخرجات)", {"returncode": proc.returncode})


def _http_scope(url: str) -> str | None:
    """Return a rejection reason, or ``None`` when the URL is in scope."""
    parts = urlsplit(url)
    if parts.scheme != "http":
        return "مسموح ببروتوكول http المحلي فقط"
    if (parts.hostname or "").lower() not in {"127.0.0.1", "localhost"}:
        return "مسموح فقط بخدمات localhost المحلية"
    try:
        port = parts.port
    except ValueError:
        return "منفذ غير صالح"
    if port not in HTTP_PORTS:
        return "مسموح فقط بفحص واجهة الـ API المحلية على المنفذ 8000"
    path = parts.path or "/"
    if not any(fnmatch.fnmatchcase(path, pattern) for pattern in HTTP_CHECK_ALLOWED_PATHS):
        allowed = ", ".join(HTTP_CHECK_ALLOWED_PATHS)
        return f"المسار {path} خارج نطاق الفحص المسموح ({allowed})"
    return None


async def local_http_check(url: str) -> ToolResult:
    rejection = _http_scope(url)
    if rejection:
        return ToolResult(False, rejection, {"blocked": True})
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=False, trust_env=False) as client:
            response = await client.get(url)
        body = response.text[:4000]
        return ToolResult(
            response.is_success,
            f"HTTP {response.status_code}\n{body}",
            {"status": response.status_code},
        )
    except httpx.HTTPError as exc:
        return ToolResult(False, f"فشل الاتصال: {exc}")


def python_version() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
