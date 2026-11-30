"""Tests for ci_metrics.py.

Every GitHub call goes through a fake `gh_json` that routes on the API path, so no test touches the
network. The recorded fixtures in fixtures/ci_metrics/ keep only the fields these tests read, with
synthetic names and text. Hand-built records use synthetic values too.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import ci_metrics as cm
import pr_watch

FIXTURES = Path(__file__).parent / "fixtures" / "ci_metrics"
SLUG = "example-owner/example-repo"
NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
SINCE = datetime(2026, 11, 1, tzinfo=timezone.utc)


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def ts(day: int, hour: int = 0, minute: int = 0) -> str:
    return f"2026-11-{day:02d}T{hour:02d}:{minute:02d}:00Z"


def raw_pr(number: int, created: str, updated: str, state: str = "open", merged: str | None = None,
           head_repo: str | None = SLUG, ref: str = "topic", sha: str | None = None) -> dict[str, Any]:
    return {
        "number": number, "state": state, "draft": False, "created_at": created, "updated_at": updated,
        "closed_at": None if state == "open" else updated, "merged_at": merged,
        "merge_commit_sha": f"m{number:039d}" if merged else None, "title": "synthetic title", "body": "synthetic body",
        "user": {"login": "user-a"},
        "head": {"ref": ref, "sha": sha or f"{number:040x}", "repo": {"full_name": head_repo} if head_repo else None},
        "base": {"ref": "main", "repo": {"full_name": SLUG}},
    }


def raw_run(run_id: int, created: str, event: str = "pull_request", sha: str = "a" * 40, branch: str = "topic",
            attempt: int = 1, status: str = "completed", conclusion: str | None = "success",
            head_repo: str | None = SLUG, updated: str | None = None, pulls: list[int] | None = None) -> dict[str, Any]:
    return {
        "id": run_id, "name": "ci", "workflow_id": 7, "path": ".github/workflows/ci.yml", "event": event,
        "status": status, "conclusion": conclusion, "head_sha": sha, "head_branch": branch,
        "head_repository": {"full_name": head_repo} if head_repo else None, "created_at": created,
        "run_started_at": created, "updated_at": updated or created, "run_attempt": attempt,
        "pull_requests": [{"number": n} for n in pulls or []], "display_title": "synthetic title",
        "head_commit": {"message": "synthetic message", "author": {"name": "Synthetic", "email": "a@example.invalid"}},
    }


def raw_job(job_id: int, run_id: int, attempt: int, name: str = "unit", started: str | None = None,
            labels: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": job_id, "run_id": run_id, "run_attempt": attempt, "name": name, "status": "completed",
        "conclusion": "success", "created_at": started, "started_at": started, "completed_at": started,
        "labels": labels or ["ubuntu-latest"], "head_sha": "a" * 40, "workflow_name": "ci",
        "steps": [{"name": "Set up job", "number": 1, "status": "completed", "conclusion": "success",
                   "started_at": started, "completed_at": started}],
        "runner_name": "synthetic-runner",
    }


class World:
    """A fake repository that answers the API paths `collect` reads."""

    def __init__(self) -> None:
        self.prs: list[dict[str, Any]] = []
        self.timelines: dict[int, list[dict[str, Any]]] = {}
        self.runs: list[dict[str, Any]] = []
        self.attempt_runs: dict[tuple[int, int], dict[str, Any]] = {}
        self.jobs: dict[tuple[int, int], list[dict[str, Any]]] = {}
        self.branch: Any = fixture("branch_protected.json")
        self.rules: Any = []
        self.total_override: Callable[[str, str, int], int] | None = None
        self.gone: set[str] = set()
        self.calls: list[str] = []

    def count(self, pattern: str) -> int:
        return sum(1 for call in self.calls if re.search(pattern, call))

    def page(self, items: list[Any], path: str) -> list[Any]:
        number = int(re.search(r"[?&]page=(\d+)", path).group(1))
        return items[(number - 1) * 100: number * 100]

    def __call__(self, args: list[str]) -> Any:
        assert args[0] == "api", args
        path = args[1]
        self.calls.append(path)
        for marker in self.gone:
            if marker in path:
                raise pr_watch.GhError("HTTP 410: Gone")
        base = f"repos/{SLUG}"
        if path == base:
            return {"default_branch": "main"}
        if path == f"{base}/rules/branches/main":
            if isinstance(self.rules, Exception):
                raise self.rules
            return self.rules
        if path == f"{base}/branches/main":
            if isinstance(self.branch, Exception):
                raise self.branch
            return self.branch
        if path.startswith(f"{base}/pulls?"):
            ordered = sorted(self.prs, key=lambda p: p["updated_at"], reverse=True)
            return self.page(ordered, path)
        match = re.match(rf"{base}/issues/(\d+)/timeline\?", path)
        if match:
            return self.page(self.timelines.get(int(match.group(1)), []), path)
        if path.startswith(f"{base}/actions/runs?created="):
            lo, hi = re.search(r"created=([^.]+)\.\.([^&]+)", path).groups()
            inside = [r for r in self.runs if lo <= r["created_at"] <= hi]
            total = self.total_override(lo, hi, len(inside)) if self.total_override else len(inside)
            return {"total_count": total, "workflow_runs": self.page(inside, path)}
        match = re.match(rf"{base}/actions/runs/(\d+)/attempts/(\d+)/jobs\?", path)
        if match:
            jobs = self.jobs.get((int(match.group(1)), int(match.group(2))), [])
            return {"total_count": len(jobs), "jobs": self.page(jobs, path)}
        match = re.match(rf"{base}/actions/runs/(\d+)/attempts/(\d+)$", path)
        if match:
            return self.attempt_runs[(int(match.group(1)), int(match.group(2)))]
        match = re.match(rf"{base}/git/commits/([0-9a-z]+)$", path)
        if match:
            return {"tree": {"sha": "t" + match.group(1)[1:]}, "parents": [{"sha": "p" * 40}]}
        if path.startswith(f"{base}/commits?"):
            return []
        raise AssertionError(f"unexpected gh call: {path}")


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    fake = World()
    monkeypatch.setattr(cm, "gh_json", fake)
    monkeypatch.setattr(cm, "SLEEP", lambda seconds: None)
    return fake


def run_collect(world: World, out: Path, since: datetime = SINCE, until: datetime = NOW,
                override: dict[str, Any] | None = None, now: datetime = NOW) -> dict[str, Any]:
    return cm.collect(SLUG, out, since, until, override or {}, "override:test.json" if override else "", now)


def table(out: Path, name: str) -> list[dict[str, Any]]:
    return cm.read_table(out, name)


def basic_world(world: World) -> World:
    world.prs = [
        raw_pr(1, ts(5), ts(6), "closed", merged=ts(6), sha="1" * 40),
        raw_pr(2, ts(10), ts(12), "open", sha="2" * 40),
        raw_pr(3, ts(8), ts(9), "closed", sha="3" * 40),
    ]
    world.timelines = {
        1: [{"event": "committed", "sha": "1" * 40, "message": "synthetic commit message"}],
        2: [{"event": "committed", "sha": "2" * 40}, {"event": "labeled", "id": 5, "actor": {"login": "user-a"},
                                                        "created_at": ts(10), "label": {"name": "synthetic"}}],
        3: [{"event": "committed", "sha": "3" * 40}],
    }
    world.runs = [
        raw_run(100, ts(5, 1), sha="1" * 40, updated=ts(5, 2)),
        raw_run(101, ts(10, 1), sha="2" * 40, status="in_progress", conclusion=None),
        raw_run(102, ts(8, 1), sha="3" * 40),
    ]
    for run_id in (100, 101, 102):
        world.jobs[(run_id, 1)] = [raw_job(run_id * 10, run_id, 1, started=ts(5, 1))]
    return world


# -- collect, merge, and refetch ---------------------------------------------------------------


def test_collect_writes_every_table_for_open_closed_and_unmerged_prs(world: World, tmp_path: Path) -> None:
    run_collect(basic_world(world), tmp_path)

    for name in cm.TABLES:
        assert (tmp_path / f"{name}.jsonl").exists(), name
    prs = {r["number"]: r for r in table(tmp_path, "prs")}
    assert set(prs) == {1, 2, 3}
    assert prs[1]["merged_at"] and prs[2]["state"] == "open" and prs[3]["merged_at"] is None
    assert len(table(tmp_path, "runs")) == 3
    assert len(table(tmp_path, "jobs")) == 3
    assert len(table(tmp_path, "steps")) == 3
    assert {r["tree"] for r in table(tmp_path, "trees")}


def test_second_collect_fetches_only_non_terminal_or_changed_records(world: World, tmp_path: Path) -> None:
    basic_world(world)
    run_collect(world, tmp_path)
    world.calls.clear()

    run_collect(world, tmp_path)

    assert world.count(r"/issues/\d+/timeline") == 1 and world.count(r"/issues/2/timeline") == 1
    assert world.count(r"/attempts/\d+/jobs") == 1 and world.count(r"/runs/101/attempts/1/jobs") == 1

    world.runs[1] = raw_run(101, ts(10, 1), sha="2" * 40, updated=ts(10, 3))
    world.calls.clear()
    run_collect(world, tmp_path)
    assert {r["status"] for r in table(tmp_path, "runs") if r["id"] == 101} == {"completed"}

    world.calls.clear()
    run_collect(world, tmp_path)
    assert world.count(r"/attempts/\d+/jobs") == 0


def test_recollecting_keeps_one_record_per_key_and_keeps_records_the_fetch_missed(world: World, tmp_path: Path) -> None:
    basic_world(world)
    run_collect(world, tmp_path)

    world.runs = [r for r in world.runs if r["id"] != 100]
    run_collect(world, tmp_path)

    for name in cm.TABLES:
        keys = [cm.record_key(name, r) for r in table(tmp_path, name)]
        assert len(keys) == len(set(keys)), name
    assert 100 in {r["id"] for r in table(tmp_path, "runs")}


def test_two_collectors_writing_one_directory_lose_no_record(tmp_path: Path) -> None:
    def writer(worker: int) -> None:
        for i in range(15):
            record = cm.fact_record(SLUG, f"fact-{worker}-{i}", i, "test", ts(1))
            cm.merge_table(tmp_path, "facts", [record], lambda records: time.sleep(0.002))

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(table(tmp_path, "facts")) == 60


def test_a_terminal_record_missing_a_field_is_refetched_and_a_gone_answer_keeps_it(world: World,
                                                                                     tmp_path: Path) -> None:
    basic_world(world)
    run_collect(world, tmp_path)
    stored = table(tmp_path, "runs")
    for record in stored:
        if record["id"] == 100:
            del record["path"]
    cm.write_table(tmp_path, "runs", stored)

    world.calls.clear()
    run_collect(world, tmp_path)
    assert world.count(r"/runs/100/attempts/1/jobs") == 1
    assert next(r for r in table(tmp_path, "runs") if r["id"] == 100)["path"]

    stored = table(tmp_path, "runs")
    for record in stored:
        if record["id"] == 100:
            del record["path"]
    cm.write_table(tmp_path, "runs", stored)
    world.gone = {"/runs/100/attempts/1/jobs"}
    stats = run_collect(world, tmp_path)
    assert stats["gone"] >= 1
    assert 100 in {r["id"] for r in table(tmp_path, "runs")}


def test_a_field_that_does_not_apply_is_written_null_and_never_counts_as_missing(world: World, tmp_path: Path) -> None:
    run_collect(basic_world(world), tmp_path)

    events = table(tmp_path, "timeline_events")
    commit = next(e for e in events if e["event"] == "committed")
    assert commit["state"] is None and commit["event_id"] is None and commit["created_at"] is None
    assert all(not cm.lacks_fields("timeline_events", e) for e in events)

    world.calls.clear()
    run_collect(world, tmp_path)
    assert world.count(r"/issues/1/timeline") == 0


def test_a_stored_run_joins_a_pr_a_later_wider_collect_brings_in(world: World, tmp_path: Path) -> None:
    basic_world(world)
    narrow = datetime(2026, 11, 11, tzinfo=timezone.utc)
    run_collect(world, tmp_path, since=narrow)
    assert next(r for r in table(tmp_path, "runs") if r["id"] == 102)["pr_number"] is None

    world.calls.clear()
    run_collect(world, tmp_path, since=SINCE)

    assert next(r for r in table(tmp_path, "runs") if r["id"] == 102)["pr_number"] == 3
    assert world.count(r"/runs/102/attempts/1/jobs") == 0


# -- tables hold only allowlisted fields -------------------------------------------------------


def test_no_table_holds_a_field_outside_its_allowlist_or_any_dropped_text(world: World, tmp_path: Path) -> None:
    run_collect(basic_world(world), tmp_path)

    for name in cm.TABLES:
        for record in table(tmp_path, name):
            assert cm.outside_allowlist(name, record) == [], name
        text = (tmp_path / f"{name}.jsonl").read_text()
        for dropped in ("synthetic title", "synthetic body", "synthetic message", "synthetic commit message",
                        "a@example.invalid", "synthetic-runner", "user-a" if name != "timeline_events" else "none"):
            assert dropped not in text, (name, dropped)


def test_no_table_stores_a_runner_class_or_a_sha_outcome() -> None:
    stored = {field for fields in cm.FIELDS.values() for field in fields}
    assert not {"runner_class", "outcome", "sha_outcome", "code_pr"} & stored
    assert "labels" in cm.FIELDS["jobs"]


def test_a_record_outside_the_allowlist_is_refused_on_write(tmp_path: Path) -> None:
    record = cm.fact_record(SLUG, "x", 1, "test", ts(1))
    record["title"] = "synthetic title"
    with pytest.raises(cm.CollectError, match="allowlist"):
        cm.merge_table(tmp_path, "facts", [record])


# -- schema versions ---------------------------------------------------------------------------


def test_collect_refuses_a_table_with_a_newer_schema_version(world: World, tmp_path: Path) -> None:
    run_collect(basic_world(world), tmp_path)
    stored = table(tmp_path, "prs")
    stored[0]["schema_version"] = cm.SCHEMA_VERSION + 1
    (tmp_path / "prs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in stored))

    with pytest.raises(cm.TableError, match="Update the coding-standards plugin"):
        run_collect(world, tmp_path)


def test_collect_migrates_every_kept_record_and_recomputes_derived_fields(world: World, tmp_path: Path,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    run_collect(basic_world(world), tmp_path)
    stored = table(tmp_path, "runs")
    for record in stored:
        record["pr_number"] = 999
    cm.write_table(tmp_path, "runs", stored)

    monkeypatch.setattr(cm, "SCHEMA_VERSION", 2)
    monkeypatch.setitem(cm.MIGRATIONS, 1, lambda record: {**record, "added_in_two": True})
    world.runs = []
    run_collect(world, tmp_path)

    runs = table(tmp_path, "runs")
    assert len(runs) == 3 and all(r["schema_version"] == 2 and r["added_in_two"] for r in runs)
    assert {r["id"]: r["pr_number"] for r in runs} == {100: 1, 101: 2, 102: 3}


def test_collect_keeps_a_field_an_older_script_does_not_know_on_a_kept_record(world: World, tmp_path: Path) -> None:
    run_collect(basic_world(world), tmp_path)
    stored = table(tmp_path, "runs")
    stored[0]["added_later"] = "kept"
    cm.write_table(tmp_path, "runs", stored)

    world.runs = []
    run_collect(world, tmp_path)

    assert any(r.get("added_later") == "kept" for r in table(tmp_path, "runs"))


# -- jobs and attempts -------------------------------------------------------------------------


def rerun_world(world: World, collect_attempt_one: bool = True) -> None:
    run2, run1 = fixture("rerun_run_attempt2.json"), fixture("rerun_run_attempt1.json")
    world.runs = [run2]
    world.attempt_runs[(run1["id"], 1)] = run1
    world.jobs[(run1["id"], 1)] = fixture("rerun_jobs_attempt1.json")["jobs"]
    world.jobs[(run2["id"], 2)] = fixture("rerun_jobs_attempt2.json")["jobs"]
    if not collect_attempt_one:
        world.gone = {f"/runs/{run1['id']}/attempts/1"}


def test_a_failed_jobs_rerun_that_repeats_attempt_one_jobs_keeps_every_row_and_flags_the_copies(
        world: World, tmp_path: Path) -> None:
    run2 = fixture("rerun_run_attempt2.json")
    rerun_world(world)
    since = datetime.fromisoformat(run2["created_at"].replace("Z", "+00:00")) - timedelta(days=1)
    run_collect(world, tmp_path, since=since, until=since + timedelta(days=3), now=since + timedelta(days=3))

    jobs = table(tmp_path, "jobs")
    attempt_one = [j for j in jobs if j["attempt"] == 1]
    attempt_two = [j for j in jobs if j["attempt"] == 2]
    assert len(attempt_one) == 6 and len(attempt_two) == 6
    assert len({cm.record_key("jobs", j) for j in jobs}) == 12
    assert {j["name"] for j in attempt_two if j["carried_over"]} == {"lint", "docs", "unit (linux)"}
    assert not any(j["carried_over"] for j in attempt_one)
    assert {j["name"] for j in attempt_two} == {j["name"] for j in attempt_one}
    assert {j["id"] for j in attempt_two}.isdisjoint({j["id"] for j in attempt_one})


def test_a_carried_over_row_is_flagged_when_its_attempt_one_rows_were_never_collected(
        world: World, tmp_path: Path) -> None:
    run2 = fixture("rerun_run_attempt2.json")
    rerun_world(world, collect_attempt_one=False)
    since = datetime.fromisoformat(run2["created_at"].replace("Z", "+00:00")) - timedelta(days=1)

    stats = run_collect(world, tmp_path, since=since, until=since + timedelta(days=3), now=since + timedelta(days=3))

    assert stats["gone"] == 1
    assert {j["attempt"] for j in table(tmp_path, "jobs")} == {2}
    assert {j["name"] for j in table(tmp_path, "jobs") if j["carried_over"]} == {"lint", "docs", "unit (linux)"}


def test_a_run_created_before_since_and_rerun_inside_the_range_is_listed_and_its_new_attempt_fetched(
        world: World, tmp_path: Path) -> None:
    created = ts(2, 1)
    world.runs = [raw_run(200, created, attempt=2, updated=ts(14, 1))]
    world.attempt_runs[(200, 1)] = raw_run(200, created, attempt=1, conclusion="failure")
    world.jobs[(200, 1)] = [raw_job(2001, 200, 1, started=created)]
    world.jobs[(200, 2)] = [raw_job(2002, 200, 2, started=ts(14, 1))]
    since = datetime(2026, 11, 10, tzinfo=timezone.utc)

    run_collect(world, tmp_path, since=since)

    assert {(r["id"], r["attempt"]) for r in table(tmp_path, "runs")} == {(200, 1), (200, 2)}
    assert world.count(r"actions/runs\?created=2026-10-11T00:00:00Z\.\.") == 1


# -- listing windows ---------------------------------------------------------------------------


def test_a_window_whose_total_count_is_above_the_cap_is_split(world: World, tmp_path: Path) -> None:
    world.runs = [raw_run(300 + i, ts(3 + i, 1), sha=f"{i:040x}") for i in range(6)]
    for run in world.runs:
        world.jobs[(run["id"], 1)] = []
    span = lambda lo, hi: (datetime.strptime(hi, "%Y-%m-%dT%H:%M:%SZ") - datetime.strptime(lo, "%Y-%m-%dT%H:%M:%SZ")).days
    world.total_override = lambda lo, hi, real: 1500 if span(lo, hi) > 5 else real

    run_collect(world, tmp_path, since=datetime(2026, 11, 12, tzinfo=timezone.utc))

    assert world.count(r"actions/runs\?created=") > 2
    assert len(table(tmp_path, "runs")) == 6


def test_a_silently_empty_page_is_never_taken_as_the_end(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.runs = [raw_run(400 + i, ts(5, 1, i)) for i in range(150)]
    original = world.__call__

    def lossy(args: list[str]) -> Any:
        if "page=2" in args[1] and "actions/runs?created" in args[1]:
            return {"total_count": 150, "workflow_runs": []}
        return original(args)

    monkeypatch.setattr(cm, "gh_json", lossy)

    with pytest.raises(cm.CollectError, match="empty"):
        cm.list_window(SLUG, datetime(2026, 11, 5, tzinfo=timezone.utc), datetime(2026, 11, 6, tzinfo=timezone.utc))


def test_a_window_whose_ids_fall_short_of_total_count_stops_the_collect(world: World) -> None:
    world.runs = [raw_run(500 + i, ts(5, 1, i)) for i in range(3)]
    world.total_override = lambda lo, hi, real: real + 1

    with pytest.raises(cm.CollectError, match="total_count"):
        cm.list_window(SLUG, datetime(2026, 11, 5, tzinfo=timezone.utc), datetime(2026, 11, 6, tzinfo=timezone.utc))


def test_one_second_holding_more_than_the_cap_is_an_error(world: World) -> None:
    world.total_override = lambda lo, hi, real: 2000
    second = datetime(2026, 11, 5, 1, tzinfo=timezone.utc)

    with pytest.raises(cm.CollectError, match="one listing can page"):
        cm.list_window(SLUG, second, second)


def test_a_window_is_capped_at_the_start_of_the_listing_so_later_runs_do_not_fail_the_count(
        world: World, tmp_path: Path) -> None:
    world.runs = [raw_run(600, ts(19, 1)), raw_run(601, ts(21, 1))]
    for run in world.runs:
        world.jobs[(run["id"], 1)] = []

    run_collect(world, tmp_path, until=NOW + timedelta(days=30))

    assert {r["id"] for r in table(tmp_path, "runs")} == {600}
    assert not any(call.endswith("2026-12-20T12:00:00Z") for call in world.calls)


def test_a_rate_limited_call_waits_and_tries_again(monkeypatch: pytest.MonkeyPatch) -> None:
    replies = [pr_watch.GhError("HTTP 403: API rate limit exceeded"), {"ok": True}]
    waits: list[float] = []

    def flaky(args: list[str]) -> Any:
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(cm, "gh_json", flaky)
    monkeypatch.setattr(cm, "SLEEP", waits.append)

    assert cm.api("repos/x/y") == {"ok": True}
    assert waits == [60]


# -- timelines ---------------------------------------------------------------------------------


def test_a_timeline_commit_event_has_no_id_and_keys_by_its_sha() -> None:
    commit = next(e for e in fixture("timeline_three_then_one.json") if e["event"] == "committed")
    assert "id" not in commit

    record = cm.event_record(SLUG, 7, commit)

    assert record["event_key"] == commit["sha"] and record["event_id"] is None
    assert cm.record_key("timeline_events", record) == (SLUG, 7, "committed", commit["sha"])


def test_a_pr_with_more_than_250_commits_keeps_every_head_sha(world: World, tmp_path: Path) -> None:
    shas = [f"{i:040x}" for i in range(1, 301)]
    world.prs = [raw_pr(9, ts(5), ts(6), sha=shas[-1])]
    world.timelines = {9: [{"event": "committed", "sha": sha} for sha in shas]}

    run_collect(world, tmp_path)

    assert {e["sha"] for e in table(tmp_path, "timeline_events")} == set(shas)
    assert world.count(r"timeline.*page=3") == 1


def test_a_force_push_event_carries_only_the_sha_it_moved_to() -> None:
    event = next(e for e in fixture("timeline_force_push.json") if e["event"] == "head_ref_force_pushed")

    record = cm.event_record(SLUG, 1, event)

    assert record["sha"] == event["commit_id"]
    assert set(event) - {"event", "id", "actor", "created_at", "commit_id"} == set()
    assert set(record) == set(cm.FIELDS["timeline_events"])


def test_a_prs_first_head_sha_comes_from_its_earliest_pr_event_run_not_from_its_timeline() -> None:
    timeline = fixture("timeline_three_then_one.json")
    commits = [e for e in timeline if e["event"] == "committed"]
    runs = [cm.run_record(SLUG, r) for r in fixture("runs_three_then_one.json")["workflow_runs"]]
    pr = fixture("pr_three_then_one.json")

    assert len(commits) == 4
    assert all(cm.event_record(SLUG, pr["number"], c)["created_at"] is None for c in commits)
    first = cm.first_head_sha(runs)
    assert first == commits[2]["sha"]
    assert first != pr["head"]["sha"]
    assert cm.first_head_sha([r for r in runs if r["event"] == "push"]) is None


# -- the run-to-PR join ------------------------------------------------------------------------


def pr_rec(number: int, created: str, closed: str | None = None, head_repo: str | None = SLUG, ref: str = "topic",
           sha: str = "a" * 40) -> dict[str, Any]:
    return cm.pr_record(SLUG, raw_pr(number, created, closed or created, "closed" if closed else "open",
                                     head_repo=head_repo, ref=ref, sha=sha))


def commit_events(number: int, *shas: str) -> list[dict[str, Any]]:
    return [cm.event_record(SLUG, number, {"event": "committed", "sha": sha}) for sha in shas]


def joined(runs: list[dict[str, Any]], prs: list[dict[str, Any]], timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records = [cm.run_record(SLUG, r) for r in runs]
    cm.join_runs(records, prs, timeline)
    return records


def test_a_run_whose_pull_requests_array_names_a_pr_joins_it() -> None:
    [run] = joined([raw_run(1, ts(5, 1), pulls=[44], sha="f" * 40)], [pr_rec(3, ts(5))], [])

    assert (run["pr_number"], run["pr_join"]) == (44, "array")


def test_a_fork_pr_from_main_claims_no_default_branch_push_schedule_or_comment_run() -> None:
    fork = pr_rec(5, ts(5), head_repo="fork-owner/example-repo", ref="main", sha="b" * 40)
    runs = [raw_run(i, ts(6), event=event, branch="main", sha="b" * 40)
            for i, event in enumerate(("push", "schedule", "issue_comment"), 1)]
    runs.append(raw_run(10, ts(6), event="pull_request", branch="main", sha="b" * 40, head_repo="fork-owner/example-repo"))

    result = {r["id"]: r for r in joined(runs, [fork], commit_events(5, "b" * 40))}

    assert [result[i]["pr_number"] for i in (1, 2, 3)] == [None, None, None]
    assert (result[10]["pr_number"], result[10]["pr_join"]) == (5, "head_sha")


def test_a_sha_reused_by_a_closed_pr_and_a_later_pr_joins_only_the_pr_whose_window_holds_the_run() -> None:
    early = pr_rec(1, ts(1), ts(3))
    late = pr_rec(2, ts(10))
    timeline = commit_events(1, "c" * 40) + commit_events(2, "c" * 40)
    runs = [raw_run(1, ts(2, 1), sha="c" * 40), raw_run(2, ts(11, 1), sha="c" * 40),
            raw_run(3, ts(5, 1), sha="c" * 40)]

    result = {r["id"]: r["pr_number"] for r in joined(runs, [early, late], timeline)}

    assert result == {1: 1, 2: 2, 3: None}


def test_a_merge_group_run_joins_the_pr_its_queue_branch_names() -> None:
    branch = "gh-readonly-queue/main/pr-77-" + "d" * 40
    [run] = joined([raw_run(1, ts(5), event="merge_group", branch=branch, sha="e" * 40)], [pr_rec(77, ts(4))], [])

    assert (run["pr_number"], run["pr_join"]) == (77, "merge_queue")


def test_the_pull_request_target_fixture_has_the_fields_the_join_trusts_and_joins_by_sha() -> None:
    raw = fixture("pull_request_target_run.json")
    raw_pull = fixture("pr_fork_target.json")

    assert raw["event"] == "pull_request_target"
    assert raw["pull_requests"] == []
    assert raw["head_sha"] == raw_pull["head"]["sha"]
    assert raw["head_repository"]["full_name"] != raw["repository"]["full_name"]
    assert raw["head_repository"]["full_name"] == raw_pull["head"]["repo"]["full_name"]
    [run] = joined([raw], [cm.pr_record(SLUG, raw_pull)], [])
    assert (run["pr_number"], run["pr_join"]) == (raw_pull["number"], "head_sha")


def test_a_sha_a_force_push_removed_from_the_timeline_still_joins_by_head_repo_and_branch() -> None:
    pr = pr_rec(8, ts(5), head_repo="fork-owner/example-repo", ref="topic", sha="1" * 40)
    gone = raw_run(1, ts(5, 1), sha="9" * 40, head_repo="fork-owner/example-repo")
    other = raw_run(2, ts(5, 1), sha="9" * 40, head_repo="other-owner/example-repo")

    result = {r["id"]: (r["pr_number"], r["pr_join"]) for r in joined([gone, other], [pr], commit_events(8, "1" * 40))}

    assert result == {1: (8, "head_branch"), 2: (None, None)}


def test_a_pr_whose_head_repo_was_deleted_joins_by_branch_and_window() -> None:
    pr = pr_rec(9, ts(5), ts(8), head_repo=None, ref="topic")
    inside = raw_run(1, ts(6), sha="7" * 40, head_repo=None)
    outside = raw_run(2, ts(9), sha="7" * 40, head_repo=None)

    result = {r["id"]: (r["pr_number"], r["pr_join"]) for r in joined([inside, outside], [pr], [])}

    assert result == {1: (9, "branch_window"), 2: (None, None)}


def test_a_run_two_prs_could_claim_goes_to_one_and_names_both() -> None:
    a, b = pr_rec(1, ts(1), sha="a" * 40), pr_rec(2, ts(2), sha="a" * 40)

    [run] = joined([raw_run(1, ts(3), sha="a" * 40)], [a, b], [])

    assert run["pr_number"] == 2 and run["pr_candidates"] == [1, 2]


# -- runner classes and required checks --------------------------------------------------------


@pytest.mark.parametrize(("labels", "expected"), [
    (["ubuntu-latest"], "linux"),
    (["ubuntu-24.04-arm"], "linux"),
    (["macos-15"], "macos"),
    (["macos-14-xlarge"], "macos"),
    (["windows-2022"], "windows"),
    (["self-hosted", "macOS", "ARM64"], "self-hosted-macos"),
    (["self-hosted", "gpu"], "self-hosted-unknown"),
    ([], "unknown"),
])
def test_runner_class_comes_from_labels_and_never_from_the_job_name(labels: list[str], expected: str) -> None:
    assert cm.runner_class(labels) == expected


def test_runner_class_ignores_a_job_name_that_names_another_os() -> None:
    job = cm.job_record(SLUG, raw_job(1, 1, 1, name="unit (windows)", labels=["ubuntu-latest"]))

    assert cm.runner_class(job["labels"]) == "linux"


def test_required_checks_match_jobs_by_check_run_name_including_matrix_and_reusable_names() -> None:
    names = ["test (macos-latest)", "test (ubuntu-latest)", "caller / build", "build", "test"]
    jobs = [{"name": n} for n in names]

    assert [j["name"] for j in cm.jobs_for_check("test (macos-latest)", jobs)] == ["test (macos-latest)"]
    assert [j["name"] for j in cm.jobs_for_check("caller / build", jobs)] == ["caller / build"]
    assert [j["name"] for j in cm.jobs_for_check("build", jobs)] == ["build"]
    assert cm.jobs_for_check("test (windows-latest)", jobs) == []


# -- facts -------------------------------------------------------------------------------------


def fact(out: Path, name: str) -> dict[str, Any]:
    return next(r for r in table(out, "facts") if r["fact"] == name)


def test_the_branch_endpoint_fixture_shows_required_status_checks_and_collect_reads_them(world: World,
                                                                                         tmp_path: Path) -> None:
    body = fixture("branch_protected.json")
    assert body["protection"]["required_status_checks"]["contexts"]

    run_collect(world, tmp_path)

    value = fact(tmp_path, "required_checks")["value"]
    assert value["status"] == "read"
    assert value["checks"] == sorted(body["protection"]["required_status_checks"]["contexts"])


def test_facts_keep_unreadable_apart_from_none(world: World, tmp_path: Path) -> None:
    world.branch = {"name": "main", "protected": False, "protection": {"enabled": False,
                                                                       "required_status_checks": {"contexts": []}}}
    run_collect(world, tmp_path)
    assert fact(tmp_path, "required_checks")["value"]["status"] == "none"

    world.branch = pr_watch.GhError("HTTP 404: Not Found")
    run_collect(world, tmp_path)
    assert fact(tmp_path, "required_checks")["value"]["status"] == "unreadable"


def test_one_unreadable_source_makes_the_gate_unreadable_even_when_the_other_returns_checks(
        world: World, tmp_path: Path) -> None:
    world.rules = [{"type": "required_status_checks",
                    "parameters": {"required_status_checks": [{"context": "from-rules"}]}}]
    world.branch = pr_watch.GhError("HTTP 403: Forbidden")

    run_collect(world, tmp_path)

    value = fact(tmp_path, "required_checks")["value"]
    assert value["status"] == "unreadable" and value["checks"] is None

    world.branch = fixture("branch_protected.json")
    world.rules = pr_watch.GhError("HTTP 403: Forbidden")
    run_collect(world, tmp_path)
    assert fact(tmp_path, "required_checks")["value"]["status"] == "unreadable"


def test_the_override_file_replaces_a_fact_and_names_itself_as_the_source(world: World, tmp_path: Path) -> None:
    world.branch = pr_watch.GhError("HTTP 404: Not Found")

    run_collect(world, tmp_path, override={"required_checks": ["gate"], "runner_cap": 5})

    assert fact(tmp_path, "required_checks")["value"] == {"status": "read", "checks": ["gate"], "unreadable": []}
    assert fact(tmp_path, "required_checks")["source"] == "override:test.json"
    assert fact(tmp_path, "runner_cap")["value"] == 5


def test_an_unknown_override_key_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "override.json"
    path.write_text(json.dumps({"requird_checks": []}))

    with pytest.raises(cm.CollectError, match="unknown keys"):
        cm.load_override(path)


def test_workflow_changes_are_dated_by_the_merge_that_reached_the_default_branch(
        world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = world.__call__

    def routed(args: list[str]) -> Any:
        path = args[1]
        if path.startswith(f"repos/{SLUG}/commits?"):
            return [{"sha": "w" * 40, "commit": {"committer": {"date": ts(2)}}}]
        if path == f"repos/{SLUG}/commits/{'w' * 40}":
            return {"files": [{"filename": ".github/workflows/ci.yml"}, {"filename": "README.md"}]}
        if path == f"repos/{SLUG}/commits/{'w' * 40}/pulls":
            return [{"merged_at": ts(9)}]
        return original(args)

    monkeypatch.setattr(cm, "gh_json", routed)

    run_collect(world, tmp_path)

    [change] = fact(tmp_path, "workflow_changes")["value"]
    assert change == {"sha": "w" * 40, "paths": [".github/workflows/ci.yml"], "reached_at": ts(9), "via": "pull"}


def workflow_commits_route(world: World, monkeypatch: pytest.MonkeyPatch, commits: dict[str, str]) -> None:
    """Serve workflow-file commits to the listing, honoring its `since` the way the API does."""
    original = world.__call__

    def routed(args: list[str]) -> Any:
        path = args[1]
        if path.startswith(f"repos/{SLUG}/commits?"):
            since = re.search(r"since=([^&]+)", path).group(1)
            return [{"sha": sha, "commit": {"committer": {"date": date}}} for sha, date in commits.items()
                    if date >= since]
        match = re.match(rf"repos/{SLUG}/commits/(\w+)$", path)
        if match and match.group(1) in commits:
            return {"files": [{"filename": ".github/workflows/ci.yml"}]}
        if re.match(rf"repos/{SLUG}/commits/\w+/pulls$", path):
            return []
        return original(args)

    monkeypatch.setattr(cm, "gh_json", routed)


def test_a_narrower_recollect_keeps_the_workflow_changes_an_earlier_one_listed(
        world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workflow_commits_route(world, monkeypatch, {"old" + "0" * 37: "2026-10-05T00:00:00Z", "new" + "0" * 37: ts(18)})
    run_collect(world, tmp_path, since=SINCE)
    assert len(fact(tmp_path, "workflow_changes")["value"]) == 2

    run_collect(world, tmp_path, since=datetime(2026, 11, 15, tzinfo=timezone.utc))

    assert {c["sha"] for c in fact(tmp_path, "workflow_changes")["value"]} == {"old" + "0" * 37, "new" + "0" * 37}


@pytest.mark.parametrize("child", ["jobs", "steps", "timeline_events", "trees"])
def test_a_child_row_missing_a_field_sends_its_parent_to_be_fetched_again(
        world: World, tmp_path: Path, child: str) -> None:
    basic_world(world)
    run_collect(world, tmp_path)
    rows = table(tmp_path, child)
    victim = {"jobs": "labels", "steps": "name", "timeline_events": "actor", "trees": "parents"}[child]
    for row in rows:
        del row[victim]
    cm.write_table(tmp_path, child, rows)

    world.calls.clear()
    run_collect(world, tmp_path)

    fetched = {"jobs": r"/runs/100/attempts/1/jobs", "steps": r"/runs/100/attempts/1/jobs",
               "timeline_events": r"/issues/1/timeline", "trees": r"/git/commits/"}[child]
    assert world.count(fetched) > 0
    assert all(victim in row for row in table(tmp_path, child))


# -- command line ------------------------------------------------------------------------------


def test_collect_help_names_the_flags(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        cm.main(["collect", "--help"])

    assert stop.value.code == 0
    out = capsys.readouterr().out
    assert "--out" in out and "--since" in out and "--override" in out


def test_main_reports_an_error_as_json_and_exits_nonzero(world: World, tmp_path: Path,
                                                         capsys: pytest.CaptureFixture[str]) -> None:
    code = cm.main(["--repo", SLUG, "collect", "--out", str(tmp_path), "--since", "not-a-date"])

    assert code == 1
    assert "cannot read the date" in json.loads(capsys.readouterr().err)["error"]


# -- collect: the collected range --------------------------------------------------------------


def test_collect_records_the_ranges_it_covered_and_joins_the_ones_that_overlap(world: World, tmp_path: Path) -> None:
    basic_world(world)
    run_collect(world, tmp_path, since=datetime(2026, 11, 1, tzinfo=timezone.utc),
                until=datetime(2026, 11, 10, tzinfo=timezone.utc))
    run_collect(world, tmp_path, since=datetime(2026, 11, 8, tzinfo=timezone.utc),
                until=datetime(2026, 11, 15, tzinfo=timezone.utc))
    run_collect(world, tmp_path, since=datetime(2026, 11, 18, tzinfo=timezone.utc),
                until=datetime(2026, 11, 19, tzinfo=timezone.utc))

    fact = next(r for r in table(tmp_path, "facts") if r["fact"] == "collected_range")
    assert fact["value"] == [{"since": "2026-11-01T00:00:00Z", "until": "2026-11-15T00:00:00Z"},
                             {"since": "2026-11-18T00:00:00Z", "until": "2026-11-19T00:00:00Z"}]
    assert fact["source"] == "collect"


def test_two_collectors_covering_different_ranges_lose_neither_range(world: World, tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    basic_world(world)
    real = cm.workflow_changes
    nested = {"done": False}

    def racing(*args: Any, **kwargs: Any) -> Any:
        if not nested["done"]:
            nested["done"] = True
            run_collect(world, tmp_path, since=datetime(2026, 11, 15, tzinfo=timezone.utc),
                        until=datetime(2026, 11, 16, tzinfo=timezone.utc))
        return real(*args, **kwargs)

    monkeypatch.setattr(cm, "workflow_changes", racing)
    run_collect(world, tmp_path, since=datetime(2026, 11, 1, tzinfo=timezone.utc),
                until=datetime(2026, 11, 3, tzinfo=timezone.utc))

    fact = next(r for r in table(tmp_path, "facts") if r["fact"] == "collected_range")
    assert fact["value"] == [{"since": "2026-11-01T00:00:00Z", "until": "2026-11-03T00:00:00Z"},
                             {"since": "2026-11-15T00:00:00Z", "until": "2026-11-16T00:00:00Z"}]


# -- analyze: building tables by hand ----------------------------------------------------------

ANCHOR = datetime(2026, 11, 29, tzinfo=timezone.utc)
MAC = ["macos-14"]
LINUX = ["ubuntu-latest"]


def ago(days: int, hours: int = 0) -> str:
    return cm.iso(ANCHOR - timedelta(days=days) + timedelta(hours=hours))


def tree_rec(sha: str, tree: str, parent: str) -> dict[str, Any]:
    return cm.tree_record(SLUG, sha, {"tree": {"sha": tree}, "parents": [{"sha": parent}]})


class Built:
    """Tables written by hand, so every expected figure in a test is worked out from these rows."""

    def __init__(self, checks: tuple[str, ...] = ("build",), costly: tuple[str, ...] = ("macos",),
                 cap: int | None = None, collected: Any = "wide") -> None:
        self.rows: dict[str, list[dict[str, Any]]] = {name: [] for name in cm.TABLES}
        self.next_job = 1000
        self.fact("default_branch", "main")
        self.fact("required_checks", {"status": "read" if checks else "none", "checks": list(checks),
                                      "unreadable": []})
        if costly:
            self.fact("costly_runner_classes", list(costly))
        if cap:
            self.fact("runner_cap", cap)
        self.fact("workflow_changes", [])
        if collected == "wide":
            collected = [{"since": "2026-01-01T00:00:00Z", "until": "2026-12-31T00:00:00Z"}]
        if collected is not None:
            self.fact("collected_range", collected, source="collect")

    def fact(self, name: str, value: Any, source: str = "api:test") -> None:
        self.rows["facts"] = [r for r in self.rows["facts"] if r["fact"] != name]
        self.rows["facts"].append(cm.fact_record(SLUG, name, value, source, "2026-11-28T00:00:00Z"))

    def pr(self, number: int, created: str, merged: str | None = None, state: str | None = None,
           head: str | None = None, merge_sha: str | None = None) -> dict[str, Any]:
        state = state or ("closed" if merged else "open")
        record = cm.pr_record(SLUG, raw_pr(number, created, merged or created, state, merged=merged,
                                           sha=head or f"{number:040x}"))
        if merge_sha:
            record["merge_commit_sha"] = merge_sha
        self.rows["prs"].append(record)
        return record

    def run(self, run_id: int, pr: int | None, created: str, sha: str, attempt: int = 1, event: str = "pull_request",
            conclusion: str | None = "success", path: str = "ci.yml", branch: str = "topic") -> dict[str, Any]:
        raw = raw_run(run_id, created, event=event, sha=sha, branch=branch, attempt=attempt, conclusion=conclusion)
        raw["path"] = f".github/workflows/{path}"
        record = cm.run_record(SLUG, raw)
        record["pr_number"], record["pr_join"] = pr, ("array" if pr else None)
        self.rows["runs"].append(record)
        return record

    def job(self, run_id: int, name: str, created: str, started: str | None = None, completed: str | None = None,
            attempt: int = 1, labels: list[str] | None = None, conclusion: str | None = "success",
            carried: bool | None = False, steps: bool = True) -> dict[str, Any]:
        self.next_job += 1
        started = started or created
        raw = raw_job(self.next_job, run_id, attempt, name, started=started, labels=labels or LINUX)
        raw.update({"created_at": created, "completed_at": completed or started, "conclusion": conclusion})
        record = cm.job_record(SLUG, raw)
        record["carried_over"] = carried
        self.rows["jobs"].append(record)
        if steps:
            self.rows["steps"].extend(cm.step_records(SLUG, raw))
        return record

    def write(self, out: Path) -> Path:
        for name, records in self.rows.items():
            cm.write_table(out, name, records)
        return out


def run_analyze(b: Built, out: Path, override: dict[str, Any] | None = None, anchor: datetime = ANCHOR) -> dict[str, Any]:
    b.write(out)
    return cm.analyze(out, SLUG, anchor, override or {}, "override:test.json" if override else "")


def hand_scenario(b: Built) -> Built:
    """Three merged PRs. Every expected figure in the tests below was worked out from these rows.

    PR 1 is a code PR. Run 11 failed on attempt 1 and passed on attempt 2. It ran macOS jobs of 10
    and 20 minutes, each queued for 2 minutes. Attempt 2 also lists a carried-over macOS job of 7
    minutes that must not count. Run 12 is a Linux-only lint run. Its merge commit was tested again by
    a 5-minute macOS push job on main. A 99-minute push job on a branch other than main must not count.

    PR 2 is a code PR. Run 21 failed. Its two macOS jobs overlap, 30 minutes queued 0 seconds and
    15 minutes queued 300 seconds. Its merge commit was tested again by a 12-minute macOS push job.

    PR 3 touched only docs. Run 31 ran one 4-minute Linux job. It has no push run.
    """
    b.pr(1, ts(10, 8), merged=ts(10, 13), head="1" * 40, merge_sha="b" * 40)
    b.run(11, 1, ts(10, 9), "1" * 40, attempt=1, conclusion="failure")
    b.run(11, 1, ts(10, 9), "1" * 40, attempt=2, conclusion="success")
    b.job(11, "mac", ts(10, 9, 58), ts(10, 10, 0), ts(10, 10, 10), attempt=1, labels=MAC)
    b.job(11, "mac", ts(10, 10, 58), ts(10, 11, 0), ts(10, 11, 20), attempt=2, labels=MAC)
    b.job(11, "mac-extra", ts(10, 10, 0), ts(10, 10, 0), ts(10, 10, 7), attempt=2, labels=MAC, carried=True)
    b.run(12, 1, ts(10, 9), "1" * 40, path="lint.yml")
    b.job(12, "lint", ts(10, 9, 0), ts(10, 9, 0), ts(10, 9, 5), labels=LINUX)
    b.run(13, None, ts(11, 1), "b" * 40, event="push", branch="main")
    b.job(13, "mac", ts(11, 1, 0), ts(11, 1, 0), ts(11, 1, 5), labels=MAC)
    b.run(14, None, ts(12, 1), "b" * 40, event="push", branch="topic")
    b.job(14, "mac", ts(12, 1, 0), ts(12, 1, 0), ts(12, 2, 39), labels=MAC)

    b.pr(2, ts(10, 8), merged=ts(10, 15), head="2" * 40, merge_sha="c" * 40)
    b.run(21, 2, ts(10, 12), "2" * 40, conclusion="failure")
    b.job(21, "mac", ts(10, 12, 0), ts(10, 12, 0), ts(10, 12, 30), labels=MAC)
    b.job(21, "mac", ts(10, 12, 5), ts(10, 12, 10), ts(10, 12, 25), labels=MAC)
    b.run(22, None, ts(13, 1), "c" * 40, event="push", branch="main")
    b.job(22, "mac", ts(13, 1, 0), ts(13, 1, 0), ts(13, 1, 12), labels=MAC)

    b.pr(3, ts(10, 9), merged=ts(10, 10), head="3" * 40, merge_sha="d" * 40)
    b.run(31, 3, ts(10, 9, 30), "3" * 40)
    b.job(31, "docs", ts(10, 9, 30), ts(10, 9, 30), ts(10, 9, 34), labels=LINUX)

    b.rows["trees"] += [
        tree_rec("1" * 40, "tree-1", "base-1"), tree_rec("b" * 40, "tree-1", "base-1"),
        tree_rec("2" * 40, "tree-2", "base-2"), tree_rec("c" * 40, "tree-2-merged", "base-2"),
    ]
    return b


def stat(n: int, low: float, median: float, mean: float, p90: float, high: float) -> dict[str, Any]:
    return {"n": n, "min": low, "median": median, "mean": mean, "p90": p90, "max": high}


# -- analyze: figures and the code split -------------------------------------------------------


def test_the_statistics_match_a_fixture_whose_expected_values_were_worked_out_by_hand(tmp_path: Path) -> None:
    report = run_analyze(hand_scenario(Built(cap=4)), tmp_path)

    code, docs = report["stats"]["code"], report["stats"]["docs_only"]
    assert (code["prs"], docs["prs"]) == (2, 1)
    assert code["runs"] == stat(2, 1, 1.5, 1.5, 2, 2)
    assert code["reruns"] == stat(2, 0, 0.5, 0.5, 1, 1)
    assert code["failed_runs"] == stat(2, 0, 0.5, 0.5, 1, 1)
    assert code["cancelled_runs"] == stat(2, 0, 0, 0, 0, 0)
    assert code["job_executions"] == stat(2, 2, 2, 2, 2, 2)
    assert code["job_minutes"] == stat(2, 30, 37.5, 37.5, 45, 45)
    assert code["queue_seconds"] == stat(2, 120, 135, 135, 150, 150)
    assert code["peak_concurrency"] == stat(2, 1, 1.5, 1.5, 2, 2)
    assert code["cap_occupancy"] == stat(2, 0.25, 0.375, 0.375, 0.5, 0.5)
    assert code["push_job_minutes"] == stat(2, 5, 8.5, 8.5, 12, 12)
    assert docs["runs"] == stat(1, 1, 1, 1, 1, 1)
    assert docs["job_executions"] == stat(1, 0, 0, 0, 0, 0)
    assert docs["queue_seconds"]["n"] == 0 and docs["queue_seconds"]["median"] is None
    assert docs["push_job_minutes"] == stat(1, 0, 0, 0, 0, 0)


def test_the_p90_is_the_nearest_rank() -> None:
    assert cm.summarize(list(range(1, 11)))["p90"] == 9
    assert cm.summarize(list(range(1, 12)))["p90"] == 10
    assert cm.summarize([4])["p90"] == 4
    assert cm.summarize([1, 2, 3, 4])["median"] == 2.5


def test_execution_and_job_minute_counts_skip_carried_over_rows_but_pass_evaluation_reads_them(tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ts(10, 8), merged=ts(10, 13))
    sha = f"{1:040x}"
    b.run(1, 1, ts(10, 9), sha, attempt=1, conclusion="failure")
    b.run(1, 1, ts(10, 9), sha, attempt=2, conclusion="success")
    b.job(1, "build", ts(10, 9), ts(10, 9), ts(10, 9, 10), attempt=1, labels=MAC)
    b.job(1, "extra", ts(10, 9), ts(10, 9), ts(10, 9, 20), attempt=1, labels=MAC, conclusion="failure")
    b.job(1, "build", ts(10, 9), ts(10, 9), ts(10, 9, 10), attempt=2, labels=MAC, carried=True)
    b.job(1, "extra", ts(10, 11), ts(10, 11), ts(10, 11, 5), attempt=2, labels=MAC)
    b.write(tmp_path)
    data = cm.Data(tmp_path, SLUG)
    ctx = cm.Context(data, cm.resolve_facts(data.fact_rows, {}, ""))

    figures = cm.pr_metrics(ctx, data.prs[1])
    outcome, _ = cm.sha_outcome(cm.latest_per_run(data.runs_of_pr[1]), data, ctx.gate)

    assert figures["job_executions"] == 3
    assert figures["job_minutes"] == 10 + 20 + 5
    assert outcome == "pass"


def test_a_sha_whose_required_checks_passed_while_another_job_failed_and_was_rerun_is_a_pass_with_a_rerun(
        tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ts(10, 8), merged=ts(10, 13))
    sha = f"{1:040x}"
    b.run(1, 1, ts(10, 9), sha, attempt=1, conclusion="failure")
    b.run(1, 1, ts(10, 9), sha, attempt=2, conclusion="success")
    b.job(1, "build", ts(10, 9), labels=MAC, attempt=1)
    b.job(1, "extra", ts(10, 9), labels=MAC, attempt=1, conclusion="failure")
    b.job(1, "build", ts(10, 9), labels=MAC, attempt=2, carried=True)
    b.job(1, "extra", ts(10, 11), labels=MAC, attempt=2)
    b.write(tmp_path)
    data = cm.Data(tmp_path, SLUG)
    ctx = cm.Context(data, cm.resolve_facts(data.fact_rows, {}, ""))

    first_try, _ = cm.sha_outcome(cm.first_try_attempts(data.runs_of_pr[1])[0], data, ctx.gate)
    latest, _ = cm.sha_outcome(cm.latest_per_run(data.runs_of_pr[1]), data, ctx.gate)

    assert (first_try, latest) == ("pass", "pass")
    assert cm.pr_metrics(ctx, data.prs[1])["reruns"] == 1


def test_no_costly_mark_counts_every_class_and_prints_no_split(tmp_path: Path) -> None:
    report = run_analyze(hand_scenario(Built(costly=())), tmp_path)

    assert list(report["stats"]) == ["all"]
    assert report["stats"]["all"]["prs"] == 3
    assert any("costly_runner_classes" in note for note in report["notes"])
    assert report["stats"]["all"]["job_executions"]["max"] == 3
    assert report["first_try"]["status"] == "no_rate"
    assert report["first_try"]["override_key"] == "costly_runner_classes"


def code_numbers(out: Path, override: dict[str, Any]) -> set[int]:
    data = cm.Data(out, SLUG)
    ctx = cm.Context(data, cm.resolve_facts(data.fact_rows, override, "override:test.json"))
    return {number for number in data.prs if cm.is_code_pr(ctx, number)}


def test_an_override_file_changes_the_split_without_a_recollect_and_no_table_stores_the_status(
        tmp_path: Path) -> None:
    b = hand_scenario(Built(cap=4))
    before = run_analyze(b, tmp_path)
    stored = {name: (tmp_path / f"{name}.jsonl").read_bytes() for name in cm.TABLES}

    after = run_analyze(b, tmp_path, override={"costly_runner_classes": ["linux"], "runner_cap": 2})

    assert code_numbers(tmp_path, {}) == {1, 2}
    assert code_numbers(tmp_path, {"costly_runner_classes": ["linux"]}) == {1, 3}
    assert (before["stats"]["code"]["prs"], after["stats"]["code"]["prs"]) == (2, 2)
    assert before["stats"]["code"]["job_minutes"] != after["stats"]["code"]["job_minutes"]
    assert {name: (tmp_path / f"{name}.jsonl").read_bytes() for name in cm.TABLES} == stored
    used = {f["fact"]: f for f in after["facts"]}
    assert used["costly_runner_classes"]["source"] == "override:test.json"
    assert used["costly_runner_classes"]["value"] == ["linux"]
    assert used["runner_cap"]["value"] == 2
    assert used["default_branch"]["source"] == "api:test"
    assert used["default_branch"]["observed_at"] == "2026-11-28T00:00:00Z"


def test_a_costly_mark_given_only_in_the_override_file_splits_code_from_docs(tmp_path: Path) -> None:
    b = hand_scenario(Built(costly=()))

    report = run_analyze(b, tmp_path, override={"costly_runner_classes": ["macos"]})

    assert (report["stats"]["code"]["prs"], report["stats"]["docs_only"]["prs"]) == (2, 1)


def test_a_gate_override_changes_the_first_try_the_same_way(tmp_path: Path) -> None:
    b = Built(checks=("build",))
    add_code_pr(b, 1, ago(3), [("failure", [("build", "failure"), ("lint", "success")])])
    b.write(tmp_path)

    assert cm.analyze(tmp_path, SLUG, ANCHOR, {}, "")["first_try"]["numerator"] == 1
    overridden = cm.analyze(tmp_path, SLUG, ANCHOR, {"required_checks": ["lint"]}, "override:test.json")
    assert overridden["first_try"]["numerator"] == 0 and overridden["first_try"]["denominator"] == 1


def test_a_missing_runner_cap_reports_the_observed_peak_and_says_so(tmp_path: Path) -> None:
    report = run_analyze(hand_scenario(Built(cap=None)), tmp_path)

    assert report["runner"]["cap"] is None
    assert report["runner"]["observed_peak_concurrency"] == 2
    assert any("No runner cap was given" in note and "peak concurrency is 2" in note for note in report["notes"])
    assert report["stats"]["code"]["cap_occupancy"]["n"] == 0


def test_unreadable_protection_stops_analyze_with_an_error_naming_the_override_key(tmp_path: Path) -> None:
    b = Built()
    b.fact("required_checks", {"status": "unreadable", "checks": None, "unreadable": ["classic protection"]})
    b.write(tmp_path)

    with pytest.raises(cm.AnalyzeError, match="override key `required_checks`"):
        cm.analyze(tmp_path, SLUG, ANCHOR, {}, "")
    assert cm.analyze(tmp_path, SLUG, ANCHOR, {"required_checks": []}, "override:test.json")["required_checks"][
        "status"] == "none"


# -- analyze: the retested tree ----------------------------------------------------------------


def test_a_push_run_is_retested_not_retested_or_unknown_by_a_stated_rule(tmp_path: Path) -> None:
    report = run_analyze(hand_scenario(Built(cap=4)), tmp_path)
    by_pr = {r["pr"]: r["result"] for r in report["push_retests"]["runs"]}

    assert by_pr == {1: "retested", 2: "not_retested"}
    assert (report["push_retests"]["retested"], report["push_retests"]["not_retested"],
            report["push_retests"]["unknown"]) == (1, 1, 0)


def test_a_head_behind_the_base_reports_unknown_and_a_merge_group_tree_counts_as_tested(tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ts(10, 8), merged=ts(10, 13), head="1" * 40, merge_sha="b" * 40)
    b.run(11, None, ts(11, 1), "b" * 40, event="push", branch="main")
    b.rows["trees"] += [tree_rec("1" * 40, "tree-head", "old-base"), tree_rec("b" * 40, "tree-new", "new-base")]

    b.pr(2, ts(10, 8), merged=ts(10, 14), head="2" * 40, merge_sha="c" * 40)
    b.run(21, None, ts(12, 1), "c" * 40, event="push", branch="main")
    b.run(22, 2, ts(10, 13), "q" * 40, event="merge_group", branch="gh-readonly-queue/main/pr-2-" + "q" * 40)
    b.rows["trees"] += [tree_rec("2" * 40, "tree-head-2", "old-base"), tree_rec("c" * 40, "tree-queue", "new-base"),
                        tree_rec("q" * 40, "tree-queue", "new-base")]

    b.pr(3, ts(10, 8), merged=ts(10, 15), head="3" * 40, merge_sha="d" * 40)
    b.run(31, None, ts(13, 1), "d" * 40, event="push", branch="main")

    report = run_analyze(b, tmp_path)
    by_pr = {r["pr"]: r for r in report["push_retests"]["runs"]}

    assert by_pr[1]["result"] == "unknown" and "behind the base" in by_pr[1]["reason"]
    assert by_pr[2]["result"] == "retested"
    assert by_pr[3]["result"] == "unknown" and "not collected" in by_pr[3]["reason"]


# -- analyze: SHA outcomes ---------------------------------------------------------------------


def outcome_of(tmp_path: Path, runs: list[tuple[str | None, list[tuple[str, str | None]]]],
               checks: tuple[str, ...]) -> str:
    b = Built(checks=checks)
    for run_id, (conclusion, jobs) in enumerate(runs, 1):
        b.run(run_id, 1, ts(10), "a" * 40, conclusion=conclusion)
        for name, job_conclusion in jobs:
            b.job(run_id, name, ts(10), conclusion=job_conclusion)
    b.write(tmp_path)
    data = cm.Data(tmp_path, SLUG)
    gate = {"status": "read" if checks else "none", "checks": list(checks)}
    return cm.sha_outcome(cm.latest_per_run(data.all_runs), data, gate)[0]


@pytest.mark.parametrize(("runs", "checks", "expected"), [
    pytest.param([("failure", [("build", "failure")]), ("cancelled", [("lint", "cancelled")])], ("build", "lint"),
                 "fail", id="a failed check and a cancelled run fail the SHA"),
    pytest.param([("success", [("build", "success")]), ("cancelled", [("lint", "failure")])], ("build", "lint"),
                 "cancelled", id="a cancelled run whose gate job reported failure is cancelled"),
    pytest.param([("cancelled", [("gate", "failure")])], ("gate",), "cancelled", id="a cancelled gate run"),
    pytest.param([("success", [("other", "success")])], ("build",), "unmeasured", id="no required check produced"),
    pytest.param([("startup_failure", []), ("success", [("build", "success")])], ("build",), "pass",
                 id="a startup failure beside a passing run passes"),
    pytest.param([("startup_failure", [])], ("build",), "unmeasured", id="a startup failure alone is unmeasured"),
    pytest.param([("failure", [("build", "success"), ("extra", "failure")])], ("build",), "pass",
                 id="required checks passed and another job failed"),
    pytest.param([("success", [("build", "success"), ("lint", "skipped")])], ("build", "lint"), "pass",
                 id="a skipped check passes as GitHub treats it"),
    pytest.param([("in_progress", [("build", None)])], ("build",), "unmeasured", id="an unfinished check"),
    pytest.param([("success", [("a", "success")]), ("success", [("b", "success")])], (), "pass",
                 id="no required checks, several runs combine"),
    pytest.param([("success", [("a", "success")]), ("success", [("b", "skipped")])], (), "pass",
                 id="no required checks, an all-skipped run is neutral"),
    pytest.param([("success", [("b", "skipped")])], (), "unmeasured", id="no required checks, only skipped runs"),
    pytest.param([("success", [("a", "success")]), ("failure", [("b", "failure")])], (), "fail", id="no checks, one red"),
    pytest.param([("success", [("a", "success")]), ("startup_failure", [])], (), "fail",
                 id="no required checks, a startup failure fails"),
    pytest.param([("success", [("a", "success")]), ("cancelled", [])], (), "cancelled", id="no checks, cancelled"),
    pytest.param([("action_required", [])], (), "unmeasured", id="no checks, awaiting approval"),
])
def test_a_sha_gets_the_outcome_the_stated_rule_gives(tmp_path: Path, runs: Any, checks: tuple[str, ...],
                                                      expected: str) -> None:
    assert outcome_of(tmp_path, runs, checks) == expected


def test_required_checks_no_actions_job_produces_are_listed_as_unmeasured(tmp_path: Path) -> None:
    b = Built(checks=("build", "external-app"))
    add_code_pr(b, 1, ago(3), [("success", [("build", "success")])])

    report = run_analyze(b, tmp_path)

    assert report["required_checks"]["unmeasured"] == ["external-app"]
    assert any("external-app" in note for note in report["notes"])


# -- analyze: reruns and approvals -------------------------------------------------------------


def test_a_fork_runs_action_required_attempt_one_then_attempt_two_is_not_a_rerun_and_is_the_first_try(
        tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ago(4), merged=ago(2), head="1" * 40)
    b.run(1, 1, ago(3), "1" * 40, attempt=1, conclusion="action_required")
    b.run(1, 1, ago(3), "1" * 40, attempt=2, conclusion="failure")
    b.job(1, "build", ago(3), attempt=2, conclusion="failure")
    b.job(1, "mac", ago(3), attempt=2, labels=MAC)

    report = run_analyze(b, tmp_path)
    data = cm.Data(tmp_path, SLUG)
    ctx = cm.Context(data, cm.resolve_facts(data.fact_rows, {}, ""))

    assert cm.pr_metrics(ctx, data.prs[1])["reruns"] == 0
    assert report["first_try"]["details"][0]["outcome"] == "fail"
    assert report["first_try"]["numerator"] == 1


def test_a_real_rerun_after_a_normal_attempt_one_counts(tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ago(4), merged=ago(2), head="1" * 40)
    b.run(1, 1, ago(3), "1" * 40, attempt=1, conclusion="failure")
    b.run(1, 1, ago(3), "1" * 40, attempt=2, conclusion="failure")
    b.run(1, 1, ago(3), "1" * 40, attempt=3, conclusion="success")
    b.write(tmp_path)
    data = cm.Data(tmp_path, SLUG)
    ctx = cm.Context(data, cm.resolve_facts(data.fact_rows, {}, ""))

    assert cm.pr_metrics(ctx, data.prs[1])["reruns"] == 2


# -- analyze: code PRs -------------------------------------------------------------------------


def test_a_pr_whose_lint_failed_first_and_whose_later_run_started_an_expensive_job_is_a_code_pr(
        tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ago(4), merged=ago(2), head="1" * 40)
    b.run(1, 1, ago(3), "1" * 40, conclusion="failure", path="lint.yml")
    b.job(1, "lint", ago(3), conclusion="failure")
    b.job(1, "mac", ago(3), labels=MAC, conclusion="skipped", steps=False)
    b.run(2, 1, ago(3, 2), "1" * 40)
    b.job(2, "mac", ago(3, 2), labels=MAC)

    assert run_analyze(b, tmp_path)["stats"]["code"]["prs"] == 1


def test_a_skipped_job_a_queued_out_job_and_a_merge_group_run_never_make_a_code_pr(tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ago(4), merged=ago(2), head="1" * 40)
    b.run(1, 1, ago(3), "1" * 40, conclusion="failure")
    b.job(1, "lint", ago(3), conclusion="failure")
    b.job(1, "mac-skipped", ago(3), labels=MAC, conclusion="skipped", steps=False)
    b.job(1, "mac-queued-out", ago(3), labels=MAC, conclusion="cancelled", steps=False)
    b.run(2, 1, ago(2), "q" * 40, event="merge_group")
    b.job(2, "mac", ago(2), labels=MAC)

    report = run_analyze(b, tmp_path)

    assert report["stats"]["code"]["prs"] == 0 and report["stats"]["docs_only"]["prs"] == 1


# -- analyze: versions and unknown fields ------------------------------------------------------


def test_analyze_reads_a_table_that_mixes_every_past_schema_version(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    b = hand_scenario(Built(cap=4))
    b.write(tmp_path)
    monkeypatch.setattr(cm, "SCHEMA_VERSION", 2)
    monkeypatch.setitem(cm.MIGRATIONS, 1, lambda record: {**record, "added_in_two": True})
    jobs = cm.read_table(tmp_path, "jobs")
    jobs[0]["schema_version"] = 2
    (tmp_path / "jobs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in jobs))

    report = cm.analyze(tmp_path, SLUG, ANCHOR, {}, "")

    assert report["stats"]["code"]["job_minutes"]["median"] == 37.5


def test_analyze_refuses_a_table_newer_than_its_own(tmp_path: Path) -> None:
    hand_scenario(Built()).write(tmp_path)
    prs = cm.read_table(tmp_path, "prs")
    prs[0]["schema_version"] = cm.SCHEMA_VERSION + 1
    (tmp_path / "prs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in prs))

    with pytest.raises(cm.TableError, match="Update the coding-standards plugin"):
        cm.analyze(tmp_path, SLUG, ANCHOR, {}, "")


def test_a_record_that_lacks_a_field_added_later_reads_as_unknown_never_false_or_zero(tmp_path: Path) -> None:
    b = hand_scenario(Built(cap=4))
    b.write(tmp_path)
    jobs = cm.read_table(tmp_path, "jobs")
    victim = next(j for j in jobs if j["run_id"] == 21 and j["completed_at"].endswith("12:25:00Z"))
    del victim["carried_over"]
    del next(j for j in jobs if j["run_id"] == 31)["labels"]
    runs = cm.read_table(tmp_path, "runs")
    del runs[0]["pr_candidates"]
    cm.write_table(tmp_path, "jobs", jobs)
    cm.write_table(tmp_path, "runs", runs)

    report = cm.analyze(tmp_path, SLUG, ANCHOR, {}, "")

    assert report["stats"]["code"]["job_executions"] == stat(2, 1, 1.5, 1.5, 2, 2)
    assert report["stats"]["code"]["job_minutes"] == stat(2, 30, 30, 30, 30, 30)
    assert any("unknown carried-over flag" in note for note in report["notes"])
    assert report["stats"]["docs_only"]["prs"] == 1


# -- analyze: periods and overlaps -------------------------------------------------------------


def test_periods_are_kept_per_workflow_path_and_print_each_boundary_with_its_sha_and_merge_time(
        tmp_path: Path) -> None:
    b = Built()
    a, other = ".github/workflows/a.yml", ".github/workflows/b.yml"
    b.fact("workflow_changes", [
        {"sha": "s1", "paths": [a], "reached_at": "2026-11-05T00:00:00Z", "via": "pull"},
        {"sha": "s2", "paths": [a, other], "reached_at": "2026-11-12T00:00:00Z", "via": "pull"},
        {"sha": "s3", "paths": [other], "reached_at": "2026-11-20T00:00:00Z", "via": "commit"},
    ])
    b.pr(1, ts(6), merged=ts(8), head="1" * 40)
    b.run(1, 1, ts(7), "1" * 40, path="a.yml")
    b.run(2, 1, ts(7, 1), "1" * 40, path="b.yml")

    periods = run_analyze(b, tmp_path)["periods"]

    assert [(p["start"], p["end"], p["sha"], p["via"]) for p in periods[a]] == [
        (None, "2026-11-05T00:00:00Z", None, None),
        ("2026-11-05T00:00:00Z", "2026-11-12T00:00:00Z", "s1", "pull"),
        ("2026-11-12T00:00:00Z", None, "s2", "pull"),
    ]
    assert [(p["start"], p["sha"]) for p in periods[other]] == [
        (None, None), ("2026-11-12T00:00:00Z", "s2"), ("2026-11-20T00:00:00Z", "s3")]
    assert [p["prs"] for p in periods[a]] == [0, 1, 0]
    assert [p["prs"] for p in periods[other]] == [1, 0, 0]
    assert periods[a][1]["runs_per_pr"]["median"] == 1


def test_periods_come_from_the_override_file_and_an_entry_without_paths_covers_every_workflow(
        tmp_path: Path) -> None:
    b = Built()
    b.fact("workflow_changes", [{"sha": "ignored", "paths": ["x.yml"], "reached_at": "2026-11-01T00:00:00Z"}])

    report = run_analyze(b, tmp_path, override={"periods": [{"reached_at": "2026-11-09T00:00:00Z", "sha": "s9"}]})

    assert list(report["periods"]) == [cm.ALL_WORKFLOWS]
    assert report["periods"][cm.ALL_WORKFLOWS][1]["sha"] == "s9"
    used = {f["fact"]: f for f in report["facts"]}
    assert used["workflow_changes"]["source"] == "override:test.json"


def test_a_run_two_prs_could_claim_is_reported_as_an_overlap(tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ts(1), merged=ts(9), head="1" * 40)
    b.pr(2, ts(2), merged=ts(9), head="2" * 40)
    run = b.run(1, 2, ts(5), "9" * 40)
    run["pr_join"], run["pr_candidates"] = "head_branch", [1, 2]

    assert run_analyze(b, tmp_path)["overlaps"] == [{"run_id": 1, "join": "head_branch", "candidates": [1, 2]}]


# -- analyze: the first-try failure rate -------------------------------------------------------


def add_code_pr(b: Built, number: int, merged: str, runs: list[tuple[str | None, list[tuple[str, str | None]]]],
                head: str | None = None, mac: bool = True) -> None:
    """Add a merged PR whose runs all sit on one head SHA, created an hour apart.

    Each run is a conclusion and a list of job names with their conclusions. The first run also
    holds a started macOS job unless `mac` is false, which makes the PR a code PR.
    """
    sha = head or f"{number:040x}"
    b.pr(number, cm.iso(cm.parse_time(merged) - timedelta(days=1)), merged=merged, head=sha)
    for index, (conclusion, jobs) in enumerate(runs):
        run_id = number * 100 + index
        created = cm.iso(cm.parse_time(merged) - timedelta(hours=20 - index))
        b.run(run_id, number, created, sha, conclusion=conclusion, path=f"wf{index}.yml")
        for name, job_conclusion in jobs:
            b.job(run_id, name, created, conclusion=job_conclusion)
        if index == 0 and mac:
            b.job(run_id, "mac", created, labels=MAC)


def first_try_detail(report: dict[str, Any], number: int) -> dict[str, Any]:
    return next(d for d in report["first_try"]["details"] if d["pr"] == number)


def test_required_checks_split_across_two_workflows_with_the_failure_in_the_later_run_give_a_failed_first_try(
        tmp_path: Path) -> None:
    b = Built(checks=("build", "lint"))
    add_code_pr(b, 1, ago(3), [("success", [("build", "success")]), ("failure", [("lint", "failure")])])

    report = run_analyze(b, tmp_path)

    assert first_try_detail(report, 1)["outcome"] == "fail"
    assert (report["first_try"]["numerator"], report["first_try"]["denominator"]) == (1, 1)
    assert report["first_try"]["rate"] == 1.0


def test_a_push_run_on_the_pr_branch_never_counts_as_a_first_try(tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ago(4), merged=ago(2), head="1" * 40)
    b.run(1, 1, ago(3, 0), "1" * 40, event="push", conclusion="failure")
    b.job(1, "build", ago(3, 0), conclusion="failure")
    b.run(2, 1, ago(3, 1), "1" * 40)
    b.job(2, "build", ago(3, 1))
    b.job(2, "mac", ago(3, 1), labels=MAC)

    report = run_analyze(b, tmp_path)

    assert first_try_detail(report, 1)["outcome"] == "pass"
    assert (report["first_try"]["numerator"], report["first_try"]["denominator"]) == (0, 1)


def test_a_first_try_cancelled_by_a_newer_push_is_left_out_even_when_its_gate_job_reported_failure(
        tmp_path: Path) -> None:
    b = Built()
    add_code_pr(b, 1, ago(3), [("cancelled", [("build", "failure")])])
    add_code_pr(b, 2, ago(2), [("success", [("build", "success")])])

    report = run_analyze(b, tmp_path)

    assert first_try_detail(report, 1)["outcome"] == "cancelled"
    first = report["first_try"]
    assert (first["numerator"], first["denominator"], first["left_out"]) == (0, 1, {"cancelled": 1, "unmeasured": 0})


def test_a_first_try_whose_jobs_were_never_collected_is_left_out_and_never_a_pass(tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ago(4), merged=ago(2), head="1" * 40)
    b.run(1, 1, ago(3, 0), "1" * 40, conclusion="failure")
    b.run(2, 1, ago(3, 1), "1" * 40, conclusion="success")
    b.job(2, "mac", ago(3, 1), labels=MAC)

    report = run_analyze(b, tmp_path)
    detail = first_try_detail(report, 1)

    assert detail["outcome"] == "unmeasured" and detail["reason"] == "jobs were not collected"
    assert report["first_try"]["left_out"]["unmeasured"] == 1


def test_a_first_try_with_some_jobs_uncollected_is_unmeasured_not_a_pass(tmp_path: Path) -> None:
    b = Built(checks=("build", "lint"))
    add_code_pr(b, 1, ago(3), [("success", [("build", "success")]), ("failure", [])])

    detail = first_try_detail(run_analyze(b, tmp_path), 1)

    assert detail["outcome"] == "unmeasured" and detail["reason"] == "jobs were not collected"


def test_a_failed_check_still_fails_a_first_try_when_another_runs_jobs_were_uncollected(tmp_path: Path) -> None:
    b = Built(checks=("build", "lint"))
    add_code_pr(b, 1, ago(3), [("failure", [("build", "failure")]), ("failure", [])])

    assert first_try_detail(run_analyze(b, tmp_path), 1)["outcome"] == "fail"


def test_a_red_push_run_on_the_pr_branch_keeps_the_sha_from_having_later_passed(tmp_path: Path) -> None:
    """The SHA rule reads every Actions job on the SHA, so a push run's red required check counts."""
    b = Built()
    add_code_pr(b, 1, ago(3), [("failure", [("build", "failure")])])
    b.run(150, 1, ago(3, 5), f"{1:040x}", event="push", conclusion="failure")
    b.job(150, "build", ago(3, 5), conclusion="failure")
    b.run(100, 1, ago(3), f"{1:040x}", attempt=2)
    b.job(100, "build", ago(3, 2), attempt=2)

    first = run_analyze(b, tmp_path)["first_try"]

    assert (first["numerator"], first["later_passed"]) == (1, 0)


