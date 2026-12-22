"""Tests for coordination-session-end.sh. Run: uv run --with pytest pytest claude/hooks

SessionEnd allows about 1.5 seconds. The contract is that the hook returns in that time even while
another process holds the effort's lock, and that the leave still lands once the lock frees.
"""

from __future__ import annotations

import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

HOOK = Path(__file__).parent / "coordination-session-end.sh"
SCRIPT = Path(__file__).parent.parent / "scripts" / "coordination.py"
COORD = "c0000000-0000-4000-8000-000000000001"
ALPHA = "a0000000-0000-4000-8000-000000000002"
BUDGET = 1.5


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def script(home: Path, *args: str) -> dict:
    result = subprocess.run(
        [sys.executable, SCRIPT, *args], capture_output=True, text=True, env=dict(os.environ, HOME=str(home))
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def state_root(home: Path) -> Path:
    return home / ".local" / "state" / "coding_agent_standards"


def end_session(home: Path, session_id: str) -> float:
    """Run the hook in its own process group, kill that group as a host may, and return its time."""
    payload = json.dumps({"hook_event_name": "SessionEnd", "session_id": session_id, "reason": "other"})
    started = time.monotonic()
    proc = subprocess.Popen(
        [HOOK], stdin=subprocess.PIPE, text=True, env=dict(os.environ, HOME=str(home)), start_new_session=True
    )
    proc.communicate(payload)
    elapsed = time.monotonic() - started
    assert proc.returncode == 0

    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    return elapsed


def wait_until(check) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.05)
    raise AssertionError("never happened")


def status(home: Path, scope: str) -> str:
    rows = script(home, "state", "inc")["roster"]
    return next(row["status"] for row in rows if row["scope_name"] == scope)


def start_effort(home: Path) -> Path:
    script(home, "open", "inc", "--session-id", COORD)
    script(home, "join", "inc", "--role", "participant", "prod", "raw-scope", "--session-id", ALPHA)
    return state_root(home) / "coordination" / "inc" / "1"


def test_a_participants_leave_is_written_with_no_user_hook_installed(home: Path) -> None:
    start_effort(home)

    end_session(home, ALPHA)

    wait_until(lambda: status(home, "prod") == "left")
    wait_until(lambda: not (state_root(home) / "coordination" / "_by-session" / ALPHA).exists())


def test_the_hook_returns_within_the_budget_while_the_lock_is_held(home: Path) -> None:
    generation = start_effort(home)

    fd = os.open(generation / "lock", os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        elapsed = end_session(home, ALPHA)
        assert elapsed < BUDGET
        assert status(home, "prod") == "active"
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    wait_until(lambda: status(home, "prod") == "left")


def test_the_stop_hooks_run_detached_with_their_log_in_the_generation(home: Path) -> None:
    generation = start_effort(home)
    hooks = home / ".config" / "coding_agent_standards" / "coordination-hooks" / "stop"
    hooks.mkdir(parents=True)
    hook = hooks / "10-record"
    hook.write_text(f"#!/bin/sh\ncat > {home}/stop.json\n")
    hook.chmod(0o755)

    end_session(home, ALPHA)

    wait_until(lambda: (home / "stop.json").exists() and (home / "stop.json").read_text())
    assert json.loads((home / "stop.json").read_text())["role"] == "participant"
    assert list(generation.glob("stop-*.log"))


def test_a_session_with_no_record_exits_before_starting_python(home: Path) -> None:
    """A fake python3 first on PATH proves the hook never starts one for an unrecorded session."""
    start_effort(home)
    bin_dir = home / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "python3"
    fake.write_text(f"#!/bin/sh\ntouch {home}/python-started\n")
    fake.chmod(0o755)

    payload = json.dumps({"hook_event_name": "SessionEnd", "session_id": "no-such-session"})
    env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}")
    result = subprocess.run([HOOK], input=payload, capture_output=True, text=True, env=env)

    assert result.returncode == 0
    assert not (home / "python-started").exists()


@pytest.mark.parametrize("session_id", ["", "../escape", "a b"])
def test_an_unsafe_session_id_does_nothing(home: Path, session_id: str) -> None:
    start_effort(home)

    assert end_session(home, session_id) < BUDGET

    assert status(home, "prod") == "active"


def test_the_guardians_record_is_not_this_hooks(home: Path) -> None:
    start_effort(home)
    record = state_root(home) / "guardians" / "by-session" / "guardian-session"
    record.parent.mkdir(parents=True)
    record.write_text("cas\n")

    end_session(home, "guardian-session")

    assert record.read_text() == "cas\n"


def test_hooks_json_wires_both_session_end_hooks_with_no_timeout() -> None:
    config = json.loads((Path(__file__).parent / "hooks.json").read_text())
    hooks = [hook for group in config["hooks"]["SessionEnd"] for hook in group["hooks"]]
    commands = [hook["command"] for hook in hooks]

    assert any(command.endswith("/hooks/guardian-session-end.sh") for command in commands)
    assert any(command.endswith("/hooks/coordination-session-end.sh") for command in commands)
    assert all("timeout" not in hook for hook in hooks)
