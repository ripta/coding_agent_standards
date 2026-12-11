"""Tests for name-guardian.sh. Run: uv run --with pytest pytest claude/hooks"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).parent / "name-guardian.sh"
SESSION = "abc123"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point HOME at an empty directory, so the hook never reads the real guardian records."""
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def record_start(home: Path, domain: str, session: str = SESSION) -> None:
    """Write the record guardian_hooks.py start leaves for a session that ran Starting."""
    record = home / ".local" / "state" / "coding_agent_standards" / "guardians" / "by-session" / session
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(domain + "\n")


def hook_output(prompt: str, title: str | None) -> dict:
    payload: dict = {"hook_event_name": "UserPromptSubmit", "session_id": SESSION, "prompt": prompt}
    if title is not None:
        payload["session_title"] = title

    result = subprocess.run([HOOK], input=json.dumps(payload), capture_output=True, text=True, check=True)
    if not result.stdout.strip():
        return {}

    out = json.loads(result.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "UserPromptSubmit"
    return out


def run(prompt: str, title: str | None = None) -> str | None:
    """Return the session title the hook sets, or None when it leaves the session alone."""
    return hook_output(prompt, title).get("sessionTitle")


def start_context(prompt: str, title: str | None) -> str:
    """Return the context the hook adds, or an empty string when it adds none."""
    return hook_output(prompt, title).get("additionalContext", "")


@pytest.mark.parametrize(
    ("prompt", "title"),
    [
        ("/guardian cas", "cas_guardian"),
        ("/coding-standards:guardian cas", "cas_guardian"),
        ("/coding-standards:guardian cas ~/projects/coding_agent_standards", "cas_guardian"),
        ("  /guardian team-notes.v2 claude/", "team-notes.v2_guardian"),
    ],
)
def test_a_domain_name_names_the_session(prompt: str, title: str) -> None:
    assert run(prompt) == title


def test_an_existing_title_is_replaced() -> None:
    assert run("/guardian cas", title="coding-agent-standards-3d") == "cas_guardian"


def test_a_matching_title_is_left_alone() -> None:
    assert run("/guardian cas", title="cas_guardian") is None


@pytest.mark.parametrize(
    "prompt",
    [
        "/guardian",
        "/coding-standards:guardian ",
        "/guardian ~/projects/coding_agent_standards",
        "/guardian /Users/me/projects/x",
        "/guardians cas",
        "/other:guardian cas",
        "please act as /guardian cas",
        "fix the guardian docs",
    ],
)
def test_other_prompts_are_ignored(prompt: str) -> None:
    assert run(prompt) is None


def test_a_renamed_guardian_that_never_started_is_told_to_start(home: Path) -> None:
    """Catches a session renamed to <name>_guardian that takes requests without running Starting."""
    context = start_context("Another Claude session sent a message: fix snips.py", "cas_guardian")

    assert "/coding-standards:guardian cas" in context
    assert "Starting" in context


def test_a_started_guardian_is_left_alone(home: Path) -> None:
    record_start(home, "cas")
    assert start_context("fix snips.py", "cas_guardian") == ""


def test_a_record_for_another_domain_does_not_count(home: Path) -> None:
    """Catches a session renamed from one guardian to another that keeps the old domain's start."""
    record_start(home, "cas")
    assert "/coding-standards:guardian notes" in start_context("fix the index", "notes_guardian")


def test_another_session_record_does_not_count(home: Path) -> None:
    record_start(home, "cas", session="other-session")
    assert "/coding-standards:guardian cas" in start_context("fix snips.py", "cas_guardian")


@pytest.mark.parametrize("title", [None, "coding-agent-standards-3d", "cas_guardian_old", "_guardian"])
def test_a_session_without_a_guardian_title_gets_no_context(home: Path, title: str | None) -> None:
    assert start_context("fix snips.py", title) == ""


def test_a_guardian_command_with_a_name_only_names_the_session(home: Path) -> None:
    """The command runs Starting itself, so the hook adds no second instruction."""
    out = hook_output("/guardian cas", "coding-agent-standards-3d")
    assert out == {"hookEventName": "UserPromptSubmit", "sessionTitle": "cas_guardian"}