def test_a_failed_first_try_whose_sha_later_passed_is_out_of_both_counts_and_reported_on_its_own(
        tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ago(4), merged=ago(2), head="1" * 40)
    b.run(1, 1, ago(3), "1" * 40, attempt=1, conclusion="failure")
    b.run(1, 1, ago(3), "1" * 40, attempt=2, conclusion="success")
    b.job(1, "build", ago(3), attempt=1, conclusion="failure")
    b.job(1, "mac", ago(3), attempt=1, labels=MAC)
    b.job(1, "build", ago(3, 2), attempt=2)
    add_code_pr(b, 2, ago(2), [("success", [("build", "success")])])
    add_code_pr(b, 3, ago(1), [("failure", [("build", "failure")])])

    first = run_analyze(b, tmp_path)["first_try"]

    assert (first["numerator"], first["denominator"], first["later_passed"]) == (1, 2, 1)
    assert first["rate"] == 0.5


def test_with_no_costly_mark_there_is_no_rate_and_the_override_key_is_named_and_all_prs_are_not_used(
        tmp_path: Path) -> None:
    b = Built(costly=())
    add_code_pr(b, 1, ago(3), [("failure", [("build", "failure")])], mac=False)

    first = run_analyze(b, tmp_path)["first_try"]

    assert first["status"] == "no_rate" and first["rate"] is None
    assert first["override_key"] == "costly_runner_classes" and "costly_runner_classes" in first["message"]
    assert first["denominator"] is None and first["window"] is None


