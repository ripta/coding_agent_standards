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
