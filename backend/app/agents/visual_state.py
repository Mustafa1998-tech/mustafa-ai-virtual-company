"""Honest mapping from a real tool execution to the employee's visible state.

The frontend renders an avatar pose from ``animation_state``. That value must
come from something that actually happened, never from a guess. Each entry
below pairs a coarse ``status`` (used by dashboards and statistics) with a
fine ``animation`` (used only by the 3D scene).

Keeping the two apart matters: ``status`` feeds ``WORKING_STATUSES`` and the
headline counters, so it stays within the existing vocabulary. ``animation``
carries the richer visual detail the office needs.
"""

from __future__ import annotations

# tool name -> (status, animation)
TOOL_VISUAL_STATE: dict[str, tuple[str, str]] = {
    "write_file": ("working", "coding"),
    "read_file": ("thinking", "reviewing"),
    "list_files": ("thinking", "reviewing"),
    "run_tests": ("working", "testing"),
    "http_check": ("working", "testing"),
    "delegate_task": ("walking", "handoff"),
    "send_message": ("talking", "talking"),
    "request_approval": ("talking", "talking"),
}

DEFAULT_VISUAL_STATE: tuple[str, str] = ("thinking", "thinking")


def tool_visual_state(tool: str) -> tuple[str, str]:
    """Return the (status, animation) pair for a tool the agent just called."""
    return TOOL_VISUAL_STATE.get(tool, DEFAULT_VISUAL_STATE)