def test_with_no_required_checks_the_rate_is_not_applicable_and_never_zero(tmp_path: Path) -> None:
    b = Built(checks=())
    add_code_pr(b, 1, ago(3), [("success", [("lint", "success")])])

    first = run_analyze(b, tmp_path)["first_try"]

    assert first["status"] == "not_applicable" and first["reason"] == "no_required_checks"
    assert first["rate"] is None and first["numerator"] is None


def test_when_every_first_try_is_left_out_there_is_no_rate_and_never_zero(tmp_path: Path) -> None:
    b = Built(checks=("external-app",))
    add_code_pr(b, 1, ago(3), [("success", [("build", "success")])])
    add_code_pr(b, 2, ago(2), [("failure", [("build", "failure")])])

    first = run_analyze(b, tmp_path)["first_try"]

    assert first["status"] == "no_rate" and first["reason"] == "every_first_try_left_out"
    assert first["rate"] is None and first["denominator"] == 0
    assert first["left_out"] == {"cancelled": 0, "unmeasured": 2}


def test_a_green_first_push_followed_by_a_red_labeled_run_on_the_same_sha_is_a_failed_first_try(
        tmp_path: Path) -> None:
    b = Built()
    add_code_pr(b, 1, ago(3), [("success", [("build", "success")]), ("failure", [("build", "failure")])])

    assert first_try_detail(run_analyze(b, tmp_path), 1)["outcome"] == "fail"


