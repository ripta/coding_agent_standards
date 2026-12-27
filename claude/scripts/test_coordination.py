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
    for command in (
        "open", "join", "row", "state", "render", "gone", "finding", "mark", "query", "ask", "answer",
        "settle", "questions", "handoff", "ack", "close", "end",
    ):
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


def test_an_append_after_a_crash_adds_the_newline_and_reports_the_torn_line_once(home: Path) -> None:
    open_effort(home)
    claim = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]
    path = gen_dir(home) / f"{claim}.jsonl"
    path.write_text(path.read_text() + '{"seq": 3, "kind": "le')

    assert ok(run(home, "state", "inc"))["warnings"] == []

    added = ok(run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", session=ALPHA))

    assert added["repaired"] == f"{claim}.jsonl:2: a torn line from a crash, benign"
    lines = path.read_text().split("\n")
    assert lines[-1] == ""
    assert json.loads(lines[-2])["kind"] == "finding"
    assert json.loads(lines[-2])["repairs_line"] == 2
    assert ok(run(home, "state", "inc"))["warnings"] == []
    assert "repaired" not in ok(run(home, "mark", "inc", "F1", "--status", "confirmed", session=ALPHA))


def test_an_unmarked_bad_line_in_the_middle_still_warns_on_every_read(home: Path) -> None:
    open_effort(home)
    claim = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]
    path = gen_dir(home) / f"{claim}.jsonl"
    path.write_text(path.read_text() + "{not json}\n")
    ok(run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", session=ALPHA))

    expected = [f"{claim}.jsonl:2: unreadable line skipped"]

    assert ok(run(home, "state", "inc"))["warnings"] == expected
    assert ok(run(home, "state", "inc"))["warnings"] == expected


def test_a_leave_after_a_crash_logs_the_repair_to_its_result(home: Path) -> None:
    open_effort(home)
    claim = ok(join(home, "participant", "prod", ARN, ALPHA))["claim"]
    path = gen_dir(home) / f"{claim}.jsonl"
    path.write_text(path.read_text() + '{"seq": 3, "ki')

    result = ok(run(home, "end", session=ALPHA))

    assert result["left"] is True
    assert result["repaired"].endswith("a torn line from a crash, benign")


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


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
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
    assert state["warnings"] == []


# -- findings, questions, hand-offs, and the rendered view ---------------------------------


def team(home: Path) -> None:
    open_effort(home)
    ok(join(home, "participant", "prod", ARN, ALPHA))
    ok(join(home, "participant", "stage", "ctx-stage", BETA))


def add_finding(home: Path, session: str, *flags: str, text: str = "a finding") -> str:
    result = run(home, "finding", "inc", "--text", text, "--confidence", "high", "--evidence", "ev", *flags, session=session)
    return ok(result)["id"]


def mark(home: Path, session: str, finding: str, status: str) -> subprocess.CompletedProcess:
    return run(home, "mark", "inc", finding, "--status", status, session=session)


def findings(home: Path) -> dict[str, dict]:
    return {f["id"]: f for f in ok(run(home, "state", "inc"))["findings"]}


def questions(home: Path) -> dict[str, dict]:
    return {q["id"]: q for q in ok(run(home, "state", "inc"))["questions"]}


def states(question: dict) -> dict[str, str]:
    return {a["scope"]: a["state"] for a in question["addressees"]}


def test_the_description_is_written_at_start_and_survives_a_reclaim(home: Path) -> None:
    ok(run(home, "open", "inc", "--description", "Checkout latency, see page 12", session=COORD))

    assert ok(run(home, "state", "inc"))["description"] == "Checkout latency, see page 12"

    reclaimed = ok(run(home, "open", "inc", "--reclaim", session=FORK))
    assert reclaimed["description"] == "Checkout latency, see page 12"
    assert ok(join(home, "participant", "prod", ARN, ALPHA))["description"] == "Checkout latency, see page 12"

    ok(run(home, "open", "inc", "--description", "Checkout latency, now a rollback", session=FORK))
    assert ok(run(home, "state", "inc"))["description"] == "Checkout latency, now a rollback"


def test_a_finding_is_added_confirmed_and_retracted_and_the_original_stays(home: Path) -> None:
    team(home)

    added = ok(run(home, "finding", "inc", "--text", "5xx at the edge", "--confidence", "medium", "--evidence", "log line", session=ALPHA))
    assert added["id"] == "F1"

    ok(mark(home, ALPHA, "F1", "confirmed"))
    assert findings(home)["F1"]["status"] == "confirmed"

    ok(mark(home, ALPHA, "F1", "retracted"))
    view = findings(home)["F1"]
    assert (view["status"], view["text"], view["evidence"], view["scope"]) == ("retracted", "5xx at the edge", "log line", "prod")
    assert [e["kind"] for e in events(home)] == ["claim", "claim", "claim", "finding", "mark", "mark"]


def test_only_the_author_marks_a_finding(home: Path) -> None:
    team(home)
    ok(join(home, "fixer", "api", "/work/api", FORK))
    add_finding(home, ALPHA)

    other_participant = mark(home, BETA, "F1", "retracted")
    fixer = mark(home, FORK, "F1", "retracted")
    coordinator = mark(home, COORD, "F1", "retracted")

    assert other_participant.returncode == 3 and "author" in other_participant.stderr
    assert fixer.returncode == 3 and "fixer" in fixer.stderr
    assert coordinator.returncode == 3
    assert findings(home)["F1"]["status"] == "open"


def test_a_forged_mark_from_another_scope_is_ignored_on_read(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    forged = {"seq": 99, "kind": "mark", "time": "2026-12-21T00:00:00+00:00", "session_id": BETA, "finding": "F1", "status": "retracted"}
    with open(gen_dir(home) / "3.jsonl", "a") as out:
        out.write(json.dumps(forged) + "\n")

    assert findings(home)["F1"]["status"] == "open"


def test_a_reclaimed_row_marks_its_earlier_findings_and_a_superseded_session_cannot(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)

    not_yet = mark(home, FORK, "F1", "retracted")
    ok(join(home, "participant", "prod", ARN, FORK, "--reclaim"))
    reclaimed = mark(home, FORK, "F1", "confirmed")
    superseded = mark(home, ALPHA, "F1", "retracted")

    assert not_yet.returncode == 3 and "no roster row" in not_yet.stderr
    assert reclaimed.returncode == 0, reclaimed.stderr
    assert superseded.returncode == 3 and "superseded" in superseded.stderr
    assert findings(home)["F1"]["status"] == "confirmed"

    with pytest.raises(coordination.Refused, match="superseded"):
        coordination.append(gen_dir(home), 2, "mark", ALPHA, finding="F1", status="retracted")
    coordination.append(gen_dir(home), 2, "leave", ALPHA)
    assert roster(home)["prod"]["status"] == "active"


def test_a_fixer_and_the_coordinator_author_no_findings(home: Path) -> None:
    team(home)
    ok(join(home, "fixer", "api", "/work/api", FORK))

    for session in (FORK, COORD):
        result = run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", session=session)
        assert result.returncode == 3, result.stderr

    assert findings(home) == {}


def test_a_left_or_gone_participant_cannot_write_until_it_reclaims(home: Path) -> None:
    team(home)
    ok(run(home, "gone", "inc", "--claim", "3", session=COORD))

    result = run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", session=BETA)

    assert result.returncode == 3 and "/participate" in result.stderr


def test_a_dispute_and_a_corroboration_show_on_the_original_and_leave_its_status(home: Path) -> None:
    team(home)
    ok(join(home, "participant", "dev", "ctx-dev", FORK))
    add_finding(home, ALPHA)

    disputing = add_finding(home, BETA, "--disputes", "F1")
    supporting = add_finding(home, FORK, "--corroborates", "F1")

    original = findings(home)["F1"]
    assert (original["status"], original["disputed"]) == ("open", True)
    assert (original["disputed_by"], original["corroborated_by"]) == ([disputing], [supporting])
    assert ok(mark(home, ALPHA, "F1", "confirmed"))["status"] == "confirmed"
    assert findings(home)["F1"]["disputed"] is True


def test_a_participant_neither_disputes_its_own_finding_nor_names_two_links(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    add_finding(home, BETA)

    own = run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", "--disputes", "F1", session=ALPHA)
    both = run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", "--disputes", "F2", "--corroborates", "F2", session=ALPHA)
    missing = run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", "--disputes", "F9", session=ALPHA)

    assert own.returncode == 3
    assert both.returncode == 1
    assert missing.returncode == 1


def test_a_dispute_carries_over_to_its_replacement_and_ends_when_retracted(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    dispute = add_finding(home, BETA, "--disputes", "F1")
    replacement = add_finding(home, BETA, "--replaces", dispute)

    carried = findings(home)
    assert (dispute, replacement) == ("F2", "F3")
    assert carried["F2"]["status"] == "replaced"
    assert carried["F1"]["disputed_by"] == ["F3"]

    ok(mark(home, BETA, "F3", "retracted"))
    fallen_back = findings(home)
    assert fallen_back["F2"]["status"] == "open"
    assert fallen_back["F2"]["note"] == "replacement F3 retracted"
    assert fallen_back["F1"]["disputed_by"] == []
    assert fallen_back["F1"]["disputed"] is False


def test_a_dispute_ends_when_its_author_retracts_it_directly(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    add_finding(home, BETA, "--disputes", "F1")
    assert findings(home)["F1"]["disputed_by"] == ["F2"]

    ok(mark(home, BETA, "F2", "retracted"))

    assert findings(home)["F1"]["disputed"] is False


def test_a_replacement_that_names_its_own_target_does_not_inherit(home: Path) -> None:
    team(home)
    ok(join(home, "participant", "dev", "ctx-dev", FORK))
    add_finding(home, ALPHA)
    add_finding(home, FORK)
    add_finding(home, BETA, "--disputes", "F1")

    add_finding(home, BETA, "--replaces", "F3", "--disputes", "F2")

    view = findings(home)
    assert (view["F1"]["disputed_by"], view["F2"]["disputed_by"]) == ([], ["F4"])


def test_a_retracted_replacement_brings_the_original_back(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    ok(mark(home, ALPHA, "F1", "confirmed"))

    add_finding(home, ALPHA, "--replaces", "F1")
    assert findings(home)["F1"]["status"] == "replaced"
    assert findings(home)["F1"]["replaced_by"] == ["F2"]

    ok(mark(home, ALPHA, "F2", "retracted"))
    assert (findings(home)["F1"]["status"], findings(home)["F1"]["note"]) == ("confirmed", "replacement F2 retracted")


def test_a_replacement_that_is_itself_replaced_stands_while_its_replacement_stands(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    add_finding(home, ALPHA, "--replaces", "F1")
    add_finding(home, ALPHA, "--replaces", "F2")
    ok(mark(home, ALPHA, "F2", "retracted"))

    assert findings(home)["F1"]["status"] == "replaced"

    ok(mark(home, ALPHA, "F3", "retracted"))
    assert (findings(home)["F1"]["status"], findings(home)["F2"]["status"]) == ("open", "retracted")


def test_replacement_is_the_authors_alone_and_only_once(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    add_finding(home, ALPHA, "--replaces", "F1")

    other = run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", "--replaces", "F1", session=BETA)
    twice = run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", "--replaces", "F1", session=ALPHA)

    assert other.returncode == 3 and twice.returncode == 3


def test_concurrent_findings_get_unique_ids(home: Path) -> None:
    team(home)
    env = dict(os.environ, HOME=str(home))

    procs = [
        subprocess.Popen(
            [sys.executable, SCRIPT, "finding", "inc", "--text", f"t{n}", "--confidence", "low", "--evidence", "e", "--session-id", ALPHA],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        )
        for n in range(6)
    ]
    outputs = [(p.communicate(), p.returncode) for p in procs]

    assert [code for _, code in outputs] == [0] * 6
    assert sorted(findings(home)) == [f"F{n}" for n in range(1, 7)]


def test_an_id_is_never_reused_even_when_its_event_is_ignored(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    forged = {"seq": 50, "kind": "finding", "id": "F7", "time": "2026-12-21T00:00:00+00:00", "session_id": COORD,
              "text": "t", "evidence": "e", "confidence": "low"}
    with open(gen_dir(home) / "1.jsonl", "a") as out:
        out.write(json.dumps(forged) + "\n")

    assert add_finding(home, ALPHA) == "F8"
    assert sorted(findings(home)) == ["F1", "F8"]


def test_evidence_comes_from_a_file_or_stdin_and_is_capped(home: Path) -> None:
    team(home)
    big = home / "big.txt"
    big.write_text("x" * (64 * 1024 + 1))
    small = home / "small.txt"
    small.write_text("from a file")

    argv = [sys.executable, SCRIPT, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence-file", "-", "--session-id", ALPHA]
    piped = subprocess.run(argv, input="from stdin", capture_output=True, text=True, env=dict(os.environ, HOME=str(home)))
    filed = run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence-file", str(small), session=ALPHA)
    capped = run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence-file", str(big), session=ALPHA)
    neither = run(home, "finding", "inc", "--text", "t", "--confidence", "low", session=ALPHA)

    assert piped.returncode == 0 and filed.returncode == 0
    assert (findings(home)["F1"]["evidence"], findings(home)["F2"]["evidence"]) == ("from stdin", "from a file")
    assert capped.returncode == 1 and "65536" in capped.stderr
    assert neither.returncode == 1


def test_a_query_is_logged_against_a_scope_on_the_roster(home: Path) -> None:
    team(home)

    ok(run(home, "query", "inc", "--scope", "stage", "--text", "kubectl get pods -n web", session=ALPHA))
    unknown = run(home, "query", "inc", "--scope", "nope", "--text", "x", session=ALPHA)

    [query] = ok(run(home, "state", "inc"))["queries"]
    assert (query["scope"], query["target"], query["text"]) == ("prod", "stage", "kubectl get pods -n web")
    assert unknown.returncode == 1


def test_a_question_defaults_to_every_active_participant_and_stores_its_addressees(home: Path) -> None:
    team(home)
    ok(join(home, "fixer", "api", "/work/api", FORK))

    asked = ok(run(home, "ask", "inc", "--text", "Who changed the route?", session=COORD))

    assert asked["id"] == "Q1"
    assert (asked["addressees"], asked["all"]) == (["prod", "stage"], True)
    assert [e for e in events(home) if e["kind"] == "ask"][0]["addressees"] == ["prod", "stage"]
    assert states(questions(home)["Q1"]) == {"prod": "pending", "stage": "pending"}


def test_a_question_to_a_fixer_or_an_unknown_scope_is_refused(home: Path) -> None:
    team(home)
    ok(join(home, "fixer", "api", "/work/api", FORK))

    fixer = run(home, "ask", "inc", "--text", "t", "--to", "api", session=COORD)
    unknown = run(home, "ask", "inc", "--text", "t", "--to", "nope", session=COORD)
    by_participant = run(home, "ask", "inc", "--text", "t", session=ALPHA)

    assert fixer.returncode == 3 and "only participants" in fixer.stderr
    assert unknown.returncode == 3
    assert by_participant.returncode == 3


def test_a_later_joiner_joins_only_the_questions_addressed_to_all(home: Path) -> None:
    team(home)
    ok(run(home, "ask", "inc", "--text", "to everyone", session=COORD))
    ok(run(home, "ask", "inc", "--text", "to prod only", "--to", "prod", session=COORD))

    late = ok(join(home, "participant", "late", "ctx-late", FORK))

    assert [q["id"] for q in late["questions"]] == ["Q1"]
    view = questions(home)
    assert states(view["Q1"]) == {"prod": "pending", "stage": "pending", "late": "pending"}
    assert states(view["Q2"]) == {"prod": "pending"}


def test_a_later_joiner_is_not_added_to_a_settled_question(home: Path) -> None:
    team(home)
    ok(run(home, "ask", "inc", "--text", "to everyone", session=COORD))
    ok(run(home, "settle", "inc", "Q1", session=COORD))

    late = ok(join(home, "participant", "late", "ctx-late", FORK))

    assert late["questions"] == []
    assert "late" not in states(questions(home)["Q1"])


def test_a_gap_is_labeled_left_or_gone_and_a_later_claim_clears_it(home: Path) -> None:
    team(home)
    ok(run(home, "ask", "inc", "--text", "to everyone", session=COORD))

    ok(run(home, "gone", "inc", "--claim", "3", session=COORD))
    ok(run(home, "end", session=ALPHA))
    assert states(questions(home)["Q1"]) == {"prod": "left", "stage": "gone"}

    ok(join(home, "participant", "prod", ARN, FORK, "--reclaim"))
    assert states(questions(home)["Q1"]) == {"prod": "pending", "stage": "gone"}


def test_an_answer_comes_only_from_an_addressee_to_an_open_question(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    ok(run(home, "ask", "inc", "--text", "to prod", "--to", "prod", session=COORD))
    ok(run(home, "ask", "inc", "--text", "to everyone", session=COORD))

    outsider = run(home, "answer", "inc", "Q1", "--text", "x", session=BETA)
    given = ok(run(home, "answer", "inc", "Q1", "--text", "route unchanged", "--finding", "F1", session=ALPHA))
    ok(run(home, "settle", "inc", "Q2", session=COORD))
    late = run(home, "answer", "inc", "Q2", "--text", "x", session=BETA)
    unknown = run(home, "answer", "inc", "Q9", "--text", "x", session=BETA)

    assert outsider.returncode == 3 and given["findings"] == ["F1"]
    assert late.returncode == 3 and "settled" in late.stderr
    assert unknown.returncode == 1
    assert states(questions(home)["Q1"]) == {"prod": "answered"}


def test_a_question_ends_only_when_the_coordinator_settles_it(home: Path) -> None:
    team(home)
    ok(run(home, "ask", "inc", "--text", "to everyone", session=COORD))
    ok(run(home, "answer", "inc", "Q1", "--text", "a", session=ALPHA))
    ok(run(home, "answer", "inc", "Q1", "--text", "b", session=BETA))

    assert questions(home)["Q1"]["settled"] is False

    by_participant = run(home, "settle", "inc", "Q1", session=ALPHA)
    first = ok(run(home, "settle", "inc", "Q1", session=COORD))
    again = ok(run(home, "settle", "inc", "Q1", session=COORD))

    assert by_participant.returncode == 3
    assert "duplicate" not in first and again["duplicate"] is True
    assert questions(home)["Q1"]["settled"] is True
    assert [e["kind"] for e in events(home)].count("settle") == 1


def test_questions_lists_each_open_question_with_who_has_not_answered(home: Path) -> None:
    team(home)
    ok(run(home, "ask", "inc", "--text", "first", session=COORD))
    ok(run(home, "ask", "inc", "--text", "second", session=COORD))
    ok(run(home, "answer", "inc", "Q1", "--text", "a", session=ALPHA))
    ok(run(home, "settle", "inc", "Q2", session=COORD))
    ok(run(home, "gone", "inc", "--claim", "3", session=COORD))

    listed = ok(run(home, "questions", "inc"))["questions"]

    assert [q["id"] for q in listed] == ["Q1"]
    assert listed[0]["unanswered"] == ["stage"]
    assert states(listed[0]) == {"prod": "answered", "stage": "gone"}


def test_a_dispute_question_goes_to_the_disputed_findings_owner(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    add_finding(home, BETA, "--disputes", "F1")

    asked = ok(run(home, "ask", "inc", "--text", "Does F2 hold?", "--about", "F2", session=COORD))

    assert (asked["addressees"], asked["all"], asked["about"]) == (["prod"], False, "F2")


def test_close_waits_on_every_handoff_acknowledgment_and_a_resumed_close_lists_only_the_rest(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    ok(run(home, "ask", "inc", "--text", "q", session=COORD))

    first = ok(run(home, "handoff", "inc", "--item", "fix the route", "--kind", "guardian", "--to", "cas", "--finding", "F1", "--question", "Q1", session=COORD))
    ok(run(home, "handoff", "inc", "--item", "revert the scale-up", "--kind", "mitigation", "--to", "prod user", session=COORD))
    assert first["id"] == "H1"

    refused = run(home, "close", "inc", session=COORD)
    assert refused.returncode == 3 and "H1, H2" in refused.stderr

    acked = ok(run(home, "ack", "inc", "H1", "--file", "/var/evidence/h1.json", session=COORD))
    assert acked["file"] == "/var/evidence/h1.json"

    resumed = run(home, "close", "inc", session=COORD)
    assert resumed.returncode == 3 and "H2" in resumed.stderr and "H1" not in resumed.stderr

    ok(run(home, "ack", "inc", "H2", "--to-user", session=COORD))
    assert ok(run(home, "close", "inc", session=COORD))["closed"] is True
    assert ok(run(home, "state", "inc"))["open"] is False


def test_an_acknowledgment_in_a_scratchpad_counts_as_unanswered(home: Path) -> None:
    team(home)
    ok(run(home, "handoff", "inc", "--item", "x", "--kind", "guardian", "--to", "cas", session=COORD))

    for path in (
        "/private/tmp/claude-501/s/abc/scratchpad/e.json",
        "/tmp/claude-1/e.json",
        "relative/e.json",
    ):
        result = run(home, "ack", "inc", "H1", "--file", path, session=COORD)
        assert result.returncode == 1, path

    assert "scratchpad" in run(home, "ack", "inc", "H1", "--file", "/tmp/claude-1/e.json", session=COORD).stderr
    assert run(home, "close", "inc", session=COORD).returncode == 3


def test_a_repo_path_named_scratchpad_is_not_a_session_scratchpad(home: Path) -> None:
    team(home)
    ok(run(home, "handoff", "inc", "--item", "x", "--kind", "guardian", "--to", "cas", session=COORD))

    acked = run(home, "ack", "inc", "H1", "--file", "/Users/x/work/docs/scratchpad/evidence.md", session=COORD)

    assert acked.returncode == 0, acked.stderr
    assert run(home, "close", "inc", session=COORD).returncode == 0


def test_a_second_acknowledgment_is_a_no_op_that_returns_the_first(home: Path) -> None:
    team(home)
    ok(run(home, "handoff", "inc", "--item", "x", "--kind", "user", "--to", "the user", session=COORD))
    first = ok(run(home, "ack", "inc", "H1", "--to-user", session=COORD))

    again = ok(run(home, "ack", "inc", "H1", "--file", "/var/evidence/other.json", session=COORD))

    assert again["duplicate"] is True and again["seq"] == first["seq"]
    assert [e["kind"] for e in events(home)].count("ack") == 1


def test_only_the_coordinator_hands_off_and_closes(home: Path) -> None:
    team(home)

    handoff = run(home, "handoff", "inc", "--item", "x", "--kind", "user", "--to", "u", session=ALPHA)
    close = run(home, "close", "inc", session=ALPHA)

    assert handoff.returncode == 3 and close.returncode == 3


def test_close_deletes_nothing(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    before = {p: p.read_text() for p in state_dir(home).rglob("*") if p.is_file()}

    ok(run(home, "close", "inc", session=COORD))

    assert all(p.is_file() and p.read_text().startswith(text) for p, text in before.items())
    assert (gen_dir(home) / "2.jsonl").read_text() == before[gen_dir(home) / "2.jsonl"]


def test_times_are_stored_in_utc_and_shown_in_the_users_zone(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA)
    env = dict(os.environ, HOME=str(home), TZ="America/Los_Angeles")

    state = json.loads(subprocess.run([sys.executable, SCRIPT, "state", "inc"], capture_output=True, text=True, env=env).stdout)
    rendered = subprocess.run([sys.executable, SCRIPT, "render", "inc"], capture_output=True, text=True, env=env).stdout

    assert all(e["time"].endswith("+00:00") for e in events(home))
    assert state["findings"][0]["time_shown"].endswith(("PST (-08:00)", "PDT (-07:00)"))
    assert "PST (-08:00)" in rendered or "PDT (-07:00)" in rendered


def test_shown_time_names_the_zone_and_the_offset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    try:
        assert coordination.shown_time("2026-12-21T18:30:00+00:00") == "2026-12-21 10:30 PST (-08:00)"
        assert coordination.shown_time("2026-07-01T18:30:00+00:00") == "2026-07-01 11:30 PDT (-07:00)"
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


def test_render_prints_markdown_with_the_picture_a_report_needs(home: Path) -> None:
    ok(run(home, "open", "inc", "--description", "Checkout latency", session=COORD))
    ok(join(home, "participant", "prod", ARN, ALPHA))
    ok(join(home, "participant", "stage", "ctx-stage", BETA))
    add_finding(home, ALPHA, text="5xx at the edge")
    add_finding(home, BETA, "--disputes", "F1", text="edge is healthy")
    ok(run(home, "ask", "inc", "--text", "Who changed the route?", session=COORD))
    ok(run(home, "gone", "inc", "--claim", "4", session=COORD))
    ok(run(home, "handoff", "inc", "--item", "fix the route", "--kind", "guardian", "--to", "cas", session=COORD))

    result = run(home, "render", "inc")

    assert result.returncode == 0
    text = result.stdout
    assert text.startswith("# Effort inc\n")
    for expected in (
        "Checkout latency", "## Roster", "| prod | participant | inc_prod_participant | active |",
        "### F1 from prod (high): open; disputed by F2", "5xx at the edge",
        "### Q1: open", "- stage: a gap, gone", "- prod: pending",
        "## Unchecked scopes", "- stage (participant): gone", "- H1 (guardian) to cas: fix the route. no acknowledgment yet.",
    ):
        assert expected in text, expected
    assert not text.lstrip().startswith("{")


def test_render_reads_an_earlier_generation(home: Path) -> None:
    team(home)
    add_finding(home, ALPHA, text="first effort")
    ok(run(home, "close", "inc", session=COORD))
    ok(run(home, "open", "inc", session=FORK))

    first = run(home, "render", "inc", "--generation", "1").stdout
    current = run(home, "render", "inc").stdout

    assert "first effort" in first and "first effort" not in current
    assert run(home, "render", "inc", "--generation", "9").returncode == 2


def test_an_effort_name_that_differs_only_by_case_is_refused_everywhere(home: Path) -> None:
    open_effort(home)

    for argv in (["open", "Inc"], ["join", "Inc", "--role", "participant", "prod", ARN], ["state", "Inc"], ["render", "INC"]):
        result = run(home, *argv, *(["--session-id", COORD] if argv[0] in ("open", "join") else []))
        assert result.returncode == 3, argv
        assert "differs only by case from the existing effort `inc`" in result.stderr

    assert sorted(p.name for p in state_dir(home).iterdir() if not p.name.startswith("_")) == ["inc"]


def test_creating_an_effort_takes_the_private_root_lock(home: Path) -> None:
    open_effort(home)

    assert oct((state_dir(home) / "_lock").stat().st_mode & 0o777) == "0o600"
    assert oct(state_dir(home).stat().st_mode & 0o777) == "0o700"
    assert ok(run(home, "state", "inc"))["open"] is True


def test_two_creators_of_names_that_differ_by_case_admit_exactly_one(home: Path) -> None:
    env = dict(os.environ, HOME=str(home))

    procs = [
        subprocess.Popen(
            [sys.executable, SCRIPT, "open", name, "--session-id", f"s-{n}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        )
        for n, name in enumerate(["inc", "Inc", "INC", "iNc"] * 2)
    ]
    codes = sorted(p.wait() for p in procs)
    for p in procs:
        p.stdout.close()
        p.stderr.close()

    assert codes.count(0) >= 1 and set(codes) <= {0, 3}
    assert len([p for p in state_dir(home).iterdir() if not p.name.startswith("_")]) == 1


def test_the_creator_writes_the_oldest_major_it_supports(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coordination, "SUPPORTED_MAJORS", (1, 2))
    target = home / "gen"
    target.mkdir()

    coordination.init_generation(target)

    assert json.loads((target / "format.json").read_text()) == {"major": 1, "minor": 0}
    assert coordination.check_format(target) == 1
    (target / "format.json").write_text(json.dumps({"major": 3, "minor": 0}))
    with pytest.raises(coordination.Unavailable, match="Update the plugin"):
        coordination.check_format(target)
    (target / "format.json").write_text(json.dumps({"major": 0, "minor": 0}))
    with pytest.raises(coordination.Unavailable, match="no longer reads"):
        coordination.check_format(target)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
def test_a_write_the_directory_refuses_exits_with_the_grant_hint(home: Path) -> None:
    team(home)
    path = gen_dir(home) / "2.jsonl"
    path.chmod(0o400)
    try:
        result = run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", session=ALPHA)
    finally:
        path.chmod(0o600)

    assert result.returncode == 4
    assert "Grant" in result.stderr and "Traceback" not in result.stderr


# -- fixtures written by the version before ------------------------------------------------------

FIXTURES = Path(__file__).parent / "fixtures" / "coordination"


def install_fixture(home: Path, name: str) -> None:
    """Copy a stored tree into the state directory. Git keeps neither mode, so set them here."""
    import shutil

    shutil.copytree(FIXTURES / name / "coordination", state_dir(home))
    for current, dirs, files in os.walk(state_dir(home)):
        os.chmod(current, 0o700)
        for file in files:
            os.chmod(Path(current) / file, 0o600)


V1_0_CORE_SESSIONS = {
    "coordinator": "c0000000-0000-4000-8000-000000000001",
    "stage": BETA,
    "fixer": "d0000000-0000-4000-8000-000000000005",
    "fork": FORK,
}


def test_the_stored_core_tree_derives_as_it_did_when_it_was_written(home: Path) -> None:
    """The tree in fixtures/coordination/v1.0-core was written by the first core script.

    The commit is "Add /coordinate, /participate, and /fixer, with their hooks". The sequence, with
    fixed session IDs, was: open inc, join participant prod, join participant stage, join fixer api,
    gone for claim 3, end for prod, a reclaim of prod from a fork, then open done and close it.
    Later versions must read it as written, and must not need it rewritten.
    """
    install_fixture(home, "v1.0-core")

    state = ok(run(home, "state", "inc"))

    assert (state["format"], state["open"], state["generation"]) == (1, True, 1)
    assert state["coordinator"]["claim"] == 1
    assert {r["scope_name"]: (r["role"], r["status"], r["claim"]) for r in state["roster"]} == {
        "prod": ("participant", "active", 7),
        "stage": ("participant", "gone", 3),
        "api": ("fixer", "active", 4),
    }
    assert (state["findings"], state["questions"], state["handoffs"], state["description"]) == ([], [], [], "")
    assert state["warnings"] == []
    assert ok(run(home, "state", "done"))["open"] is False


def test_a_new_version_works_in_the_stored_core_tree(home: Path) -> None:
    install_fixture(home, "v1.0-core")

    joined = ok(join(home, "participant", "dev", "ctx-dev", ALPHA))
    added = ok(run(home, "finding", "inc", "--text", "t", "--confidence", "low", "--evidence", "e", session=FORK))
    asked = ok(run(home, "ask", "inc", "--text", "q", session=V1_0_CORE_SESSIONS["coordinator"]))
    ended = ok(run(home, "end", session=FORK))

    assert joined["claim"] == 8
    assert added["id"] == "F1"
    assert asked["addressees"] == ["prod", "dev"] and asked["all"] is True
    assert ended["left"] is True
    assert roster(home)["prod"]["status"] == "left"
    assert ok(run(home, "close", "inc", session=V1_0_CORE_SESSIONS["coordinator"]))["closed"] is True
    assert ok(run(home, "open", "done", session=ALPHA))["generation"] == 2


def test_nothing_but_a_leave_is_written_once_the_effort_is_closed(home: Path) -> None:
    """A write that read the effort as open before a close took the lock must not land after it."""
    team(home)
    path = gen_dir(home)
    coordination.append(path, 1, "close", COORD)

    with pytest.raises(coordination.NotOpen):
        coordination.append(path, 2, "finding", ALPHA, text="t", evidence="e", confidence="low")
    with pytest.raises(coordination.NotOpen):
        coordination.append(path, 1, "handoff", COORD, item="x", item_kind="user", destination="u")
    with pytest.raises(coordination.NotOpen):
        coordination.append(path, 1, "close", COORD)
    coordination.append(path, 2, "leave", ALPHA)

    assert [e["kind"] for e in events(home)] == ["claim", "claim", "claim", "close", "leave"]


def test_render_leaves_a_blank_line_before_every_heading(home: Path) -> None:
    open_effort(home)

    text = run(home, "render", "inc").stdout

    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("## "):
            assert lines[index - 1] == "", f"no blank line before {line!r}"
    assert "No questions.\n\n## Unchecked scopes" in text


def test_a_crashed_claim_file_is_reported_once_by_the_next_claim_and_then_reads_clean(home: Path) -> None:
    open_effort(home)
    (gen_dir(home) / "2.jsonl").write_text('{"seq": 2, "kind": "cla')

    assert ok(run(home, "state", "inc"))["warnings"] == ["2.jsonl: no readable claim event"]

    joined = ok(join(home, "participant", "p", "/x", BETA))

    assert joined["repaired"] == ["2.jsonl: a claim file from a crash with no readable event, benign"]
    assert ok(run(home, "state", "inc"))["warnings"] == []
    assert ok(run(home, "state", "inc"))["warnings"] == []


@pytest.mark.parametrize(
    "argv",
    [
        ["state"], ["render"], ["row", "prod"], ["questions"], ["finding", "--text", "t", "--confidence", "low", "--evidence", "e"],
        ["ask", "--text", "t"], ["close"], ["gone", "--claim", "1"], ["join", "--role", "participant", "prod", ARN],
        ["open"],
    ],
    ids=lambda argv: argv[0],
)
def test_every_command_refuses_a_name_that_differs_only_by_case_with_one_status(home: Path, argv: list[str]) -> None:
    open_effort(home)

    result = run(home, argv[0], "Inc", *argv[1:], session=COORD) if argv[0] not in ("state", "render", "row", "questions") else run(home, argv[0], "Inc", *argv[1:])

    assert result.returncode == 3, result.stderr
    assert "differs only by case from the existing effort `inc`" in result.stderr
