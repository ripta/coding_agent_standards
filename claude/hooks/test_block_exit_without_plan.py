"""Tests for block-exit-without-plan.py. Run: uv run --with pytest pytest claude/hooks

The payload shapes were recorded from Claude Code 2.1.353. It sends an empty tool_input when the plan
file is missing, and the plan's text and path when the file exists. The tests cannot prove that a
later version keeps those shapes.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from hooktest import run_tool_hook

HOOK = "block-exit-without-plan.py"


def write_transcript(tmp_path: Path, *plans: Path) -> Path:
    """Write a transcript that enters plan mode once for each plan path."""
    rows = [{"type": "user", "message": {"content": 'quoted: {"planFilePath": "/nowhere/quoted.md"}'}}]
    for plan in plans:
        rows.append({"type": "attachment", "attachment": {"type": "plan_mode", "planFilePath": str(plan)}})
    rows.append({"type": "assistant", "message": {"content": []}})

    path = tmp_path / "session.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows) + "not json, planFilePath\n")
    return path


def run(tool_input: dict, transcript: Path | None = None, mode: str | None = "plan") -> str | None:
    return run_tool_hook(HOOK, "ExitPlanMode", tool_input, permission_mode=mode, transcript=transcript)


def test_exit_is_denied_when_the_plan_write_failed(tmp_path: Path) -> None:
    """Catches an empty plan reaching the user for approval after a refused write."""
    plan = tmp_path / "plan.md"
    reason = run({}, write_transcript(tmp_path, plan))
    assert reason is not None
    assert str(plan) in reason


def test_exit_is_denied_when_the_plan_file_is_blank(tmp_path: Path) -> None:
    plan = tmp_path / "plan.md"
    plan.write_text(" \n")
    assert run({"plan": " \n", "planFilePath": str(plan)}) is not None


def test_exit_passes_with_a_plan() -> None:
    assert run({"plan": "# Plan\n", "planFilePath": "/plans/plan.md"}) is None


def test_exit_passes_when_the_payload_omits_a_plan_that_is_on_disk(tmp_path: Path) -> None:
    """Catches a deny loop on a Claude Code version that does not copy the plan into tool_input."""
    plan = tmp_path / "plan.md"
    plan.write_text("# Plan\n")
    assert run({}, write_transcript(tmp_path, plan)) is None


def test_the_latest_plan_path_wins(tmp_path: Path) -> None:
    old, new = tmp_path / "old.md", tmp_path / "new.md"
    old.write_text("# Old plan\n")
    reason = run({}, write_transcript(tmp_path, old, new))
    assert reason is not None
    assert str(new) in reason


def test_exit_passes_when_no_plan_path_is_known(tmp_path: Path) -> None:
    assert run({}) is None
    assert run({}, tmp_path / "missing.jsonl") is None
    assert run({}, write_transcript(tmp_path)) is None


@pytest.mark.parametrize("mode", [None, "default", "auto"])
def test_other_modes_pass(tmp_path: Path, mode: str | None) -> None:
    assert run({}, write_transcript(tmp_path, tmp_path / "plan.md"), mode=mode) is None


def test_the_plugin_wires_the_guard_to_exit_plan_mode() -> None:
    config = json.loads((Path(__file__).parent / "hooks.json").read_text())
    matchers = [
        group["matcher"]
        for group in config["hooks"]["PreToolUse"]
        if any(h["command"].endswith("/hooks/" + HOOK) for h in group["hooks"])
    ]
    assert any(re.fullmatch(m, "ExitPlanMode") for m in matchers)