def test_a_first_try_where_one_run_got_startup_failure_and_another_passed_is_a_pass(tmp_path: Path) -> None:
    b = Built()
    add_code_pr(b, 1, ago(3), [("success", [("build", "success")]), ("startup_failure", [])])

    assert first_try_detail(run_analyze(b, tmp_path), 1)["outcome"] == "pass"


def test_a_first_try_where_one_run_fails_a_required_check_and_another_is_cancelled_fails_by_the_same_rule(
        tmp_path: Path) -> None:
    b = Built(checks=("build", "lint"))
    add_code_pr(b, 1, ago(3), [("failure", [("build", "failure")]), ("cancelled", [("lint", "failure")])])

    assert first_try_detail(run_analyze(b, tmp_path), 1)["outcome"] == "fail"


def test_a_prs_first_head_sha_is_its_earliest_pr_event_runs_not_its_final_head(tmp_path: Path) -> None:
    b = Built()
    b.pr(1, ago(4), merged=ago(2), head="2" * 40)
    b.run(1, 1, ago(3, 0), "1" * 40, conclusion="failure")
    b.job(1, "build", ago(3, 0), conclusion="failure")
    b.job(1, "mac", ago(3, 0), labels=MAC)
    b.run(2, 1, ago(3, 5), "2" * 40)
    b.job(2, "build", ago(3, 5))

    report = run_analyze(b, tmp_path)

    assert first_try_detail(report, 1)["first_head_sha"] == "1" * 40
    assert (report["first_try"]["numerator"], report["first_try"]["denominator"]) == (1, 1)


