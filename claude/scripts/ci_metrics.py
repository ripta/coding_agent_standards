#!/usr/bin/env python3
"""Measure how pull requests iterate through CI on GitHub Actions.

    python3 ci_metrics.py [--repo OWNER/NAME] collect --out DIR --since DATE [--until DATE] [--override FILE]

`collect` pulls PRs, PR timelines, workflow runs, job attempts, and commit trees for one repository
through `gh api`, and writes one JSONL file per table into DIR: `prs`, `runs`, `jobs`, `steps`,
`timeline_events`, `trees`, and `facts`. Every record carries the repository's `owner/name` and a
`schema_version`, so files from several repositories concatenate. DuckDB reads them as they are.
Only `collect` exists so far. The analyzer and the log extractor are separate subcommands that
have not landed.

Run it from inside the repository's checkout, or pass the global `--repo OWNER/NAME` before the
subcommand. One invocation names one repository.

`gh` reads its credentials from ~/.config/gh, which a sandboxed shell cannot read, so run this
script through cg or with the sandbox disabled.

Dates are `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SSZ`, in UTC. `--until` defaults to now. A PR is in
scope when it was updated since `--since` and opened before `--until`. Runs are listed from the
earlier of the first in-scope PR's open time and 30 days before `--since`, since GitHub lets a
workflow run be re-run for up to 30 days after its initial run. A run created before `--since` and
re-run inside the range is then listed, and its new attempt is fetched.

Re-collecting is safe to repeat, and safe to run twice at once into one directory. Each table is
keyed, and a fetch overlays only the records it returned. A record the fetch did not return stays,
since deleted runs, deleted forks, and expired logs cannot be fetched again. A record that was
complete and unchanged is not fetched again.

A table that holds a `schema_version` newer than this script's is refused. Older records are
migrated while the table is rewritten.

Each table keeps an allowlist of fields. Titles, bodies, commit messages, and author names and
emails are never stored. The tables are meant to upload as they are.

Facts the repository can tell are derived and written to `facts` with their source and
`observed_at`: the default branch, the required checks, and the workflow-file changes that reached
the default branch. A JSON override file passed with `--override` replaces any of them. Nothing has
to be committed in the repository. Its keys are:

    default_branch           the branch the required checks and workflow history are read from
    required_checks          a list of check names, which skips reading protection
    costly_runner_classes    a list of runner classes whose job-minutes count as cost
    runner_cap               the most concurrent jobs the repository's runners allow
    periods                  a list of pipeline-change boundaries, which skips reading history

A pattern file for the log extractor will be documented here when that subcommand lands.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import math
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

sys.path.insert(0, str(Path(__file__).parent))

import pr_watch  # noqa: E402

SCHEMA_VERSION = 1

# GitHub lets a workflow run be re-run for up to 30 days after its initial run.
LEAD_DAYS = 30

# A run listing returns an empty page, with no error, once it passes this many results.
LIST_CAP = 1000
PER_PAGE = 100

PR_EVENTS = ("pull_request", "pull_request_target")
QUEUE_BRANCH = re.compile(r"^gh-readonly-queue/.+/pr-(\d+)-[0-9a-f]+$")
WORKFLOW_DIR = ".github/workflows"
GONE = ("404", "410", "Not Found", "Gone")

OVERRIDE_KEYS = ("default_branch", "required_checks", "costly_runner_classes", "runner_cap", "periods")

TABLES = ("prs", "runs", "jobs", "steps", "timeline_events", "trees", "facts")

KEYS: dict[str, tuple[str, ...]] = {
    "prs": ("repo", "number"),
    "runs": ("repo", "id", "attempt"),
    "jobs": ("repo", "run_id", "attempt", "id"),
    "steps": ("repo", "job_id", "number"),
    "timeline_events": ("repo", "pr", "event", "event_key"),
    "trees": ("repo", "sha"),
    "facts": ("repo", "fact"),
}

# The allowlist. A record holds exactly these fields, with null where one does not apply.
FIELDS: dict[str, tuple[str, ...]] = {
    "prs": ("repo", "number", "state", "draft", "created_at", "updated_at", "closed_at", "merged_at",
            "merge_commit_sha", "head_sha", "head_ref", "head_repo", "base_ref", "schema_version"),
    "runs": ("repo", "id", "attempt", "name", "workflow_id", "path", "event", "status", "conclusion", "head_sha",
             "head_branch", "head_repo", "created_at", "run_started_at", "updated_at", "pull_requests",
             "pr_number", "pr_join", "pr_candidates", "schema_version"),
    "jobs": ("repo", "id", "run_id", "attempt", "name", "status", "conclusion", "created_at", "started_at",
             "completed_at", "labels", "head_sha", "workflow_name", "carried_over", "schema_version"),
    "steps": ("repo", "job_id", "number", "name", "status", "conclusion", "started_at", "completed_at",
              "schema_version"),
    "timeline_events": ("repo", "pr", "event", "event_key", "event_id", "sha", "actor", "created_at", "state",
                        "schema_version"),
    "trees": ("repo", "sha", "tree", "parents", "schema_version"),
    "facts": ("repo", "fact", "value", "source", "observed_at", "schema_version"),
}

# Fields recomputed from stored inputs on every rewrite. A record that lacks one is not refetched.
DERIVED: dict[str, tuple[str, ...]] = {
    "runs": ("pr_number", "pr_join", "pr_candidates"),
    "jobs": ("carried_over",),
}

# Each entry migrates a record from the version it is keyed by to the next one.
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}

# Event types whose SHA the join reads, and the timeline field that holds it.
EVENT_SHA_FIELD = {"committed": "sha", "head_ref_force_pushed": "commit_id", "merged": "commit_id"}


class CollectError(Exception):
    pass


class TableError(CollectError):
    pass


# -- time ----------------------------------------------------------------------------------------


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text: str) -> datetime:
    text = text.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError as e:
        raise CollectError(f"cannot read the date {text!r}. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ") from e


# -- gh ------------------------------------------------------------------------------------------

SLEEP: Callable[[float], None] = time.sleep
RATE_RETRIES = 5


def gh_json(args: list[str]) -> Any:
    return pr_watch.gh_json(args)


def rate_limited(error: Exception) -> bool:
    text = str(error).lower()
    return "rate limit" in text or "http 429" in text or "abuse detection" in text


def is_gone(error: Exception) -> bool:
    text = str(error)
    return any(marker in text for marker in GONE)


def api(path: str) -> Any:
    for attempt in range(RATE_RETRIES + 1):
        try:
            return gh_json(["api", path])
        except pr_watch.GhError as e:
            if attempt < RATE_RETRIES and rate_limited(e):
                SLEEP(min(60 * 2 ** attempt, 900))
                continue
            raise
    raise AssertionError("unreachable")


def with_query(path: str, **params: Any) -> str:
    separator = "&" if "?" in path else "?"
    return path + separator + "&".join(f"{k}={v}" for k, v in params.items())


def pages(path: str, key: str | None = None) -> Iterator[list[dict[str, Any]]]:
    page = 1
    while True:
        data = api(with_query(path, per_page=PER_PAGE, page=page))
        items = data[key] if key else data
        yield items
        if len(items) < PER_PAGE:
            return
        page += 1


# -- records -------------------------------------------------------------------------------------


def record_key(table: str, record: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(record.get(field) for field in KEYS[table])


def sort_key(key: tuple[Any, ...]) -> tuple[str, ...]:
    return tuple("" if part is None else str(part) for part in key)


def full_name(repo: dict[str, Any] | None) -> str | None:
    return (repo or {}).get("full_name")


def login(actor: dict[str, Any] | None) -> str | None:
    return (actor or {}).get("login")


def pr_record(slug: str, raw: dict[str, Any]) -> dict[str, Any]:
    head = raw.get("head") or {}
    return {
        "repo": slug,
        "number": raw["number"],
        "state": raw.get("state"),
        "draft": raw.get("draft"),
        "created_at": raw.get("created_at"),
        "updated_at": raw.get("updated_at"),
        "closed_at": raw.get("closed_at"),
        "merged_at": raw.get("merged_at"),
        "merge_commit_sha": raw.get("merge_commit_sha"),
        "head_sha": head.get("sha"),
        "head_ref": head.get("ref"),
        "head_repo": full_name(head.get("repo")),
        "base_ref": (raw.get("base") or {}).get("ref"),
        "schema_version": SCHEMA_VERSION,
    }


def run_record(slug: str, raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "repo": slug,
        "id": raw["id"],
        "attempt": raw.get("run_attempt") or 1,
        "name": raw.get("name"),
        "workflow_id": raw.get("workflow_id"),
        "path": raw.get("path"),
        "event": raw.get("event"),
        "status": raw.get("status"),
        "conclusion": raw.get("conclusion"),
        "head_sha": raw.get("head_sha"),
        "head_branch": raw.get("head_branch"),
        "head_repo": full_name(raw.get("head_repository")),
        "created_at": raw.get("created_at"),
        "run_started_at": raw.get("run_started_at"),
        "updated_at": raw.get("updated_at"),
        "pull_requests": [p["number"] for p in raw.get("pull_requests") or [] if p.get("number") is not None],
        "pr_number": None,
        "pr_join": None,
        "pr_candidates": [],
        "schema_version": SCHEMA_VERSION,
    }


def job_record(slug: str, raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "repo": slug,
        "id": raw["id"],
        "run_id": raw.get("run_id"),
        "attempt": raw.get("run_attempt") or 1,
        "name": raw.get("name"),
        "status": raw.get("status"),
        "conclusion": raw.get("conclusion"),
        "created_at": raw.get("created_at"),
        "started_at": raw.get("started_at"),
        "completed_at": raw.get("completed_at"),
        "labels": list(raw.get("labels") or []),
        "head_sha": raw.get("head_sha"),
        "workflow_name": raw.get("workflow_name"),
        "carried_over": None,
        "schema_version": SCHEMA_VERSION,
    }


def step_records(slug: str, raw_job: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "repo": slug,
            "job_id": raw_job["id"],
            "number": step.get("number"),
            "name": step.get("name"),
            "status": step.get("status"),
            "conclusion": step.get("conclusion"),
            "started_at": step.get("started_at"),
            "completed_at": step.get("completed_at"),
            "schema_version": SCHEMA_VERSION,
        }
        for step in raw_job.get("steps") or []
    ]


def event_record(slug: str, number: int, raw: dict[str, Any]) -> dict[str, Any]:
    kind = raw.get("event")
    sha_field = EVENT_SHA_FIELD.get(kind)
    sha = raw.get(sha_field) if sha_field else None
    event_id = raw.get("id")
    created = raw.get("created_at") or raw.get("submitted_at")
    # A commit event has no id, so it keys by its SHA. Anything else without an id keys by its time.
    event_key = str(event_id) if event_id is not None else (sha or created or "")
    return {
        "repo": slug,
        "pr": number,
        "event": kind,
        "event_key": event_key,
        "event_id": event_id,
        "sha": sha,
        "actor": login(raw.get("actor") or raw.get("user")),
        "created_at": raw.get("created_at") if kind != "reviewed" else raw.get("submitted_at"),
        "state": raw.get("state") if kind == "reviewed" else None,
        "schema_version": SCHEMA_VERSION,
    }


def tree_record(slug: str, sha: str, raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "repo": slug,
        "sha": sha,
        "tree": (raw.get("tree") or {}).get("sha"),
        "parents": [p.get("sha") for p in raw.get("parents") or []],
        "schema_version": SCHEMA_VERSION,
    }


def fact_record(slug: str, fact: str, value: Any, source: str, observed_at: str) -> dict[str, Any]:
    return {"repo": slug, "fact": fact, "value": value, "source": source, "observed_at": observed_at,
            "schema_version": SCHEMA_VERSION}


def lacks_fields(table: str, record: dict[str, Any]) -> bool:
    derived = DERIVED.get(table, ())
    return any(field not in record for field in FIELDS[table] if field not in derived)


def outside_allowlist(table: str, record: dict[str, Any]) -> list[str]:
    return sorted(set(record) - set(FIELDS[table]))


# -- tables --------------------------------------------------------------------------------------


def table_path(out: Path, table: str) -> Path:
    return out / f"{table}.jsonl"


def migrate(table: str, record: dict[str, Any]) -> dict[str, Any]:
    version = record.get("schema_version")
    if not isinstance(version, int):
        raise TableError(f"a {table} record has no schema_version, so it was not written by this script")
    if version > SCHEMA_VERSION:
        raise TableError(
            f"{table} holds schema_version {version}, newer than the {SCHEMA_VERSION} this ci_metrics.py writes. "
            f"Update the coding-standards plugin to a version that writes schema_version {version} or later"
        )
    while version < SCHEMA_VERSION:
        record = MIGRATIONS[version](record)
        version += 1
        record["schema_version"] = version
    return record


def read_table(out: Path, table: str) -> list[dict[str, Any]]:
    path = table_path(out, table)
    try:
        text = path.read_text()
    except FileNotFoundError:
        return []
    records = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError as e:
            raise TableError(f"{path}:{number} is not JSON: {e}") from e
        records.append(migrate(table, record))
    return records


def write_table(out: Path, table: str, records: list[dict[str, Any]]) -> None:
    path = table_path(out, table)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        for record in sorted(records, key=lambda r: sort_key(record_key(table, r))):
            f.write(json.dumps(record, sort_keys=True) + "\n")
    os.replace(tmp, path)


@contextlib.contextmanager
def locked(path: Path) -> Iterator[None]:
    with open(str(path) + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def merge_table(out: Path, table: str, fetched: list[dict[str, Any]],
                derive: Callable[[list[dict[str, Any]]], None] | None = None) -> list[dict[str, Any]]:
    """Overlay `fetched` on the stored table by key, and write the result.

    The table is read again under its lock, so a collector that wrote since this one started is kept.
    """
    for record in fetched:
        extra = outside_allowlist(table, record)
        if extra:
            raise CollectError(f"a {table} record carries fields outside its allowlist: {extra}")
    with locked(table_path(out, table)):
        merged = {record_key(table, r): r for r in read_table(out, table)}
        for record in fetched:
            merged[record_key(table, record)] = record
        records = list(merged.values())
        if derive:
            derive(records)
        write_table(out, table, records)
    return records


def check_versions(out: Path) -> None:
    for table in TABLES:
        read_table(out, table)


# -- runner classes and checks -------------------------------------------------------------------


def runner_class(labels: list[str]) -> str:
    """Classify a job's runner by its labels. A job's name says nothing about where it ran."""
    lowered = [label.lower() for label in labels]
    if any(label.startswith("macos") or label in ("mac", "osx") for label in lowered):
        family = "macos"
    elif any(label.startswith("windows") or label == "windows" for label in lowered):
        family = "windows"
    elif any(label.startswith("ubuntu") or "linux" in label for label in lowered):
        family = "linux"
    else:
        family = "unknown"
    return f"self-hosted-{family}" if "self-hosted" in lowered else family


def jobs_for_check(check: str, jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the jobs that produce a required check.

    A check run is named exactly as the job is, so a matrix job is `name (value)` and a job of a
    reusable workflow is `caller / job`. The names need no parsing.
    """
    return [job for job in jobs if job.get("name") == check]


