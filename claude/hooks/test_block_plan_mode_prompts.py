"""Tests for block-plan-mode-prompts.py. Run: uv run --with pytest pytest claude/hooks

The denied commands are the shapes that stopped plan-mode sessions for a permission prompt, as
recorded in their transcripts. The allowed ones are shapes those sessions ran in plan mode without
one. The tests cannot prove that plan mode's own read-only check agrees on any new shape.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from hooktest import run_tool_hook

HOOK = "block-plan-mode-prompts.py"


def run(command: str, mode: str | None = "plan") -> str | None:
    return run_tool_hook(HOOK, "Bash", {"command": command}, permission_mode=mode)


@pytest.mark.parametrize(
    ("command", "what"),
    [
        ("P=/opt/plugin; python3 $P/scripts/proposals.py locate --start /repo", "assigns a variable"),
        ("cd /repo; git status --short; P=/opt/plugin; awk '/x/' $P/SKILL.md", "assigns a variable"),
        ("export D=/repo/docs", "assigns a variable"),
        ("ls $HOME", "expands a variable"),
        ('grep -n "${PATTERN}" file.py', "expands a variable"),
        ("f=$(ls /repo/docs/*.md)", "assigns a variable"),
        ("cat $(ls /repo/docs/*.md)", "substitutes a command"),
        ("cat `ls /repo/docs/*.md`", "substitutes a command"),
        ("sed -n \"10,$((10+14))p\" file.py", "expands a variable"),
        ('for r in a b; do echo "== $r"; done', "expands a variable"),
        ("for f in a.py b.py; do wc -l a.py; done", "loops"),
        ("while read l; do echo x; done", "loops"),
        ("show(){ awk 'NR>=1' x; }; show", "defines a function"),
    ],
)
def test_commands_plan_mode_cannot_approve_are_denied(command: str, what: str) -> None:
    reason = run(command)
    assert reason is not None
    assert what in reason


@pytest.mark.parametrize(
    "command",
    [
        "git -C /repo status --short",
        "python3 /opt/plugin/scripts/proposals.py row --proposals-dir /repo/docs X-1 M2",
        "grep -rln 'needle' /repo/test 2>/dev/null | head",
        "cat /repo/queue.md; ls /repo/docs | head -100",
        "awk '{print $1}' /repo/file.txt",
        "grep -nE 'a=b|$x' /repo/file.py",
        "git log --format=%s -5",
        "git -c core.pager=cat log -1",
        'grep -n "def x\\|$" /repo/file.py',
    ],
)
def test_literal_read_only_commands_pass(command: str) -> None:
    assert run(command) is None


@pytest.mark.parametrize("mode", [None, "default", "auto", "acceptEdits", "bypassPermissions"])
def test_other_modes_pass(mode: str | None) -> None:
    assert run("P=/opt/plugin; ls $P", mode=mode) is None


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("mcp__cg__cg_run", {"command": ["git", "status"]}),
        ("mcp__cg__cg_run_many", {"runs": [{"command": ["git", "status"]}]}),
        ("mcp__cg__cg_stats", {"command": ["make", "test"]}),
        ("mcp__cg__cg_info", {}),
    ],
)
def test_cg_calls_are_denied_in_plan_mode(tool: str, tool_input: dict) -> None:
    reason = run_tool_hook(HOOK, tool, tool_input, permission_mode="plan")
    assert reason is not None
    assert "allow rule" in reason

    assert run_tool_hook(HOOK, tool, tool_input, permission_mode="auto") is None


def test_the_plugin_wires_the_guard_to_every_cg_tool() -> None:
    """Catches the guard wired to cg_run alone. A plan-mode session then stops on cg_stats or cg_info."""
    config = json.loads((Path(__file__).parent / "hooks.json").read_text())
    matchers = [
        group["matcher"]
        for group in config["hooks"]["PreToolUse"]
        if any(h["command"].endswith("/hooks/" + HOOK) for h in group["hooks"])
    ]

    for tool in ("Bash", "mcp__cg__cg_run", "mcp__cg__cg_stats", "mcp__cg__cg_info", "mcp__cg__cg_wait"):
        assert any(re.fullmatch(m, tool) for m in matchers), f"{tool} is not matched by {matchers}"


def test_other_tools_pass() -> None:
    assert run_tool_hook(HOOK, "Read", {"file_path": "/repo/$X"}, permission_mode="plan") is None


def test_malformed_command_passes_to_the_normal_check() -> None:
    assert run_tool_hook(HOOK, "Bash", {"command": ["ls", "$X"]}, permission_mode="plan") is None