def test_the_window_holds_the_last_fifty_merged_code_prs_and_leaves_out_open_and_unmerged_ones(
        tmp_path: Path) -> None:
    """The 50-PR bound binds. Merged PRs 1 to 55 merge one day apart, and the window keeps 6 to 55.

    Worked out by hand. Never-passed failures are PRs 3, 10, 20, 30, 40, and 50, and PR 3 is outside the
    window, so the numerator is 5. PRs 15 and 25 failed and later passed. PR 35 was cancelled and PR 45 had
    no required check. The denominator is 50 - 2 - 1 - 1 = 46, so the rate is 5/46.
    """
    b = Built()
    never, later, cancelled, unmeasured = {3, 10, 20, 30, 40, 50}, {15, 25}, {35}, {45}
    for n in range(1, 56):
        merged = ago(60 - n)
        if n in never or n in later:
            add_code_pr(b, n, merged, [("failure", [("build", "failure")])])
        elif n in cancelled:
            add_code_pr(b, n, merged, [("cancelled", [("build", "failure")])])
        elif n in unmeasured:
            add_code_pr(b, n, merged, [("success", [("other", "success")])])
        else:
            add_code_pr(b, n, merged, [("success", [("build", "success")])])
        if n in later:
            b.run(n * 100, n, cm.iso(cm.parse_time(merged) - timedelta(hours=20)), f"{n:040x}", attempt=2,
                  path="wf0.yml")
            b.job(n * 100, "build", merged, attempt=2)
    b.pr(56, ago(2), state="open", head=f"{56:040x}")
    b.run(5600, 56, ago(2), f"{56:040x}", conclusion="failure")
    b.job(5600, "build", ago(2), conclusion="failure")
    b.job(5600, "mac", ago(2), labels=MAC)
    b.pr(57, ago(2), merged=None, state="closed", head=f"{57:040x}")
    b.run(5700, 57, ago(2), f"{57:040x}", conclusion="failure")
    b.job(5700, "build", ago(2), conclusion="failure")
    b.job(5700, "mac", ago(2), labels=MAC)

    first = run_analyze(b, tmp_path)["first_try"]

    assert first["window"]["bound"] == "count" and first["window"]["prs"] == 50
    assert first["window"]["start"] == ago(54) and first["window"]["end"] == cm.iso(ANCHOR)
    assert first["window"]["anchor"] == cm.iso(ANCHOR)
    assert (first["numerator"], first["denominator"], first["later_passed"]) == (5, 46, 2)
    assert first["left_out"] == {"cancelled": 1, "unmeasured": 1}
    assert first["rate"] == round(5 / 46, 4)
    assert {d["pr"] for d in first["details"]} == set(range(6, 56))


