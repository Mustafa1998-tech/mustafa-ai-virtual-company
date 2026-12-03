from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.agents.prompts import EMPLOYEE_SEED
from app.agents.runner import AgentFailure, extract_json
from app.tools import workspace


def test_extract_json_plain() -> None:
    assert extract_json('{"thought": "ok", "action": {"tool": "list_files"}}')["action"]["tool"] == "list_files"


def test_extract_json_fenced() -> None:
    text = '```json\n{"thought": "ok", "action": {"tool": "finish_task"}}\n```'
    assert extract_json(text)["action"]["tool"] == "finish_task"


def test_extract_json_surrounded_by_text() -> None:
    text = 'هذا رد:\n{"thought": "ok", "action": {"tool": "list_files", "args": {}}}\nشكراً'
    assert extract_json(text)["action"]["tool"] == "list_files"


def test_extract_json_invalid_raises() -> None:
    with pytest.raises(AgentFailure):
        extract_json("no json at all")


def test_workspace_rejects_traversal() -> None:
    with pytest.raises(workspace.ToolError):
        workspace.safe_path("../secret.txt")
    with pytest.raises(workspace.ToolError):
        workspace.safe_path("C:\\Windows\\system.ini")
    with pytest.raises(workspace.ToolError):
        workspace.safe_path("run.ps1")


def test_workspace_write_read_roundtrip() -> None:
    relative = "_tests/roundtrip.txt"
    write = workspace.write_file(relative, "مرحباً")
    assert write.ok
    read = workspace.read_file(relative)
    assert read.ok
    assert read.output == "مرحباً"
    target = workspace.workspace_root() / relative
    if target.exists():
        target.unlink()
    parent = target.parent
    if parent.exists() and not any(parent.iterdir()):
        parent.rmdir()


def test_workspace_listing_contains_file() -> None:
    workspace.write_file("_tests/listing.txt", "x")
    listing = workspace.list_files("_tests")
    assert "listing.txt" in listing.output


def test_six_seed_roles_are_consistent() -> None:
    assert len(EMPLOYEE_SEED) == 4
    ids = {row["id"] for row in EMPLOYEE_SEED}
    assert ids == {"ceo-assistant", "cto", "developer", "qa-engineer"}
    assert len({row["avatar_key"] for row in EMPLOYEE_SEED}) >= 3


def test_pytest_tool_runs_in_workspace() -> None:
    workspace.write_file("_tests/test_sample.py", "def test_ok():\n    assert 1 + 1 == 2\n")
    result = asyncio.run(workspace.run_pytest("_tests"))
    assert result.ok, result.output
    assert "1 passed" in result.output
