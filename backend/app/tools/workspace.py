from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.config import WORKSPACE_DIR

MAX_FILE_BYTES = 200_000
MAX_LIST_ENTRIES = 200
BLOCKED_SUFFIXES = {".exe", ".dll", ".bat", ".cmd", ".ps1", ".msi", ".scr", ".com"}


class ToolError(ValueError):
    pass


def workspace_root() -> Path:
    root = WORKSPACE_DIR.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def safe_path(relative: str) -> Path:
    if not relative or relative.strip() in {"", "."}:
        return workspace_root()
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ToolError("المسار غير مسموح: يجب أن يكون نسبياً داخل مساحة العمل")
    resolved = (workspace_root() / candidate).resolve()
    root = workspace_root()
    if root != resolved and root not in resolved.parents:
        raise ToolError("المسار خارج مساحة العمل المعزولة")
    if resolved.suffix.lower() in BLOCKED_SUFFIXES:
        raise ToolError("نوع الملف غير مسموح")
    return resolved


@dataclass(slots=True)
class ToolResult:
    ok: bool
    output: str
    data: dict[str, Any] | None = None


def list_files(relative: str = ".") -> ToolResult:
    target = safe_path(relative)
    if not target.exists():
        return ToolResult(False, f"المسار غير موجود: {relative}")
    if target.is_file():
        return ToolResult(True, f"ملف: {relative} ({target.stat().st_size} بايت)")
    entries: list[str] = []
    for item in sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
        if item.name.startswith(".git"):
            continue
        kind = "DIR " if item.is_dir() else "FILE"
        entries.append(f"{kind} {item.relative_to(workspace_root()).as_posix()}")
        if len(entries) >= MAX_LIST_ENTRIES:
            entries.append("... (تم اقتطاع القائمة)")
            break
    return ToolResult(True, "\n".join(entries) if entries else "(مساحة العمل فارغة)")


def read_file(relative: str) -> ToolResult:
    target = safe_path(relative)
    if not target.is_file():
        return ToolResult(False, f"الملف غير موجود: {relative}")
    if target.stat().st_size > MAX_FILE_BYTES:
        return ToolResult(False, "الملف أكبر من الحد المسموح (200KB)")
    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ToolResult(False, "الملف ليس نصياً UTF-8")
    return ToolResult(True, content)


def write_file(relative: str, content: str) -> ToolResult:
    if not isinstance(content, str):
        return ToolResult(False, "content يجب أن يكون نصاً")
    if len(content.encode("utf-8")) > MAX_FILE_BYTES:
        return ToolResult(False, "المحتوى أكبر من الحد المسموح (200KB)")
    target = safe_path(relative)
    if target == workspace_root() or target.is_dir():
        return ToolResult(False, "المسار يجب أن يكون ملفاً")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="\n")
    return ToolResult(True, f"تمت كتابة {relative} ({len(content)} حرفاً)", {"path": relative, "bytes": len(content)})


async def run_pytest(relative: str = ".") -> ToolResult:
    target = safe_path(relative)
    if not target.exists():
        return ToolResult(False, f"المسار غير موجود: {relative}")
    cwd = target if target.is_dir() else target.parent
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTEST_ADDOPTS"] = "-p no:cacheprovider"
    command = [sys.executable, "-m", "pytest", "-q", "--maxfail=5"]
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            cwd=str(cwd),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=90)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            return ToolResult(False, "انتهت مهلة تشغيل الاختبارات (90 ثانية)")
    except FileNotFoundError:
        return ToolResult(False, "pytest غير مثبت في بيئة المشروع")
    output = stdout.decode("utf-8", errors="replace")[-12000:]
    return ToolResult(proc.returncode == 0, output or "(لا مخرجات)", {"returncode": proc.returncode})


async def local_http_check(url: str) -> ToolResult:
    allowed_prefixes = (
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    )
    if not url.startswith(allowed_prefixes):
        return ToolResult(False, "مسموح فقط بفحص خدمات localhost المحلية (8000/5173)")
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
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