def test_the_ninety_day_bound_binds_when_fewer_than_fifty_code_prs_merged_inside_it(tmp_path: Path) -> None:
    """PRs 1 to 3 merged 10, 20, and 30 days before the anchor, and PRs 4 and 5 merged 95 and 100 days before.

    PR 4 failed and is outside the window. Inside it, PR 1 passed and PRs 2 and 3 failed, so the rate is 2/3.
    """
    b = Built()
    add_code_pr(b, 1, ago(10), [("success", [("build", "success")])])
    add_code_pr(b, 2, ago(20), [("failure", [("build", "failure")])])
    add_code_pr(b, 3, ago(30), [("failure", [("build", "failure")])])
    add_code_pr(b, 4, ago(95), [("failure", [("build", "failure")])])
    add_code_pr(b, 5, ago(100), [("success", [("build", "success")])])

    first = run_analyze(b, tmp_path)["first_try"]

    assert first["window"]["bound"] == "days" and first["window"]["start"] == "2026-08-31T00:00:00Z"
    assert (first["numerator"], first["denominator"]) == (2, 3)
    assert first["rate"] == round(2 / 3, 4)


def test_the_report_prints_the_collected_range_and_flags_a_window_that_reaches_past_it(tmp_path: Path) -> None:
    window_start = "2026-08-31T00:00:00Z"

    def collected(b: Built) -> dict[str, Any]:
        add_code_pr(b, 1, ago(10), [("success", [("build", "success")])])
        return run_analyze(b, tmp_path)["first_try"]["collected"]

    covered = collected(Built(collected=[{"since": window_start, "until": cm.iso(ANCHOR)}]))
    late_start = collected(Built(collected=[{"since": "2026-09-15T00:00:00Z", "until": cm.iso(ANCHOR)}]))
    early_end = collected(Built(collected=[{"since": window_start, "until": "2026-11-20T00:00:00Z"}]))
    unknown = collected(Built(collected=None))

    assert covered["covers_window"] is True and covered["collected_at"] == "2026-11-28T00:00:00Z"
    assert late_start["covers_window"] is False
    assert early_end["covers_window"] is True and early_end["data_age_days"] == 9
    assert unknown["covers_window"] is None and unknown["ranges"] is None and unknown["data_age_days"] is None


