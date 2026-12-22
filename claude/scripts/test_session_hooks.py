"""Tests for session_hooks.py. Run: uv run --with pytest pytest claude/scripts

The runner serves two protocols, and the contract is that neither sees the other's hooks. Each test
points HOME at a temporary directory, so no real hook runs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import session_hooks  # noqa: E402

SCRIPT = Path(__file__).parent / "session_hooks.py"
GUARDIAN_END = Path(__file__).parent.parent / "hooks" / "guardian-session-end.sh"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def add_hook(home: Path, protocol: str, event: str, name: str, body: str, executable: bool = True) -> Path:
    directory = home / ".config" / "coding_agent_standards" / f"{protocol}-hooks" / event
    directory.mkdir(parents=True, exist_ok=True)
    hook = directory / name
    hook.write_text(f"#!/bin/sh\n{body}\n")
    if executable:
        hook.chmod(0o755)
    return hook


def wait_for(path: Path) -> str:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if path.exists() and path.read_text():
            return path.read_text()
        time.sleep(0.05)
    raise AssertionError(f"{path} never appeared")


def test_help_exits_zero() -> None:
    result = subprocess.run([sys.executable, SCRIPT, "--help"], capture_output=True, text=True)

    assert result.returncode == 0
    assert "PROTOCOL" in result.stdout


@pytest.mark.parametrize("protocol", ["guardians", "coordinator", "", "Guardian"])
def test_only_the_two_protocols_are_accepted(protocol: str) -> None:
    with pytest.raises(ValueError):
        session_hooks.hooks_dir(protocol, "start")

    with pytest.raises(ValueError):
        session_hooks.run_hooks(protocol, "start", {})

    result = subprocess.run(
        [sys.executable, SCRIPT, "run", protocol, "start"], input="{}", capture_output=True, text=True
    )
    assert result.returncode == 1


def test_each_protocol_reads_only_its_own_directory(home: Path) -> None:
    add_hook(home, "guardian", "start", "10-guardian", "echo guardian")
    add_hook(home, "coordination", "start", "10-coordination", "echo coordination")

    guardian = session_hooks.run_hooks("guardian", "start", {"event": "start"})
    coordination = session_hooks.run_hooks("coordination", "start", {"event": "start"})

    assert [item["stdout"].strip() for item in guardian] == ["guardian"]
    assert [item["stdout"].strip() for item in coordination] == ["coordination"]


def test_hooks_run_in_name_order_and_skip_dotfiles_and_non_executables(home: Path) -> None:
    add_hook(home, "coordination", "stop", "20-second", "echo second")
    add_hook(home, "coordination", "stop", "10-first", "echo first")
    add_hook(home, "coordination", "stop", ".hidden", "echo hidden")
    add_hook(home, "coordination", "stop", "30-off", "echo off", executable=False)

    results = session_hooks.run_hooks("coordination", "stop", {})

    assert [item["stdout"].strip() for item in results] == ["first", "second"]


def test_a_hook_gets_the_payload_and_a_failing_one_does_not_stop_the_rest(home: Path) -> None:
    add_hook(home, "coordination", "start", "10-fails", "echo broken >&2; exit 3")
    add_hook(home, "coordination", "start", "20-echo", "cat")

    failed, echoed = session_hooks.run_hooks("coordination", "start", {"event": "start", "role": "fixer"})

    assert (failed["status"], failed["stderr"].strip()) == (3, "broken")
    assert json.loads(echoed["stdout"]) == {"event": "start", "role": "fixer"}


def test_the_command_line_runs_hooks_with_the_payload_on_stdin(home: Path) -> None:
    add_hook(home, "coordination", "start", "10-echo", "cat")

    result = subprocess.run(
        [sys.executable, SCRIPT, "run", "coordination", "start"],
        input=json.dumps({"effort": "x"}),
        capture_output=True,
        text=True,
        env=dict(os.environ, HOME=str(home)),
    )

    assert result.returncode == 0
    [item] = json.loads(result.stdout)
    assert json.loads(item["stdout"]) == {"effort": "x"}


def test_detach_returns_before_the_command_ends_and_starts_a_new_session(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "run.log"
    code = "import os; print(os.getsid(0) == os.getpid())"

    session_hooks.detach([sys.executable, "-c", code], log)

    assert wait_for(log).strip() == "True"
    assert oct(log.stat().st_mode & 0o777) == "0o600"


def test_an_old_format_guardian_record_still_runs_the_stop_hooks(home: Path) -> None:
    """The guardian's SessionEnd path reads `guardians/by-session/<id>` as it always did.

    The record is the domain name on one line, the format written before the shared runner existed.
    The stop hook records its payload, which proves the hook ran with the guardian's payload.
    """
    session_id = "0f9e8d7c-1234-4abc-9def-000000000001"
    state = home / ".local" / "state" / "coding_agent_standards" / "guardians"
    (state / "by-session").mkdir(parents=True)
    (state / "by-session" / session_id).write_text("cas\n")
    (state / "cas").mkdir()
    (state / "cas" / "domain.json").write_text(json.dumps({"entries": [{"checkout": "/work/cas"}]}))

    out = home / "stop-payload.json"
    add_hook(home, "guardian", "stop", "10-record", f"cat > {out}")
    add_hook(home, "coordination", "stop", "10-never", f"echo wrong > {home}/wrong")

    payload = json.dumps({"hook_event_name": "SessionEnd", "session_id": session_id})
    result = subprocess.run(
        [GUARDIAN_END], input=payload, capture_output=True, text=True, env=dict(os.environ, HOME=str(home))
    )

    assert result.returncode == 0
    assert json.loads(wait_for(out))["event"] == "stop"
    assert json.loads(out.read_text())["domain_name"] == "cas"
    assert not (home / "wrong").exists()


def test_guardian_hooks_still_exports_the_names_it_always_did(home: Path) -> None:
    import guardian_hooks

    assert guardian_hooks.HOOK_TIMEOUT == session_hooks.HOOK_TIMEOUT
    assert guardian_hooks.hooks_dir("stop") == session_hooks.hooks_dir("guardian", "stop")
    assert guardian_hooks.hooks_dir("stop").parent.name == "guardian-hooks"