def first_head_sha(runs: list[dict[str, Any]]) -> str | None:
    """Return a PR's first head SHA from its joined runs.

    A timeline cannot say it. Commit events carry no time, and a force-push event carries only the
    SHA it moved to, so the head the PR opened with is not recorded. The head SHA of the earliest
    PR-event run is.
    """
    candidates = [r for r in runs if r.get("event") in PR_EVENTS and r.get("created_at")]
    if not candidates:
        return None
    return min(candidates, key=lambda r: (r["created_at"], r["id"]))["head_sha"]


# -- join ----------------------------------------------------------------------------------------


def join_runs(runs: list[dict[str, Any]], prs: list[dict[str, Any]], timeline: list[dict[str, Any]]) -> None:
    """Set `pr_number`, `pr_join`, and `pr_candidates` on every run, from stored inputs only.

    The join runs in this order. A run's `pull_requests` array names its PR. Otherwise a
    `pull_request` or `pull_request_target` run joins the PR whose head pointed at its SHA, inside
    the PR's open-to-close window, with a matching head repo when both are known. A `merge_group`
    run joins the PR its queue branch names. Then a PR-event run joins a PR whose head repo and head
    branch it matches, which covers a SHA a force-push removed from the timeline. Last, a PR whose
    head repo was deleted joins by head branch and window alone.
    """
    shas: dict[tuple[str, int], set[str]] = {}
    for event in timeline:
        if event.get("sha"):
            shas.setdefault((event["repo"], event["pr"]), set()).add(event["sha"])

    by_repo: dict[str, list[dict[str, Any]]] = {}
    for pr in prs:
        known = set(shas.get((pr["repo"], pr["number"]), set()))
        if pr.get("head_sha"):
            known.add(pr["head_sha"])
        by_repo.setdefault(pr["repo"], []).append({"pr": pr, "shas": known})

    def in_window(entry: dict[str, Any], run: dict[str, Any]) -> bool:
        pr, created = entry["pr"], run.get("created_at") or ""
        return bool(pr.get("created_at")) and pr["created_at"] <= created and (
            not pr.get("closed_at") or created <= pr["closed_at"])

    def repos_agree(entry: dict[str, Any], run: dict[str, Any]) -> bool:
        a, b = entry["pr"].get("head_repo"), run.get("head_repo")
        return a is None or b is None or a == b

    def pick(entries: list[dict[str, Any]]) -> tuple[int | None, list[int]]:
        if not entries:
            return None, []
        ordered = sorted(entries, key=lambda e: (e["pr"]["created_at"], e["pr"]["number"]), reverse=True)
        numbers = sorted(e["pr"]["number"] for e in entries)
        return ordered[0]["pr"]["number"], numbers if len(numbers) > 1 else []

    for run in runs:
        entries = by_repo.get(run["repo"], [])
        event = run.get("event")
        number: int | None = None
        method: str | None = None
        candidates: list[int] = []

        if run.get("pull_requests"):
            number, method = run["pull_requests"][0], "array"
        if number is None and event in PR_EVENTS:
            number, candidates = pick([e for e in entries if run.get("head_sha") in e["shas"]
                                       and in_window(e, run) and repos_agree(e, run)])
            method = "head_sha" if number is not None else None
        if number is None and event == "merge_group":
            match = QUEUE_BRANCH.match(run.get("head_branch") or "")
            if match:
                number, method = int(match.group(1)), "merge_queue"
        if number is None and event in PR_EVENTS:
            number, candidates = pick([e for e in entries if e["pr"].get("head_repo") is not None
                                       and e["pr"].get("head_repo") == run.get("head_repo")
                                       and e["pr"].get("head_ref") == run.get("head_branch") and in_window(e, run)])
            method = "head_branch" if number is not None else None
        if number is None and event in PR_EVENTS:
            number, candidates = pick([e for e in entries if e["pr"].get("head_repo") is None
                                       and e["pr"].get("head_ref") == run.get("head_branch") and in_window(e, run)])
            method = "branch_window" if number is not None else None

        run["pr_number"], run["pr_join"], run["pr_candidates"] = number, method, candidates


