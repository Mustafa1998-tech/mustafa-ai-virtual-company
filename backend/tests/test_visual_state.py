from __future__ import annotations

from app.agents.visual_state import DEFAULT_VISUAL_STATE, tool_visual_state


def test_coding_reviewing_and_testing_are_distinct() -> None:
    assert tool_visual_state("write_file") == ("working", "coding")
    assert tool_visual_state("read_file") == ("thinking", "reviewing")
    assert tool_visual_state("list_files") == ("thinking", "reviewing")
    assert tool_visual_state("run_tests") == ("working", "testing")
    assert tool_visual_state("http_check") == ("working", "testing")


def test_every_status_is_known_to_the_dashboard() -> None:
    # WORKING_STATUSES drives the live counters; a status outside it silently
    # stops an employee from being counted as working.
    from app.services.company import WORKING_STATUSES

    known = WORKING_STATUSES | {"idle", "waiting", "break", "meeting", "offline", "error"}
    for tool in ("write_file", "read_file", "list_files", "run_tests", "delegate_task", "send_message"):
        status, _ = tool_visual_state(tool)
        assert status in known, f"{tool} maps to unknown status {status}"


def test_unknown_tool_falls_back_to_thinking() -> None:
    assert tool_visual_state("nonexistent_tool") == DEFAULT_VISUAL_STATE