def test_data_collected_before_the_anchor_covers_the_window_and_reports_its_age(tmp_path: Path) -> None:
    window_start = "2026-08-31T00:00:00Z"

    def collected(b: Built) -> dict[str, Any]:
        add_code_pr(b, 1, ago(10), [("success", [("build", "success")])])
        return run_analyze(b, tmp_path)["first_try"]["collected"]

    yesterday = collected(Built(collected=[{"since": window_start, "until": ago(1)}]))
    gap = collected(Built(collected=[{"since": window_start, "until": "2026-10-01T00:00:00Z"},
                                     {"since": "2026-10-05T00:00:00Z", "until": ago(1)}]))
    joined = collected(Built(collected=[{"since": window_start, "until": "2026-10-05T00:00:00Z"},
                                        {"since": "2026-10-05T00:00:00Z", "until": ago(1)}]))
    ended_before_window = collected(Built(collected=[{"since": "2026-01-01T00:00:00Z", "until": "2026-08-01T00:00:00Z"}]))
    ahead = collected(Built(collected=[{"since": window_start, "until": "2026-12-31T00:00:00Z"}]))

    assert yesterday["covers_window"] is True and yesterday["data_age_days"] == 1
    assert gap["covers_window"] is False
    assert joined["covers_window"] is True and joined["data_age_days"] == 1
    assert ended_before_window["covers_window"] is False
    assert ahead["covers_window"] is True and ahead["data_age_days"] == 0


def test_a_rerun_with_the_same_anchor_gives_the_same_first_try_object(tmp_path: Path) -> None:
    b = hand_scenario(Built())
    add_code_pr(b, 7, ago(3), [("failure", [("build", "failure")])])
    b.write(tmp_path)

    one = cm.analyze(tmp_path, SLUG, ANCHOR, {}, "")["first_try"]
    two = cm.analyze(tmp_path, SLUG, ANCHOR, {}, "")["first_try"]
    shifted = cm.analyze(tmp_path, SLUG, ANCHOR + timedelta(days=200), {}, "")["first_try"]

    assert one == two
    assert shifted["status"] == "no_rate" and shifted["reason"] == "no_code_prs_in_window"


# -- analyze: the command line -----------------------------------------------------------------


def test_analyze_help_names_the_flags(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        cm.main(["analyze", "--help"])

    assert stop.value.code == 0
    out = capsys.readouterr().out
    assert "--tables" in out and "--anchor" in out and "--override" in out and "--json" in out


def test_the_anchor_is_required(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        cm.main(["analyze", "--tables", str(tmp_path)])

    assert stop.value.code == 2
    assert "--anchor" in capsys.readouterr().err


def test_analyze_json_prints_the_documented_first_try_object(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    b = Built()
    add_code_pr(b, 1, ago(3), [("failure", [("build", "failure")])])
    b.write(tmp_path)

    code = cm.main(["analyze", "--tables", str(tmp_path), "--anchor", "2026-11-29", "--json"])
    report = json.loads(capsys.readouterr().out)

    assert code == 0
    assert report["report_version"] == 1 and report["repo"] == SLUG
    assert set(report["first_try"]) == {"status", "reason", "message", "rate", "numerator", "denominator",
                                         "later_passed", "left_out", "override_key", "window", "collected", "details"}
    assert set(report["first_try"]["window"]) == {"anchor", "start", "end", "days", "max_prs", "bound", "prs"}
    assert set(report["first_try"]["collected"]) == {"ranges", "collected_at", "covers_window",
                                                                  "data_age_days"}
    assert report["first_try"]["rate"] == 1.0


def test_analyze_prints_a_text_report_with_the_facts_and_their_sources(tmp_path: Path,
                                                                      capsys: pytest.CaptureFixture[str]) -> None:
    hand_scenario(Built(cap=4)).write(tmp_path)

    code = cm.main(["analyze", "--tables", str(tmp_path), "--anchor", "2026-11-29"])
    text = capsys.readouterr().out

    assert code == 0
    assert "default_branch" in text and "source api:test, observed_at 2026-11-28T00:00:00Z" in text
    assert "code: 2 PR(s)" in text and "First-try failure rate" in text


def test_analyze_needs_repo_when_the_tables_hold_several(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    b = hand_scenario(Built())
    other = dict(b.rows["prs"][0], repo="other-owner/other-repo", number=77)
    b.rows["prs"].append(other)
    b.write(tmp_path)

    code = cm.main(["analyze", "--tables", str(tmp_path), "--anchor", "2026-11-29"])

    assert code == 1
    assert "--repo" in json.loads(capsys.readouterr().err)["error"]


# -- logs ----------------------------------------------------------------------------------------

XCTEST_LOG = (FIXTURES / "log_xctest.txt").read_text(encoding="utf-8")
SWIFT_TESTING_LOG = (FIXTURES / "log_swift_testing.txt").read_text(encoding="utf-8")
XCTEST_PATTERNS = FIXTURES / "patterns_xctest.json"
SWIFT_TESTING_PATTERNS = FIXTURES / "patterns_swift_testing.json"


class Logs:
    """A fake `gh` for job logs. A job id with an error entry fails, and one with text answers it."""

    def __init__(self) -> None:
        self.text: dict[int, str] = {}
        self.errors: dict[int, str] = {}
        self.calls: list[int] = []

    def __call__(self, args: list[str]) -> str:
        match = re.fullmatch(rf"repos/{SLUG}/actions/jobs/(\d+)/logs", args[1])
        assert args[0] == "api" and match, args
        job_id = int(match.group(1))
        self.calls.append(job_id)
        if job_id in self.errors:
            raise pr_watch.GhError(self.errors[job_id])
        return self.text[job_id]


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> Logs:
    fake = Logs()
    monkeypatch.setattr(cm, "gh_text", fake)
    monkeypatch.setattr(cm, "SLEEP", lambda seconds: None)
    return fake


def job_row(job_id: int, run_id: int = 1, attempt: int = 1, status: str = "completed",
            conclusion: str | None = "failure", carried: bool | None = False) -> dict[str, Any]:
    raw = raw_job(job_id, run_id, attempt, started=ts(20, 12))
    raw.update({"status": status, "conclusion": conclusion})
    record = cm.job_record(SLUG, raw)
    record["carried_over"] = carried
    return record


def write_jobs(out: Path, *rows: dict[str, Any]) -> None:
    cm.write_table(out, "jobs", list(rows))


def extract(tables: Path, cache: Path, patterns: Path = XCTEST_PATTERNS) -> dict[str, Any]:
    return cm.extract_logs(SLUG, tables, cache, cm.load_patterns(patterns), NOW)


def test_logs_fetches_completed_jobs_that_ran_into_the_cache_and_skips_a_cached_log(logs: Logs,
                                                                                    tmp_path: Path) -> None:
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11), job_row(12, conclusion="success"), job_row(13, status="in_progress",
                                                                            conclusion=None),
               job_row(14, attempt=2, carried=True), job_row(15, conclusion="skipped"))
    logs.text = {11: XCTEST_LOG, 12: XCTEST_LOG}

    first = extract(tables, cache)

    assert logs.calls == [11, 12]
    assert (first["jobs"], first["fetched"], first["cached"]) == (2, 2, 0)
    assert (cache / "example-owner__example-repo" / "11.log").read_text(encoding="utf-8") == XCTEST_LOG

    other = tmp_path / "other.json"
    other.write_text(json.dumps({"test_failures": [{"pattern": "Test Case", "groups": []}]}))
    second = extract(tables, cache, other)

    assert logs.calls == [11, 12]
    assert (second["fetched"], second["cached"]) == (0, 2)


def test_an_expired_log_is_reported_and_keeps_the_jobs_old_record_and_a_crash_keeps_the_rest(
        logs: Logs, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11), job_row(12), job_row(13), job_row(14))
    logs.text = {11: XCTEST_LOG}
    logs.errors = {12: "HTTP 410: Gone", 13: "gh: Not Found (HTTP 404)", 14: "HTTP 500: server error"}

    with pytest.raises(pr_watch.GhError):
        extract(tables, cache)
    assert [r["job_id"] for r in table(tables, "test_failures")] == [11]

    del logs.errors[14]
    logs.text[14] = XCTEST_LOG
    code = cm.main(["--repo", SLUG, "logs", "--tables", str(tables), "--cache", str(cache),
                    "--patterns", str(XCTEST_PATTERNS)])
    stats = json.loads(capsys.readouterr().out)

    assert code == 0
    assert stats["expired"] == [12, 13]
    assert [r["job_id"] for r in table(tables, "test_failures")] == [11, 14]


def test_the_pattern_file_is_the_only_source_of_failures_and_phases(logs: Logs, tmp_path: Path) -> None:
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11))
    logs.text = {11: XCTEST_LOG}
    none = tmp_path / "none.json"
    none.write_text(json.dumps({"test_failures": [{"pattern": "NO SUCH TEXT"}]}))

    extract(tables, cache, none)

    assert [r["items"] for r in table(tables, "test_failures")] == [[]]
    assert not (tables / "phases.jsonl").exists()
    empty = tmp_path / "empty.json"
    empty.write_text("{}")
    with pytest.raises(cm.PatternError, match="declares no"):
        cm.load_patterns(empty)


def test_a_record_holds_one_job_attempt_and_a_fixed_pattern_file_replaces_it_whole(logs: Logs,
                                                                                  tmp_path: Path) -> None:
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11), job_row(21, run_id=2, attempt=2))
    logs.text = {11: XCTEST_LOG, 21: XCTEST_LOG}
    loose = tmp_path / "loose.json"
    loose.write_text(json.dumps({"test_failures": [{"pattern": "(?P<line>Test Case .* started)", "groups": ["line"]}]}))

    extract(tables, cache, loose)
    first = table(tables, "test_failures")

    assert [(r["job_id"], r["attempt"], len(r["items"])) for r in first] == [(11, 1, 1), (21, 2, 1)]
    loose_print = first[0]["pattern_fingerprint"]
    assert {r["pattern_fingerprint"] for r in first} == {loose_print}

    (cache / "example-owner__example-repo" / "11.log").unlink()
    logs.calls.clear()
    extract(tables, cache, loose)
    assert logs.calls == []

    extract(tables, cache)
    fixed = table(tables, "test_failures")

    assert logs.calls == [11]
    assert [(r["job_id"], r["attempt"]) for r in fixed] == [(11, 1), (21, 2)]
    assert fixed[0]["items"] == [{"suite": "ExampleTests.WidgetTests", "test": "testRender"},
                                 {"suite": "ExampleTests.GadgetTests", "test": "testSpin"}]
    assert {r["pattern_fingerprint"] for r in fixed} == {extract_fingerprint(XCTEST_PATTERNS)} != {loose_print}
    assert all(r["repo"] == SLUG and r["run_id"] in (1, 2) for r in fixed)


