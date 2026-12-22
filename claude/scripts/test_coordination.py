"""Tests for coordination.py. Run: uv run --with pytest pytest claude/scripts

Each test runs the script as a subprocess with HOME pointed at a temporary directory, since the
commands and hooks call it that way. A few tests call its functions in process, where the contract
is a refusal the command line cannot reach, such as an append from a fork. Expected values are
written out here, and none is derived from the script.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import coordination  # noqa: E402

SCRIPT = Path(__file__).parent / "coordination.py"
COORD = "c0000000-0000-4000-8000-000000000001"
ALPHA = "a0000000-0000-4000-8000-000000000002"
BETA = "b0000000-0000-4000-8000-000000000003"
FORK = "f0000000-0000-4000-8000-000000000004"
ARN = "arn:aws:iam::123456789012:role/prod-ops"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    return tmp_path


def run(home: Path, *args: str, session: str | None = None) -> subprocess.CompletedProcess:
    argv = [sys.executable, SCRIPT, *args]
    if session:
        argv += ["--session-id", session]
    return subprocess.run(argv, capture_output=True, text=True, env=dict(os.environ, HOME=str(home)))


def ok(result: subprocess.CompletedProcess) -> Any:
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def state_dir(home: Path) -> Path:
    return home / ".local" / "state" / "coding_agent_standards" / "coordination"


def gen_dir(home: Path, effort: str = "inc", number: int = 1) -> Path:
    return state_dir(home) / effort / str(number)


def events(home: Path, effort: str = "inc", number: int = 1) -> list[dict]:
    found = []
    for path in gen_dir(home, effort, number).glob("*.jsonl"):
        found += [json.loads(line) for line in path.read_text().splitlines()]
    return sorted(found, key=lambda e: e["seq"])


def open_effort(home: Path, effort: str = "inc") -> Any:
    return ok(run(home, "open", effort, session=COORD))


def join(home: Path, role: str, name: str, raw: str, session: str, *flags: str) -> subprocess.CompletedProcess:
    return run(home, "join", "inc", "--role", role, name, raw, *flags, session=session)


def roster(home: Path, effort: str = "inc") -> dict[str, dict]:
    return {row["scope_name"]: row for row in ok(run(home, "state", effort))["roster"]}


def add_hook(home: Path, event: str, body: str) -> None:
    directory = home / ".config" / "coding_agent_standards" / "coordination-hooks" / event
    directory.mkdir(parents=True, exist_ok=True)
    hook = directory / "10-record"
    hook.write_text(f"#!/bin/sh\n{body}\n")
    hook.chmod(0o755)


def test_help_names_every_subcommand() -> None:
    result = subprocess.run([sys.executable, SCRIPT, "--help"], capture_output=True, text=True)

    assert result.returncode == 0
    for command in ("open", "join", "row", "state", "gone", "end"):
        assert command in result.stdout


def test_open_makes_a_private_generation_and_records_the_session(home: Path) -> None:
    result = open_effort(home)

    assert (result["generation"], result["claim"], result["session_name"]) == (1, 1, "inc_coordinator")
    assert result["existing"] is False

    generation = gen_dir(home)
    assert oct(generation.stat().st_mode & 0o777) == "0o700"
    assert oct(generation.parent.stat().st_mode & 0o777) == "0o700"
    assert json.loads((generation / "format.json").read_text()) == {"major": 1, "minor": 0}
    assert oct((generation / "lock").stat().st_mode & 0o777) == "0o600"
    assert oct((generation / "1.jsonl").stat().st_mode & 0o777) == "0o600"

    [claim] = events(home)
    assert (claim["kind"], claim["role"], claim["session_id"]) == ("claim", "coordinator", COORD)
    assert claim["time"].endswith("+00:00")

    record = state_dir(home) / "_by-session" / COORD
    assert json.loads(record.read_text())["session_name"] == "inc_coordinator"
    assert not (home / ".local" / "state" / "coding_agent_standards" / "guardians").exists()


def test_open_by_the_same_session_again_changes_nothing(home: Path) -> None:
    open_effort(home)

    again = open_effort(home)

    assert (again["claim"], again["existing"]) == (1, True)
    assert len(events(home)) == 1


def test_a_second_coordinator_needs_a_reclaim(home: Path) -> None:
    open_effort(home)

    refused = run(home, "open", "inc", session=FORK)
    assert refused.returncode == 3
    assert "--reclaim" in refused.stderr

    reclaimed = ok(run(home, "open", "inc", "--reclaim", session=FORK))
    assert (reclaimed["claim"], reclaimed["reclaimed"]) == (2, True)
    assert ok(run(home, "state", "inc"))["coordinator"]["claim"] == 2


def test_join_on_an_effort_that_is_not_open_says_to_start_it(home: Path) -> None:
    result = join(home, "participant", "prod", ARN, ALPHA)

    assert result.returncode == 2
    assert "start it with /coordinate" in result.stderr
    assert not (state_dir(home) / "inc").exists()


def test_join_registers_a_participant_and_a_fixer(home: Path, tmp_path: Path) -> None:
    open_effort(home)

    participant = ok(join(home, "participant", "prod", ARN, ALPHA))
    fixer = ok(join(home, "fixer", "api", "/work/api", BETA))

    assert participant["session_name"] == "inc_prod_participant"
    assert fixer["session_name"] == "inc_api_fixer"
    rows = roster(home)
    assert (rows["prod"]["role"], rows["prod"]["status"], rows["prod"]["claim"]) == ("participant", "active", 2)
    assert (rows["api"]["role"], rows["api"]["raw_scope"]) == ("fixer", "/work/api")


def test_row_prints_the_raw_scope_the_state_roster_also_carries(home: Path) -> None:
    open_effort(home)
    join(home, "participant", "prod", ARN, ALPHA)

    row = ok(run(home, "row", "inc", "prod"))

    assert (row["raw_scope"], row["role"], row["session_name"]) == (ARN, "participant", "inc_prod_participant")
    assert run(home, "row", "inc", "nope").returncode == 3
    assert run(home, "row", "other", "prod").returncode == 2


def test_the_raw_scope_never_reaches_a_path_or_a_session_name(home: Path) -> None:
    open_effort(home)
    result = ok(join(home, "participant", "prod", ARN, ALPHA))

    assert ARN not in result["session_name"]
    leaks = [p for p in home.rglob("*") if "arn:aws" in p.name or "123456789012" in str(p.relative_to(home))]
    assert leaks == []
    assert ARN in (gen_dir(home) / "2.jsonl").read_text()


@pytest.mark.parametrize("name", ["_x", "a_b", "-a", "a b", "a/b", "..", ""])
def test_names_outside_the_alphabet_are_refused(home: Path, name: str) -> None:
    assert run(home, "open", name, session=COORD).returncode == 1

    open_effort(home)
    assert join(home, "participant", name, ARN, ALPHA).returncode == 1


def test_a_fixer_scope_must_be_an_absolute_path(home: Path) -> None:
    open_effort(home)

    result = join(home, "fixer", "api", "work/api", BETA)

    assert result.returncode == 1
    assert "absolute" in result.stderr


def test_registration_refuses_a_duplicate_name_and_a_duplicate_raw_scope(home: Path) -> None:
    open_effort(home)
    ok(join(home, "participant", "prod", ARN, ALPHA))

    same_name = join(home, "participant", "prod", "other-arn", BETA)
    same_raw = join(home, "participant", "stage", ARN, BETA)
    fixer_same_name = join(home, "fixer", "prod", "/work/x", BETA)

    assert same_name.returncode == 3 and "held" in same_name.stderr
    assert same_raw.returncode == 3 and "raw scope" in same_raw.stderr
    assert fixer_same_name.returncode == 3
    assert list(roster(home)) == ["prod"]


def test_repo_paths_overlap_among_participants_but_not_for_fixers(home: Path) -> None:
    open_effort(home)
    ok(join(home, "participant", "mono", "/work/mono", ALPHA))

    inside = join(home, "participant", "web", "/work/mono/web", BETA)
    sibling = ok(join(home, "participant", "other", "/work/monolith", BETA))
    fixer = ok(join(home, "fixer", "fix-a", "/work/mono", BETA))
    second_fixer = ok(join(home, "fixer", "fix-b", "/work/mono", FORK))

    assert inside.returncode == 3 and "overlaps" in inside.stderr
    assert sibling["claim"] and fixer["claim"] and second_fixer["claim"]


def test_two_concurrent_registrations_of_one_scope_admit_exactly_one(home: Path) -> None:
    open_effort(home)
    env = dict(os.environ, HOME=str(home))

    procs = [
        subprocess.Popen(
            [sys.executable, SCRIPT, "join", "inc", "--role", "participant", f"s{n}", ARN, "--session-id", f"s-{n}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        for n in range(6)
    ]
    codes = sorted(p.wait() for p in procs)
    for p in procs:
        p.stdout.close()
        p.stderr.close()

    assert codes == [0, 3, 3, 3, 3, 3]


def test_concurrent_appends_get_unique_sequence_numbers(home: Path) -> None:
    open_effort(home)
    env = dict(os.environ, HOME=str(home))

    procs = [
        subprocess.Popen(
            [sys.executable, SCRIPT, "join", "inc", "--role", "participant", f"s{n}", f"raw-{n}", "--session-id", f"s-{n}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        for n in range(8)
    ]
    assert [p.wait() for p in procs] == [0] * 8
    for p in procs:
        p.stdout.close()
        p.stderr.close()

    seqs = [e["seq"] for e in events(home)]
    assert seqs == list(range(1, 10))
    assert len(roster(home)) == 8


def test_a_reclaim_keeps_the_role_and_raw_scope_and_needs_the_flag(home: Path) -> None:
    open_effort(home)
    ok(join(home, "participant", "prod", ARN, ALPHA))

    plain = join(home, "participant", "prod", ARN, FORK)
    wrong_scope = join(home, "participant", "prod", "elsewhere", FORK, "--reclaim")
    wrong_role = join(home, "fixer", "prod", "/work/x", FORK, "--reclaim")
    reclaimed = ok(join(home, "participant", "prod", ARN, FORK, "--reclaim"))

    assert plain.returncode == 3 and "--reclaim" in plain.stderr
    assert wrong_scope.returncode == 3
    assert wrong_role.returncode == 3
    assert reclaimed["reclaimed"] is True
    assert roster(home)["prod"]["claim"] == reclaimed["claim"]


def test_the_same_session_registering_again_gets_its_claim_back(home: Path) -> None:
    open_effort(home)
    first = ok(join(home, "participant", "prod", ARN, ALPHA))

    again = ok(join(home, "participant", "prod", ARN, ALPHA))

    assert (again["claim"], again["existing"]) == (first["claim"], True)
    assert len(events(home)) == 2


def test_a_late_leave_for_an_older_claim_leaves_a_reclaim_alive(home: Path) -> None:
    open_effort(home)
    first = ok(join(home, "participant", "prod", ARN, ALPHA))
    ok(join(home, "participant", "prod", ARN, FORK, "--reclaim"))
    path = gen_dir(home)

    coordination.append(path, first["claim"], "leave", ALPHA)

    assert roster(home)["prod"]["status"] == "active"


def test_a_leave_ends_the_claim_it_names(home: Path) -> None:
    open_effort(home)
    claim = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]

    coordination.append(gen_dir(home), claim, "leave", ALPHA)

    assert roster(home)["prod"]["status"] == "left"


def test_a_fork_cannot_append_to_the_file_of_a_claim_it_did_not_make(home: Path) -> None:
    open_effort(home)
    claim = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]

    with pytest.raises(coordination.Refused):
        coordination.append(gen_dir(home), claim, "leave", FORK)

    assert [e["kind"] for e in events(home)] == ["claim", "claim"]


def test_a_forged_leave_in_another_claims_file_is_ignored(home: Path) -> None:
    open_effort(home)
    claim = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]
    ok(join(home, "participant", "stage", "other", BETA))

    forged = {"seq": 99, "kind": "leave", "time": "2026-12-21T00:00:00+00:00", "session_id": BETA, "claim": claim}
    with open(gen_dir(home) / "3.jsonl", "a") as out:
        out.write(json.dumps(forged) + "\n")

    assert roster(home)["prod"]["status"] == "active"


def test_gone_is_written_by_the_current_coordinator_for_a_named_claim(home: Path) -> None:
    open_effort(home)
    claim = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]

    refused = run(home, "gone", "inc", "--claim", str(claim), session=ALPHA)
    done = ok(run(home, "gone", "inc", "--claim", str(claim), session=COORD))
    again = ok(run(home, "gone", "inc", "--claim", str(claim), session=COORD))

    assert refused.returncode == 3
    assert done["recorded"] is True
    assert again["recorded"] is False
    assert roster(home)["prod"]["status"] == "gone"
    assert [e["kind"] for e in events(home)] == ["claim", "claim", "gone"]
    gone = events(home)[-1]
    assert gone["claim"] == claim
    assert "gone" in (gen_dir(home) / "1.jsonl").read_text()


def test_a_gone_that_names_an_older_claim_leaves_a_reclaim_alive(home: Path) -> None:
    open_effort(home)
    first = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]
    ok(join(home, "participant", "prod", ARN, FORK, "--reclaim"))

    ok(run(home, "gone", "inc", "--claim", str(first), session=COORD))

    assert roster(home)["prod"]["status"] == "active"


def test_a_superseded_coordinator_claim_cannot_write_gone(home: Path) -> None:
    open_effort(home)
    claim = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]
    ok(run(home, "open", "inc", "--reclaim", session=FORK))

    old = run(home, "gone", "inc", "--claim", str(claim), session=COORD)
    new = ok(run(home, "gone", "inc", "--claim", str(claim), session=FORK))

    assert old.returncode == 3
    assert new["recorded"] is True


def test_end_writes_the_leave_runs_the_stop_hooks_and_drops_the_record(home: Path) -> None:
    open_effort(home)
    claim = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]
    add_hook(home, "stop", f"cat > {home}/stop.json")

    result = ok(run(home, "end", session=ALPHA))

    assert (result["left"], result["hooks"][0]["status"]) == (True, 0)
    assert roster(home)["prod"]["status"] == "left"
    assert [e["kind"] for e in events(home)][-1] == "leave"
    payload = json.loads((home / "stop.json").read_text())
    assert payload == {
        "event": "stop",
        "role": "participant",
        "effort": "inc",
        "session_name": "inc_prod_participant",
        "scope_name": "prod",
        "raw_scope": ARN,
    }
    assert claim == events(home)[-1]["claim"]
    assert not (state_dir(home) / "_by-session" / ALPHA).exists()


def test_a_coordinators_end_writes_no_event_but_runs_its_stop_hooks(home: Path) -> None:
    open_effort(home)
    add_hook(home, "stop", f"cat > {home}/stop.json")

    result = ok(run(home, "end", session=COORD))

    assert result["left"] is False
    assert [e["kind"] for e in events(home)] == ["claim"]
    assert json.loads((home / "stop.json").read_text()) == {
        "event": "stop",
        "role": "coordinator",
        "effort": "inc",
        "session_name": "inc_coordinator",
    }


def test_end_for_a_session_with_no_record_does_nothing(home: Path) -> None:
    open_effort(home)

    assert ok(run(home, "end", session=FORK)) == {"recorded": False}
    assert [e["kind"] for e in events(home)] == ["claim"]


def test_end_never_reads_a_guardians_record(home: Path) -> None:
    open_effort(home)
    record = home / ".local" / "state" / "coding_agent_standards" / "guardians" / "by-session" / FORK
    record.parent.mkdir(parents=True)
    record.write_text("cas\n")

    assert ok(run(home, "end", session=FORK)) == {"recorded": False}
    assert record.read_text() == "cas\n"


def test_end_detach_returns_while_the_lock_is_held_and_writes_the_leave_later(home: Path) -> None:
    open_effort(home)
    ok(join(home, "participant", "prod", ARN, ALPHA))

    fd = os.open(gen_dir(home) / "lock", os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        started = time.monotonic()
        result = ok(run(home, "end", "--detach", session=ALPHA))
        elapsed = time.monotonic() - started

        assert result["detached"] is True
        assert elapsed < 1.5
        assert [e["kind"] for e in events(home)] == ["claim", "claim"]
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and roster(home)["prod"]["status"] != "left":
        time.sleep(0.05)

    assert roster(home)["prod"]["status"] == "left"
    log = gen_dir(home) / f"stop-{result['log'].rsplit('-', 1)[1].split('.')[0]}.log"
    assert log.exists()
    assert oct(log.stat().st_mode & 0o777) == "0o600"


def test_the_lock_wait_has_a_deadline(home: Path) -> None:
    open_effort(home)

    fd = os.open(gen_dir(home) / "lock", os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        with pytest.raises(coordination.Unavailable, match="timed out"):
            with coordination.locked(gen_dir(home), deadline=0.2):
                pass
    finally:
        os.close(fd)


def test_start_hooks_get_the_role_effort_name_and_raw_scope(home: Path) -> None:
    add_hook(home, "start", f"cat >> {home}/starts.jsonl; echo >> {home}/starts.jsonl")

    open_effort(home)
    join(home, "participant", "prod", ARN, ALPHA)

    lines = [json.loads(line) for line in (home / "starts.jsonl").read_text().splitlines() if line]
    assert lines == [
        {"event": "start", "role": "coordinator", "effort": "inc", "session_name": "inc_coordinator"},
        {
            "event": "start",
            "role": "participant",
            "effort": "inc",
            "session_name": "inc_prod_participant",
            "scope_name": "prod",
            "raw_scope": ARN,
        },
    ]


def test_an_append_after_a_crash_adds_the_missing_newline_and_a_torn_tail_is_skipped(home: Path) -> None:
    open_effort(home)
    claim = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]
    path = gen_dir(home) / f"{claim}.jsonl"
    path.write_text(path.read_text() + '{"seq": 3, "kind": "le')

    assert ok(run(home, "state", "inc"))["warnings"] == []

    coordination.append(gen_dir(home), claim, "leave", ALPHA)

    lines = path.read_text().split("\n")
    assert lines[-1] == ""
    assert json.loads(lines[-2])["kind"] == "leave"
    assert roster(home)["prod"]["status"] == "left"
    assert ok(run(home, "state", "inc"))["warnings"] == [f"{claim}.jsonl:2: unreadable line skipped"]


def test_a_directory_in_a_newer_major_format_is_refused(home: Path) -> None:
    open_effort(home)
    (gen_dir(home) / "format.json").write_text(json.dumps({"major": 2, "minor": 0}))

    result = run(home, "state", "inc")

    assert result.returncode == 4
    assert "Update the plugin" in result.stderr


def test_a_closed_effort_starts_a_fresh_generation_with_an_empty_roster(home: Path) -> None:
    open_effort(home)
    ok(join(home, "participant", "prod", ARN, ALPHA))
    coordination.append(gen_dir(home), 1, "close", COORD)

    assert ok(run(home, "state", "inc"))["open"] is False
    assert join(home, "participant", "prod", ARN, BETA).returncode == 2

    fresh = ok(run(home, "open", "inc", session=FORK))

    assert (fresh["generation"], fresh["claim"]) == (2, 1)
    assert roster(home) == {}
    again = ok(join(home, "participant", "prod", ARN, BETA))
    assert again["generation"] == 2
    assert (gen_dir(home, number=1) / "1.jsonl").exists()


def test_only_the_current_coordinator_claim_closes(home: Path) -> None:
    open_effort(home)
    ok(join(home, "participant", "prod", ARN, ALPHA))

    with pytest.raises(coordination.Refused):
        coordination.append(gen_dir(home), 2, "close", ALPHA)

    assert ok(run(home, "state", "inc"))["open"] is True


def test_state_of_an_unknown_effort_is_not_open(home: Path) -> None:
    state = ok(run(home, "state", "never"))

    assert (state["open"], state["generation"], state["roster"]) == (False, None, [])


def test_the_effort_directory_never_collides_with_guardians(home: Path) -> None:
    open_effort(home, "guardians")

    assert (state_dir(home) / "guardians" / "1").is_dir()
    assert not (home / ".local" / "state" / "coding_agent_standards" / "guardians").exists()


def test_a_directory_that_cannot_be_written_is_reported_and_never_replaced_by_a_scratchpad(home: Path) -> None:
    blocked = home / ".local" / "state" / "coding_agent_standards"
    blocked.mkdir(parents=True)
    blocked.chmod(0o500)
    try:
        result = run(home, "open", "inc", session=COORD)
    finally:
        blocked.chmod(0o700)

    assert result.returncode == 4
    assert "Grant" in result.stderr


@pytest.mark.parametrize("content", ["", '{"seq": 2, "kind": "cla'], ids=["empty", "torn"])
def test_a_crashed_claim_file_never_has_its_number_reused(home: Path, content: str) -> None:
    """A crash between creating a claim file and writing its line leaves a file with no claim.

    The next claim must take a later number, and no command may fail with a traceback.
    """
    open_effort(home)
    (gen_dir(home) / "2.jsonl").write_text(content)

    joined = join(home, "participant", "p", "/x", BETA)
    reclaimed = run(home, "open", "inc", "--reclaim", session=FORK)
    state = ok(run(home, "state", "inc"))

    assert joined.returncode == 0, joined.stderr
    assert json.loads(joined.stdout)["claim"] == 3
    assert reclaimed.returncode == 0, reclaimed.stderr
    assert json.loads(reclaimed.stdout)["claim"] == 4
    assert "Traceback" not in joined.stderr + reclaimed.stderr
    assert "2.jsonl: no readable claim event" in state["warnings"]