# -- derived job fields --------------------------------------------------------------------------


def flag_carried_over(jobs: list[dict[str, Any]], run_started: dict[tuple[str, int, int], str | None]) -> None:
    """Flag a job row whose start precedes its own attempt's start.

    A failed-jobs-only rerun lists every job that already passed under the new attempt, with new
    ids and the old times. The rule reads only the attempt's own start, so it needs no rows from
    earlier attempts. A row whose run was never collected stays unknown.
    """
    for job in jobs:
        started = job.get("started_at")
        attempt_start = run_started.get((job["repo"], job.get("run_id"), job.get("attempt")))
        if not started:
            job["carried_over"] = False
        elif attempt_start is None:
            job["carried_over"] = None
        else:
            job["carried_over"] = started < attempt_start


# -- listing -------------------------------------------------------------------------------------


def list_window(slug: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
    """List runs created in [start, end], splitting any window the listing cannot page through."""
    if start > end:
        return []
    path = f"repos/{slug}/actions/runs?created={iso(start)}..{iso(end)}"
    first = api(with_query(path, per_page=PER_PAGE, page=1))
    total = first.get("total_count", 0)

    if total > LIST_CAP:
        if start == end:
            raise CollectError(f"{iso(start)} holds {total} runs, more than the {LIST_CAP} one listing can page")
        middle = start + timedelta(seconds=int((end - start).total_seconds()) // 2)
        return list_window(slug, start, middle) + list_window(slug, middle + timedelta(seconds=1), end)

    found: dict[int, dict[str, Any]] = {run["id"]: run for run in first.get("workflow_runs") or []}
    for page in range(2, math.ceil(total / PER_PAGE) + 1):
        items = api(with_query(path, per_page=PER_PAGE, page=page)).get("workflow_runs") or []
        if not items:
            raise CollectError(f"runs {iso(start)}..{iso(end)}: page {page} came back empty before total_count "
                               f"{total} was reached")
        for run in items:
            found[run["id"]] = run
    if len(found) != total:
        raise CollectError(f"runs {iso(start)}..{iso(end)}: listed {len(found)} distinct runs but total_count "
                           f"says {total}")
    return list(found.values())


def list_prs(slug: str, since: datetime, until: datetime) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    for items in pages(f"repos/{slug}/pulls?state=all&sort=updated&direction=desc"):
        for raw in items:
            if raw["updated_at"] >= iso(since) and raw["created_at"] <= iso(until):
                selected.append(raw)
        if items and items[-1]["updated_at"] < iso(since):
            break
    return selected


# -- facts ---------------------------------------------------------------------------------------


def required_checks_fact(slug: str, branch: str) -> dict[str, Any]:
    """Read the required checks, keeping "none" apart from "could not be read".

    The branch endpoint is the classic source, since its `protection` object needs no admin
    rights. One unreadable source makes the whole gate unreadable, never a partial one.
    """
    read = pr_watch.read_protection(slug, branch, pr_watch.CLASSIC_BRANCH, fetch=lambda args: gh_json(args))
    if read.unreadable:
        return {"status": "unreadable", "checks": None, "unreadable": read.unreadable}
    checks = (read.protection or {}).get("required_checks") or []
    return {"status": "read" if checks else "none", "checks": checks, "unreadable": []}


def workflow_changes(slug: str, branch: str, since: datetime, known: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """List the commits that changed workflow files on the default branch, dated by reaching it.

    A change reached the branch when its PR merged. A commit pushed straight to the branch reached
    it at its own date.
    """
    by_sha = {entry["sha"]: entry for entry in known}
    path = f"repos/{slug}/commits?sha={branch}&path={WORKFLOW_DIR}&since={iso(since)}"
    result: list[dict[str, Any]] = []
    for items in pages(path):
        for listed in items:
            sha = listed["sha"]
            if sha in by_sha:
                result.append(by_sha[sha])
                continue
            try:
                detail = api(f"repos/{slug}/commits/{sha}")
                pulls = api(f"repos/{slug}/commits/{sha}/pulls")
            except pr_watch.GhError as e:
                if is_gone(e):
                    continue
                raise
            paths = sorted(f["filename"] for f in detail.get("files") or []
                           if f["filename"].startswith(WORKFLOW_DIR + "/"))
            merged = [p["merged_at"] for p in pulls if p.get("merged_at")]
            if merged:
                reached, via = min(merged), "pull"
            else:
                reached, via = ((listed.get("commit") or {}).get("committer") or {}).get("date"), "commit"
            result.append({"sha": sha, "paths": paths, "reached_at": reached, "via": via})

    # A narrower range lists fewer commits. The fact is one record, so entries this listing did not
    # return are kept, as every other table keeps a record a fetch missed.
    listed = {entry["sha"] for entry in result}
    return result + [entry for entry in known if entry["sha"] not in listed]


def load_override(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise CollectError(f"cannot read the override file {path}: {e}") from e
    if not isinstance(data, dict):
        raise CollectError(f"the override file {path} must hold a JSON object")
    unknown = sorted(set(data) - set(OVERRIDE_KEYS))
    if unknown:
        raise CollectError(f"the override file {path} has unknown keys {unknown}. Known keys: {list(OVERRIDE_KEYS)}")
    return data


# -- collect -------------------------------------------------------------------------------------


def needs_fetch(table: str, stored: dict[str, Any] | None, terminal: bool) -> bool:
    return stored is None or not terminal or lacks_fields(table, stored)


def collect(slug: str, out: Path, since: datetime, until: datetime, override: dict[str, Any],
            override_source: str, now: datetime) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    check_versions(out)

    observed = iso(now)
    end = min(until, now)
    stats: dict[str, Any] = {"gone": 0, "fetched": {}}
    facts: list[dict[str, Any]] = []

    def add_fact(name: str, value: Any, source: str) -> None:
        facts.append(fact_record(slug, name, value, source, observed))

    if "default_branch" in override:
        branch = override["default_branch"]
        add_fact("default_branch", branch, override_source)
    else:
        branch = api(f"repos/{slug}")["default_branch"]
        add_fact("default_branch", branch, "api:repos")

    if "required_checks" in override:
        value = {"status": "read" if override["required_checks"] else "none",
                 "checks": list(override["required_checks"]), "unreadable": []}
        add_fact("required_checks", value, override_source)
    else:
        add_fact("required_checks", required_checks_fact(slug, branch), "api:rules+branches")
    for name in ("costly_runner_classes", "runner_cap"):
        if name in override:
            add_fact(name, override[name], override_source)

    stored_prs = {r["number"]: r for r in read_table(out, "prs") if r["repo"] == slug}
    stored_runs = {(r["id"], r["attempt"]): r for r in read_table(out, "runs") if r["repo"] == slug}

    # A child row that lacks a field this version writes sends its parent to be fetched again.
    stored_jobs = [r for r in read_table(out, "jobs") if r["repo"] == slug]
    job_attempt = {j["id"]: (j["run_id"], j["attempt"]) for j in stored_jobs}
    stale_attempts = {(j["run_id"], j["attempt"]) for j in stored_jobs if lacks_fields("jobs", j)}
    stale_attempts |= {job_attempt[s["job_id"]] for s in read_table(out, "steps")
                       if s["repo"] == slug and s["job_id"] in job_attempt and lacks_fields("steps", s)}
    stale_timelines = {e["pr"] for e in read_table(out, "timeline_events")
                       if e["repo"] == slug and lacks_fields("timeline_events", e)}

    raw_prs = list_prs(slug, since, until)
    pr_records = [pr_record(slug, raw) for raw in raw_prs]
    event_records: list[dict[str, Any]] = []
    stats["prs"] = len(pr_records)
    timelines = 0
    for record in pr_records:
        stored = stored_prs.get(record["number"])
        terminal = (stored is not None and stored["state"] == "closed"
                    and stored["updated_at"] == record["updated_at"])
        if not needs_fetch("prs", stored, terminal) and record["number"] not in stale_timelines:
            continue
        try:
            for items in pages(f"repos/{slug}/issues/{record['number']}/timeline"):
                event_records += [event_record(slug, record["number"], raw) for raw in items]
        except pr_watch.GhError as e:
            if not is_gone(e):
                raise
            stats["gone"] += 1
        timelines += 1
    stats["fetched"]["timelines"] = timelines

    opened = [r["created_at"] for r in pr_records if r.get("created_at")]
    lead = iso(since - timedelta(days=LEAD_DAYS))
    start = parse_time(min(opened + [lead]))
    raw_runs = list_window(slug, start, end)
    stats["runs_listed"] = len(raw_runs)

    run_records: list[dict[str, Any]] = []
    job_records: list[dict[str, Any]] = []
    step_records_out: list[dict[str, Any]] = []
    jobs_fetched = 0

    def fetch_attempt(run_id: int, attempt: int, listed: dict[str, Any] | None) -> None:
        nonlocal jobs_fetched
        try:
            raw_run = listed or api(f"repos/{slug}/actions/runs/{run_id}/attempts/{attempt}")
            raw_jobs: list[dict[str, Any]] = []
            for items in pages(f"repos/{slug}/actions/runs/{run_id}/attempts/{attempt}/jobs", "jobs"):
                raw_jobs += items
        except pr_watch.GhError as e:
            if not is_gone(e):
                raise
            stats["gone"] += 1
            return
        jobs_fetched += 1
        run_records.append(run_record(slug, raw_run))
        for raw_job in raw_jobs:
            job_records.append(job_record(slug, raw_job))
            step_records_out.extend(step_records(slug, raw_job))

    for raw in raw_runs:
        latest = raw.get("run_attempt") or 1
        stored = stored_runs.get((raw["id"], latest))
        terminal = (stored is not None and stored["status"] == "completed"
                    and stored["updated_at"] == raw.get("updated_at"))
        if needs_fetch("runs", stored, terminal) or (raw["id"], latest) in stale_attempts:
            fetch_attempt(raw["id"], latest, raw)
        else:
            run_records.append(run_record(slug, raw))
        for attempt in range(1, latest):
            earlier = stored_runs.get((raw["id"], attempt))
            if (needs_fetch("runs", earlier, earlier is not None and earlier["status"] == "completed")
                    or (raw["id"], attempt) in stale_attempts):
                fetch_attempt(raw["id"], attempt, None)
    stats["fetched"]["run_attempts"] = jobs_fetched

    default_runs = [r for r in run_records if r["event"] == "merge_group"
                    or (r["event"] == "push" and r["head_branch"] == branch)]
    wanted = {r["head_sha"] for r in default_runs if r.get("head_sha")}
    wanted |= {r["head_sha"] for r in pr_records if r.get("head_sha")}
    wanted |= {r["merge_commit_sha"] for r in pr_records if r.get("merge_commit_sha")}
    wanted |= {e["sha"] for e in event_records if e.get("sha")}
    stored_trees = {r["sha"] for r in read_table(out, "trees") if r["repo"] == slug and not lacks_fields("trees", r)}
    tree_records: list[dict[str, Any]] = []
    for sha in sorted(wanted - stored_trees):
        try:
            tree_records.append(tree_record(slug, sha, api(f"repos/{slug}/git/commits/{sha}")))
        except pr_watch.GhError as e:
            if not is_gone(e):
                raise
            stats["gone"] += 1
    stats["fetched"]["trees"] = len(tree_records)

    if "periods" in override:
        add_fact("workflow_changes", override["periods"], override_source)
    else:
        previous = next((r["value"] for r in read_table(out, "facts")
                         if r["repo"] == slug and r["fact"] == "workflow_changes"), [])
        add_fact("workflow_changes", workflow_changes(slug, branch, start, previous or []), "api:commits")

    # The tables are written leaves first. A PR and a run are the markers that say their children were
    # stored, so a collect that stops partway fetches them again.
    merge_table(out, "timeline_events", event_records)
    merge_table(out, "trees", tree_records)
    merge_table(out, "facts", facts)
    merge_table(out, "prs", pr_records)

    fetched_started = {(r["repo"], r["id"], r["attempt"]): r["run_started_at"] for r in run_records}

    def derive_jobs(records: list[dict[str, Any]]) -> None:
        started = {(r["repo"], r["id"], r["attempt"]): r["run_started_at"] for r in read_table(out, "runs")}
        started.update(fetched_started)
        flag_carried_over(records, started)

    merge_table(out, "jobs", job_records, derive_jobs)
    merge_table(out, "steps", step_records_out)

    def derive_runs(records: list[dict[str, Any]]) -> None:
        join_runs(records, read_table(out, "prs"), read_table(out, "timeline_events"))

    merge_table(out, "runs", run_records, derive_runs)

    stats["rows"] = {table: len(read_table(out, table)) for table in TABLES}
    stats["required_checks"] = next(f["value"]["status"] for f in facts if f["fact"] == "required_checks")
    return stats


# -- command line --------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Measure how PRs iterate through CI on GitHub Actions.")
    parser.add_argument("--repo", help="OWNER/NAME. Defaults to the checkout's repository.")
    sub = parser.add_subparsers(dest="command", required=True)

    collect_parser = sub.add_parser("collect", help="Write the JSONL tables for one repository.")
    collect_parser.add_argument("--out", required=True, type=Path, help="directory that holds the tables")
    collect_parser.add_argument("--since", required=True, help="start of the range, in UTC")
    collect_parser.add_argument("--until", help="end of the range, in UTC. Defaults to now.")
    collect_parser.add_argument("--override", type=Path, help="JSON file that replaces derived facts")
    return parser


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    try:
        owner, name = pr_watch.repo_slug(args.repo)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        since = parse_time(args.since)
        until = parse_time(args.until) if args.until else now
        override = load_override(args.override)
        stats = collect(f"{owner}/{name}", args.out, since, until, override,
                        f"override:{args.override}" if args.override else "", now)
    except (CollectError, pr_watch.GhError) as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        return 1
    print(json.dumps(stats, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