def extract_fingerprint(path: Path) -> str:
    return cm.load_patterns(path).fingerprint


def test_the_fingerprint_ignores_formatting_and_changes_with_any_pattern(tmp_path: Path) -> None:
    data = json.loads(XCTEST_PATTERNS.read_text())
    spaced = tmp_path / "spaced.json"
    spaced.write_text(json.dumps(dict(reversed(list(data.items()))), indent=8))
    changed = tmp_path / "changed.json"
    data["phases"][0]["end"] = "^Build finished"
    changed.write_text(json.dumps(data))

    assert extract_fingerprint(spaced) == extract_fingerprint(XCTEST_PATTERNS)
    assert extract_fingerprint(changed) != extract_fingerprint(XCTEST_PATTERNS)


def test_only_the_named_groups_the_pattern_file_declares_reach_the_tables(logs: Logs, tmp_path: Path) -> None:
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11))
    logs.text = {11: XCTEST_LOG}

    extract(tables, cache)

    stored = (tables / "test_failures.jsonl").read_text() + (tables / "phases.jsonl").read_text()
    assert "synthetic-secret" not in stored and "duration" not in stored and "rest" not in stored
    record = table(tables, "test_failures")[0]
    assert all(set(item) == {"suite", "test"} for item in record["items"])
    assert set(record) == set(cm.FIELDS["test_failures"])


@pytest.mark.parametrize(("data", "message"), [
    ({"test_failures": [{"pattern": "(unclosed"}]}, "not a valid regular expression"),
    ({"test_failures": [{"pattern": "(?P<a>x)", "groups": ["b"]}]}, "does not name"),
    ({"test_failures": [{"pattern": "(?P<a>x)", "groups": ["a", "a"]}]}, "twice"),
    ({"test_failures": [{"pattern": "x", "extra": 1}]}, "must be an object"),
    ({"phases": [{"name": "p", "start": "(?P<seconds>x)", "end": "y", "groups": ["seconds"]}]}, "already holds"),
    ({"phases": [{"name": "p", "start": "x", "end": "y"}, {"name": "p", "start": "x", "end": "y"}]}, "twice"),
    ({"phases": {"name": "p"}}, "must be a list"),
    ({"toolchain": []}, "unknown keys"),
])
def test_a_bad_pattern_file_is_an_error_that_says_what_is_wrong(tmp_path: Path, data: Any, message: str) -> None:
    path = tmp_path / "patterns.json"
    path.write_text(json.dumps(data))

    with pytest.raises(cm.PatternError, match=message):
        cm.load_patterns(path)


def test_the_xctest_example_patterns_match_a_synthetic_log() -> None:
    patterns = cm.load_patterns(XCTEST_PATTERNS)
    lines = XCTEST_LOG.splitlines()

    assert cm.extract_failures(lines, patterns) == [
        {"suite": "ExampleTests.WidgetTests", "test": "testRender"},
        {"suite": "ExampleTests.GadgetTests", "test": "testSpin"},
    ]
    assert cm.extract_phases(lines, patterns) == [
        {"phase": "build", "started_at": "2026-11-20T12:00:01.5000000Z", "ended_at": "2026-11-20T12:00:31.5000000Z",
         "seconds": 30.0},
        {"phase": "test", "started_at": "2026-11-20T12:00:32.0000000Z", "ended_at": "2026-11-20T12:01:17.2500000Z",
         "seconds": 45.25},
    ]


def test_the_swift_testing_example_patterns_match_a_synthetic_log() -> None:
    patterns = cm.load_patterns(SWIFT_TESTING_PATTERNS)
    lines = SWIFT_TESTING_LOG.splitlines()

    assert cm.extract_failures(lines, patterns) == [{"test": "renders widget"}, {"test": "spins gadget"}]
    assert cm.extract_phases(lines, patterns) == [
        {"phase": "test run", "started_at": "2026-11-20T12:00:00.0000000Z", "ended_at": "2026-11-20T12:00:07.0000000Z",
         "seconds": 7.0},
    ]


def test_a_phase_that_never_starts_has_no_item_and_one_that_never_ends_has_null_end_fields() -> None:
    patterns = cm.Patterns({"phases": [
        {"name": "setup", "start": "^setup begins", "end": "^setup ends"},
        {"name": "build", "start": "^build (?P<target>\\w+)", "end": "^build ends", "groups": ["target"]},
    ]})
    lines = ["2026-11-20T12:00:00Z build alpha", "no stamp on this line"]

    assert cm.extract_phases(lines, patterns) == [
        {"phase": "build", "started_at": "2026-11-20T12:00:00Z", "ended_at": None, "seconds": None, "target": "alpha"}]

    unstamped = ["build beta", "build ends"]
    assert cm.extract_phases(unstamped, patterns) == [
        {"phase": "build", "started_at": None, "ended_at": None, "seconds": None, "target": "beta"}]


@pytest.mark.parametrize("name", ["test_failures", "phases"])
def test_logs_refuses_a_table_that_holds_a_newer_schema_version(logs: Logs, tmp_path: Path, name: str) -> None:
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11))
    (tables / f"{name}.jsonl").write_text(json.dumps({"repo": SLUG, "job_id": 1, "attempt": 1,
                                                       "schema_version": cm.SCHEMA_VERSION + 1}) + "\n")
    logs.text = {11: XCTEST_LOG}

    with pytest.raises(cm.TableError, match=f"{name} holds schema_version {cm.SCHEMA_VERSION + 1}"):
        extract(tables, cache)

    assert logs.calls == []


def test_logs_migrates_an_older_record_it_keeps(logs: Logs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11), job_row(12))
    logs.text = {11: XCTEST_LOG, 12: XCTEST_LOG}
    extract(tables, cache)
    monkeypatch.setattr(cm, "SCHEMA_VERSION", 2)
    monkeypatch.setitem(cm.MIGRATIONS, 1, lambda record: dict(record))

    extract(tables, cache, SWIFT_TESTING_PATTERNS)

    assert {r["job_id"]: r["schema_version"] for r in table(tables, "test_failures")} == {11: 2, 12: 2}


def test_an_expired_log_leaves_the_jobs_old_record_unchanged(logs: Logs, tmp_path: Path) -> None:
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11), job_row(12))
    old = failure_record(job_row(11), "oldTest", fingerprint="0" * 64)
    cm.write_table(tables, "test_failures", [old])
    logs.errors = {11: "HTTP 410: Gone"}
    logs.text = {12: XCTEST_LOG}

    stats = extract(tables, cache)

    assert stats["expired"] == [11]
    stored = {r["job_id"]: r for r in table(tables, "test_failures")}
    assert stored[11] == old
    assert stored[12]["pattern_fingerprint"] == extract_fingerprint(XCTEST_PATTERNS)


def test_the_record_counts_cover_only_the_repository_logs_ran_for(logs: Logs, tmp_path: Path) -> None:
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11))
    other = dict(failure_record(job_row(99), "x"), repo="other-owner/other-repo")
    cm.write_table(tables, "test_failures", [other])
    cm.write_table(tables, "phases", [other])
    logs.text = {11: XCTEST_LOG}

    stats = extract(tables, cache)

    assert stats["records"] == {"test_failures": 1, "phases": 1}


def test_a_failed_merge_never_masks_the_error_that_stopped_the_run_and_no_empty_table_is_made(
        logs: Logs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11))
    logs.errors = {11: "HTTP 500: server error"}

    with pytest.raises(pr_watch.GhError, match="500"):
        extract(tables, cache)
    assert not (tables / "test_failures.jsonl").exists() and not (tables / "phases.jsonl").exists()

    write_jobs(tables, job_row(11), job_row(12))
    logs.errors = {12: "HTTP 500: server error"}
    logs.text = {11: XCTEST_LOG}

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError("disk full")

    monkeypatch.setattr(cm, "merge_table", broken)
    with pytest.raises(pr_watch.GhError, match="500"):
        extract(tables, cache)


def test_a_log_that_starts_with_a_byte_order_mark_still_yields_its_first_line(logs: Logs, tmp_path: Path) -> None:
    """A real Actions job log starts with a UTF-8 BOM, which would hide the first line's timestamp."""
    tables, cache = tmp_path / "tables", tmp_path / "cache"
    tables.mkdir()
    write_jobs(tables, job_row(11))
    logs.text = {11: (FIXTURES / "log_bom.txt").read_text(encoding="utf-8")}
    assert logs.text[11].startswith("\ufeff")
    patterns = tmp_path / "patterns.json"
    patterns.write_text(json.dumps({"phases": [{"name": "run", "start": "^##\\[group\\]Run",
                                                "end": "^Build succeeded"}]}))

    extract(tables, cache, patterns)

    assert table(tables, "phases")[0]["items"] == [
        {"phase": "run", "started_at": "2026-11-20T12:00:00.0000000Z", "ended_at": "2026-11-20T12:00:31.5000000Z",
         "seconds": 31.5}]


# -- analyze: the later-passed mark ------------------------------------------------------------


def failure_record(job: dict[str, Any], *tests: str, fingerprint: str = "f" * 64) -> dict[str, Any]:
    return cm.log_record(SLUG, job, [{"test": t} for t in tests], fingerprint, "2026-11-28T00:00:00Z")


def failure_scenario(b: Built) -> Built:
    """Three PRs. The failures on each are marked by the head SHA's outcome, worked out here.

    PR 1 head 1...: run 1 attempt 1 failed its `build` job, which logged testA and testB. Attempt 2
    passed, so the SHA's latest attempt passes. Both failures later passed.

    PR 2 head 2...: run 2 failed `build`, which logged testC, and was never rerun. The SHA fails, so
    that failure did not later pass.

    PR 3 head 3...: run 3 produced only a `lint` job, which logged testD. No required check ran,
    so the SHA is unmeasured and the mark is unknown.
    """
    b.pr(1, ago(5), merged=ago(4), head="1" * 40)
    b.run(1, 1, ago(5), "1" * 40, attempt=1, conclusion="failure")
    b.run(1, 1, ago(5), "1" * 40, attempt=2)
    first = b.job(1, "build", ago(5), attempt=1, conclusion="failure")
    b.job(1, "build", ago(5, 2), attempt=2)
    b.pr(2, ago(5), merged=ago(4), head="2" * 40)
    b.run(2, 2, ago(5), "2" * 40, conclusion="failure")
    second = b.job(2, "build", ago(5), conclusion="failure")
    b.pr(3, ago(5), merged=ago(4), head="3" * 40)
    b.run(3, 3, ago(5), "3" * 40)
    third = b.job(3, "lint", ago(5))
    b.rows["test_failures"] = [failure_record(first, "testA", "testB"), failure_record(second, "testC"),
                               failure_record(third, "testD")]
    return b


def test_analyze_marks_each_failure_by_whether_its_sha_later_passed_and_never_stores_the_mark(
        tmp_path: Path) -> None:
    report = run_analyze(failure_scenario(Built()), tmp_path)["test_failures"]

    assert [(f["failure"]["test"], f["head_sha"][0], f["pr"], f["later_passed"]) for f in report["failures"]] == [
        ("testA", "1", 1, True), ("testB", "1", 1, True), ("testC", "2", 2, False), ("testD", "3", 3, None)]
    assert (report["records"], report["later_passed"], report["not_passed"], report["unknown"]) == (3, 2, 1, 1)
    assert report["pattern_fingerprints"] == ["f" * 64]
    assert "later_passed" not in cm.FIELDS["test_failures"] and "later_passed" not in cm.FIELDS["phases"]
    assert "later_passed" not in (tmp_path / "test_failures.jsonl").read_text()


def test_analyze_notes_failures_extracted_by_different_pattern_files(tmp_path: Path) -> None:
    b = failure_scenario(Built())
    b.rows["test_failures"][1]["pattern_fingerprint"] = "e" * 64

    report = run_analyze(b, tmp_path)

    assert report["test_failures"]["pattern_fingerprints"] == ["e" * 64, "f" * 64]
    assert any("2 different pattern files" in note for note in report["notes"])


def test_analyze_reports_no_failures_when_logs_never_ran(tmp_path: Path) -> None:
    report = run_analyze(hand_scenario(Built()), tmp_path)["test_failures"]

    assert report["failures"] == [] and report["records"] == 0 and report["pattern_fingerprints"] == []


def test_analyze_refuses_a_log_table_that_holds_a_newer_schema_version(tmp_path: Path) -> None:
    b = failure_scenario(Built())
    b.rows["test_failures"][0]["schema_version"] = cm.SCHEMA_VERSION + 1
    b.write(tmp_path)

    with pytest.raises(cm.TableError, match="newer"):
        cm.analyze(tmp_path, SLUG, ANCHOR, {}, "")


def test_the_text_report_lists_each_failure_with_its_mark(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    failure_scenario(Built()).write(tmp_path)

    code = cm.main(["analyze", "--tables", str(tmp_path), "--anchor", "2026-11-29"])
    text = capsys.readouterr().out

    assert code == 0
    assert "Extracted test failures: 4 in 3 job record(s), 2 on a SHA that later passed, 1 on one that did not, " \
           "1 unknown" in text
    assert '{"test": "testC"}, not passed' in text


@pytest.mark.parametrize(("text", "gone"), [
    ("gh: Not Found (HTTP 404)", True),
    ("HTTP 410: Gone", True),
    ("HTTP 404: Not Found (https://api.github.com/repos/o/r)", True),
    ("gh api repos/o/r/actions/jobs/14041/logs exited 1", False),
    ("gh api repos/o/r/actions/jobs/41041/logs exited 1", False),
    ("HTTP 500: server error", False),
])
def test_only_an_http_status_or_its_reason_reads_as_gone_never_a_job_id_in_the_message(text: str, gone: bool) -> None:
    assert cm.is_gone(pr_watch.GhError(text)) is gone
