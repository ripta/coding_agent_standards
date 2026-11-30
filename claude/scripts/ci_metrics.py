#!/usr/bin/env python3
"""Measure how pull requests iterate through CI on GitHub Actions.

    python3 ci_metrics.py [--repo OWNER/NAME] collect --out DIR --since DATE [--until DATE] [--override FILE]
    python3 ci_metrics.py [--repo OWNER/NAME] analyze --tables DIR --anchor DATE [--override FILE] [--json]
    python3 ci_metrics.py [--repo OWNER/NAME] logs --tables DIR --cache DIR --patterns FILE

`collect` pulls PRs, PR timelines, workflow runs, job attempts, and commit trees for one repository
through `gh api`, and writes one JSONL file per table into DIR: `prs`, `runs`, `jobs`, `steps`,
`timeline_events`, `trees`, and `facts`. Every record carries the repository's `owner/name` and a
`schema_version`, so files from several repositories concatenate. DuckDB reads them as they are.
`analyze` reads only those tables, the two log tables below, and an optional override file. It never
calls `gh`. `logs` writes the log tables, `test_failures` and `phases`, which `collect` never writes.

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

A `periods` entry is an object with `reached_at`, the time the change reached the default branch.
It may also carry `paths`, a list of workflow paths, and `sha` and `via`, which the report prints.
An entry with no `paths` applies to "(all workflows)". `collect` also writes a `collected_range`
fact, the list of `since` and `until` ranges it has covered, which `analyze` checks the window
against.

`analyze` takes the same override file, and applies it without a new collect. A costly runner class
given only there changes which PRs are code PRs, since no table stores that status. A runner
class, a runner cap, or a gate given there changes the report the same way. Pass `--repo` when the
tables hold more than one repository. `--anchor` is required, so the first-try figure is the same
on every rerun. The report prints every fact it used, with its source and `observed_at`. A fact
from the override file has a null `observed_at`.

How `analyze` reads the tables:

    A job's runner class comes from its labels. A job counts toward executions, job-minutes,
    queue time, and concurrency when it started, is not flagged `carried_over`, and has a runner
    class the costly list names. With no costly list, every class counts, no code and docs-only
    split is printed, and the report says so. A job row with an unknown `carried_over` is left out
    and counted in a note. A PR is a code PR when an expensive job started in any attempt of one of
    its `pull_request` or `pull_request_target` runs. A merge-group run, or a skipped or queued-out
    job, never makes one. No table stores that status.

    A head SHA is judged by the latest attempt of each run on it. With required checks, only the
    jobs that produced them count, carried-over rows included. A check from a cancelled run is
    cancelled whatever its job reported. The SHA fails when a check failed outside a cancelled run,
    even when another run was cancelled. Otherwise it is cancelled when any check is. It is
    unmeasured when no required check was produced or one has no conclusion yet. Otherwise it
    passes. A skipped or neutral check job passes, as GitHub treats it. With no required checks,
    the runs' own conclusions combine: `failure`, `timed_out`, and `startup_failure` fail, an
    all-skipped run is neutral, and `cancelled` and `action_required` are counted on their own.
    Unreadable protection stops `analyze` with an error that names the override key `required_checks`.

    Per-PR figures are runs, reruns, failed and cancelled runs by each run's own conclusion,
    job executions, expensive job-minutes, mean queue seconds, peak concurrency, occupancy of the
    runner cap, and the job-minutes of default-branch `push` runs on the PR's merge commit. A run's
    attempt 2 after an `action_required` attempt 1 is not a rerun. Each is summarized as n, min,
    median, mean, p90, and max over the PRs. The p90 is the nearest rank, ceil(0.9 * n). With no
    runner cap, occupancy is not computed, and the report gives the observed peak concurrency.

    Each default-branch push run on a merged PR's merge commit is retested, not retested, or
    unknown. It is retested when its tree equals the tree of a PR head, a run head, or a merge-group
    commit of the PR. A different tree is not retested only when a tested commit sits directly on
    the base tip the merge landed on, which shows the head was not behind the base. Every other
    case is unknown.

    Pipeline periods are kept per workflow path. Each boundary is the time the change reached the
    default branch, printed with its commit SHA, so a change committed one day and merged later
    starts its period at the merge.

The first-try figure is the `first_try` object of `analyze --json`. It is a stable contract, and
`report_version` at the top of the report is 1 for this shape. Its fields are:

    status        "rate", "no_rate", or "not_applicable"
    reason        "" for a rate, else "no_required_checks", "no_costly_runner_class",
                  "no_code_prs_in_window", or "every_first_try_left_out"
    message       the reason in words
    rate          failed first tries over the denominator, 0 to 1, or null with no rate
    numerator     first tries that failed and whose SHA never passed, or null
    denominator   numerator plus first tries that passed, or null
    later_passed  first tries that failed and whose SHA later passed. They are in neither count.
    left_out      {"cancelled": n, "unmeasured": n}, first tries left out of both counts
    override_key  the override key that fixes a missing mark, else null
    window        {"anchor", "start", "end", "days", "max_prs", "bound", "prs"}. The window holds
                  the merged code PRs from the last 50 merged within 90 days of the anchor. `bound` is
                  "count", "days", or "none", whichever cut PRs out. Open and closed-unmerged PRs
                  are never in it. `start` is the oldest included merge time when the count bound
                  binds, else the anchor less 90 days.
    collected     {"ranges", "collected_at", "covers_window", "data_age_days"}. `ranges` are the
                  collected `since` and `until` pairs, and `collected_at` is the latest fact
                  `observed_at`. `covers_window` is true when one joined range runs unbroken from
                  at or before the window start to the latest collected `until`. It is false
                  otherwise, and null when no range is recorded. `data_age_days` is the whole days
                  from that latest `until` to the anchor, 0 when it is later, or null with no range.
    details       one object per PR in the window: `pr`, `first_head_sha`, `outcome`, `reason`,
                  and `later_passed`

A first try is attempt 1 of every `pull_request` and `pull_request_target` run on a PR's first
head SHA, which is the head SHA of its earliest such run. A fork run whose attempt 1 awaited
approval is judged by its attempt 2. A `push` run on the PR branch is never a first try. A run a
later event creates on the first head SHA, such as `labeled`, is part of it. The attempts are judged
together by the SHA rules above, so required checks split across workflows combine. A first try
that was cancelled, or has no required check produced or no jobs collected, is left out.

`logs` reads the `jobs` table in DIR and fetches the log of each completed job that ran, except a
carried-over copy, into the cache directory the caller names. The cache is the caller's to delete.
A log already in the cache is not fetched again. A log that GitHub no longer serves, answered with
404 or 410, is listed under `expired` in the output, and the job keeps any record it already has.

The plugin ships no toolchain's patterns. Everything `logs` extracts comes from a JSON pattern file
the caller passes with `--patterns`. Examples for XCTest and Swift Testing sit beside the tests, in
fixtures/ci_metrics/. The file holds a `test_failures` list, a `phases` list, or both:

    {
      "test_failures": [{"pattern": "<regex>", "groups": ["suite", "test"]}],
      "phases": [{"name": "build", "start": "<regex>", "end": "<regex>", "groups": []}]
    }

A `test_failures` regex is searched in each log line, after the line's timestamp is removed. A
match yields one item that holds the groups the entry declares in `groups`. A group the regex names
but `groups` leaves out is never stored, so a pattern can match on text it must not keep. A line
that repeats an item adds nothing. A `phases` entry names a phase, and its `start` regex marks the
first line that begins it. Its `end` regex marks the first line after that which ends it. The item
holds the phase `name`, the timestamps of those two lines, and `seconds` between them. Its `groups`
are taken from the start line. A phase whose start never matches yields no item. A phase that
never ends has null end fields.

`logs` writes one record per repository, job, and attempt to each table whose section the pattern
file holds. A record carries its `items`, the `run_id`, and a `pattern_fingerprint`, the SHA-256 of
the pattern file's canonical JSON. A job whose record has this file's fingerprint is skipped. Any
other job is extracted again from its cached log, or from a fresh fetch, and its record is replaced
whole. A job with no failures still gets a record with no items. The tables follow the version and
merge rules of the others, and `logs` refuses one that holds a newer `schema_version`. A section
the pattern file no longer holds is left alone. Its records keep the fingerprint of the file that
wrote them, so a reader can tell they are stale.

`analyze` marks each stored failure by whether its head SHA later passed. The SHA is judged by the
latest attempt of each run on it, by the rules above. The mark is true when the SHA passed, false
when it failed or was cancelled, and null when it is unmeasured. The mark is never stored. It is the
`later_passed` field of each entry in the `test_failures` object of `analyze --json`.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import functools
import hashlib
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
GONE = re.compile(r"HTTP (404|410)\b|\bNot Found\b|\bGone\b")

OVERRIDE_KEYS = ("default_branch", "required_checks", "costly_runner_classes", "runner_cap", "periods")

TABLES = ("prs", "runs", "jobs", "steps", "timeline_events", "trees", "facts")

# Written by `logs`, never by `collect`.
LOG_TABLES = ("test_failures", "phases")

KEYS: dict[str, tuple[str, ...]] = {
    "prs": ("repo", "number"),
    "runs": ("repo", "id", "attempt"),
    "jobs": ("repo", "run_id", "attempt", "id"),
    "steps": ("repo", "job_id", "number"),
    "timeline_events": ("repo", "pr", "event", "event_key"),
    "trees": ("repo", "sha"),
    "facts": ("repo", "fact"),
    "test_failures": ("repo", "job_id", "attempt"),
    "phases": ("repo", "job_id", "attempt"),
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
    "test_failures": ("repo", "job_id", "run_id", "attempt", "items", "pattern_fingerprint", "extracted_at",
                      "schema_version"),
    "phases": ("repo", "job_id", "run_id", "attempt", "items", "pattern_fingerprint", "extracted_at",
               "schema_version"),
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
    return GONE.search(str(error)) is not None


def gh_text(args: list[str]) -> str:
    return pr_watch.gh(args)


def retrying(call: Callable[[], Any]) -> Any:
    for attempt in range(RATE_RETRIES + 1):
        try:
            return call()
        except pr_watch.GhError as e:
            if attempt < RATE_RETRIES and rate_limited(e):
                SLEEP(min(60 * 2 ** attempt, 900))
                continue
            raise
    raise AssertionError("unreachable")


def api(path: str) -> Any:
    return retrying(lambda: gh_json(["api", path]))


def api_text(path: str) -> str:
    return retrying(lambda: gh_text(["api", path]))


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
                derive: Callable[[list[dict[str, Any]]], None] | None = None,
                reconcile: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None
                ) -> list[dict[str, Any]]:
    """Overlay `fetched` on the stored table by key, and write the result.

    The table is read again under its lock, so a collector that wrote since this one started is kept.
    A `reconcile` function combines a stored record with a fetched one that has the same key.
    """
    for record in fetched:
        extra = outside_allowlist(table, record)
        if extra:
            raise CollectError(f"a {table} record carries fields outside its allowlist: {extra}")
    with locked(table_path(out, table)):
        merged = {record_key(table, r): r for r in read_table(out, table)}
        for record in fetched:
            key = record_key(table, record)
            merged[key] = reconcile(merged[key], record) if reconcile and key in merged else record
        records = list(merged.values())
        if derive:
            derive(records)
        write_table(out, table, records)
    return records


def check_versions(out: Path, tables: tuple[str, ...] = TABLES) -> None:
    for table in tables:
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


def merge_ranges(ranges: list[dict[str, str]]) -> list[dict[str, str]]:
    """Join collected ranges that overlap or touch."""
    merged: list[dict[str, str]] = []
    for item in sorted(ranges, key=lambda r: (r["since"], r["until"])):
        if merged and item["since"] <= merged[-1]["until"]:
            merged[-1] = {"since": merged[-1]["since"], "until": max(merged[-1]["until"], item["until"])}
        else:
            merged.append(dict(item))
    return merged


def reconcile_fact(stored: dict[str, Any], fetched: dict[str, Any]) -> dict[str, Any]:
    """Keep the ranges a concurrent collector wrote, which this one could not have read earlier."""
    if fetched["fact"] != "collected_range":
        return fetched
    return {**fetched, "value": merge_ranges((stored.get("value") or []) + fetched["value"])}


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

    add_fact("collected_range", [{"since": iso(since), "until": iso(end)}], "collect")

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
    merge_table(out, "facts", facts, reconcile=reconcile_fact)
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


# -- analyze -------------------------------------------------------------------------------------

REPORT_VERSION = 1
WINDOW_DAYS = 90
WINDOW_PRS = 50

RUN_FAILED = ("failure", "timed_out", "startup_failure")
NO_JOBS_EXPECTED = ("startup_failure", "action_required", "skipped")
CHECK_PASSED = ("success", "skipped", "neutral")
ALL_WORKFLOWS = "(all workflows)"
GATE_KEY = "required_checks"
COSTLY_KEY = "costly_runner_classes"


class AnalyzeError(CollectError):
    pass


@functools.lru_cache(maxsize=None)
def epoch(text: str) -> float:
    return parse_time(text).timestamp()


def summarize(values: list[float]) -> dict[str, Any]:
    """Return n, min, median, mean, p90, and max. The p90 is the nearest rank, ceil(0.9 * n)."""
    n = len(values)
    if n == 0:
        return {"n": 0, "min": None, "median": None, "mean": None, "p90": None, "max": None}
    ordered = sorted(values)
    mid = n // 2
    median = ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    return {
        "n": n,
        "min": round(ordered[0], 4),
        "median": round(median, 4),
        "mean": round(sum(ordered) / n, 4),
        "p90": round(ordered[math.ceil(0.9 * n) - 1], 4),
        "max": round(ordered[-1], 4),
    }


class Data:
    """One repository's rows from every table, indexed for the analysis."""

    def __init__(self, out: Path, slug: str) -> None:
        check_versions(out, TABLES + LOG_TABLES)
        rows = {table: [r for r in read_table(out, table) if r.get("repo") == slug] for table in TABLES + LOG_TABLES}
        self.slug = slug
        self.log_rows = {table: rows[table] for table in LOG_TABLES}
        self.job_by_id = {job["id"]: job for job in rows["jobs"]}
        self.fact_rows = rows["facts"]
        self.prs = {r["number"]: r for r in rows["prs"]}
        self.attempts: dict[int, dict[int, dict[str, Any]]] = {}
        self.runs_of_pr: dict[int, list[dict[str, Any]]] = {}
        for run in rows["runs"]:
            self.attempts.setdefault(run["id"], {})[run["attempt"]] = run
            if run.get("pr_number") is not None:
                self.runs_of_pr.setdefault(run["pr_number"], []).append(run)
        self.jobs: dict[tuple[int, int], list[dict[str, Any]]] = {}
        for job in rows["jobs"]:
            self.jobs.setdefault((job["run_id"], job["attempt"]), []).append(job)
        self.job_names = {job["name"] for job in rows["jobs"]}
        self.with_steps = {step["job_id"] for step in rows["steps"]}
        self.trees = {tree["sha"]: tree for tree in rows["trees"]}
        self.timeline: dict[int, list[dict[str, Any]]] = {}
        for event in rows["timeline_events"]:
            self.timeline.setdefault(event["pr"], []).append(event)
        self.all_runs = [run for attempts in self.attempts.values() for run in attempts.values()]

    def jobs_of(self, run: dict[str, Any]) -> list[dict[str, Any]]:
        return self.jobs.get((run["id"], run["attempt"]), [])

    def started(self, job: dict[str, Any]) -> bool:
        """A job started when it got a runner. A skipped job, or one cancelled in the queue, has no steps."""
        return bool(job.get("started_at")) and job.get("conclusion") != "skipped" and job["id"] in self.with_steps


def resolve_facts(rows: list[dict[str, Any]], override: dict[str, Any], source: str) -> dict[str, dict[str, Any]]:
    """Return each fact with its source and `observed_at`. The override file wins over the table."""
    facts = {r["fact"]: {"value": r["value"], "source": r["source"], "observed_at": r["observed_at"]} for r in rows}
    for key, value in override.items():
        name = "workflow_changes" if key == "periods" else key
        if key == GATE_KEY:
            value = {"status": "read" if value else "none", "checks": list(value), "unreadable": []}
        facts[name] = {"value": value, "source": source, "observed_at": None}
    return facts


def gate_of(facts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    fact = facts.get(GATE_KEY)
    if fact is None:
        raise AnalyzeError(f"the tables hold no {GATE_KEY} fact. Run collect, or name the gate with the "
                           f"override key `{GATE_KEY}`, a list of check names or [] for none")
    value = fact["value"]
    if value.get("status") == "unreadable":
        parts = ", ".join(value.get("unreadable") or []) or "a source"
        raise AnalyzeError(f"the required checks could not be read ({parts}), so no run can be judged. Name the "
                           f"gate with the override key `{GATE_KEY}`, a list of check names or [] for none")
    return value


def latest_per_run(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best: dict[int, dict[str, Any]] = {}
    for run in rows:
        if run["id"] not in best or run["attempt"] > best[run["id"]]["attempt"]:
            best[run["id"]] = run
    return [best[key] for key in sorted(best)]


def first_try_attempts(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[int]]:
    """Pick each run's first try. It is attempt 1, or attempt 2 when attempt 1 awaited approval.

    A run whose attempt 1 was never collected cannot be judged, and is returned apart.
    """
    attempts: dict[int, dict[int, dict[str, Any]]] = {}
    for run in rows:
        attempts.setdefault(run["id"], {})[run["attempt"]] = run
    selected: list[dict[str, Any]] = []
    unknown: list[int] = []
    for run_id in sorted(attempts):
        first = attempts[run_id].get(1)
        if first is None:
            unknown.append(run_id)
        elif first.get("conclusion") != "action_required":
            selected.append(first)
        elif 2 in attempts[run_id]:
            selected.append(attempts[run_id][2])
    return selected, unknown


def rerun_count(attempts: dict[int, dict[str, Any]]) -> int:
    """Count the attempts after the first. An approved fork run's attempt 2 is its first try."""
    count = max(attempts) - 1
    first = attempts.get(1)
    if first is not None and first.get("conclusion") == "action_required" and count > 0:
        count -= 1
    return count


def required_outcome(selected: list[dict[str, Any]], data: Data, checks: list[str]) -> tuple[str, str]:
    """Judge a SHA by the required checks that Actions jobs produced in the selected attempts.

    A check from a cancelled run is cancelled, whatever its job reported. A SHA fails when a check
    failed outside a cancelled run, even when another run was cancelled. Otherwise it is cancelled
    when any check is. A SHA that produced no required check is unmeasured, never a pass.
    """
    states: list[str] = []
    for check in checks:
        for run in selected:
            for job in jobs_for_check(check, data.jobs_of(run)):
                conclusion = job.get("conclusion")
                if run.get("conclusion") == "cancelled" or conclusion == "cancelled":
                    states.append("cancelled")
                elif conclusion in ("failure", "timed_out"):
                    states.append("fail")
                elif conclusion in CHECK_PASSED:
                    states.append("pass")
                else:
                    states.append("pending")
    if "fail" in states:
        return "fail", "a required check failed"
    if "cancelled" in states:
        return "cancelled", "a run that produced a required check was cancelled"
    if not states:
        return "unmeasured", "no required check was produced"
    if "pending" in states:
        return "unmeasured", "a required check has no conclusion yet"
    return "pass", "every required check it produced passed"


def runs_outcome(selected: list[dict[str, Any]], data: Data) -> tuple[str, str]:
    """Judge a SHA by its runs' own conclusions, for a repo with no required checks."""
    states: list[str] = []
    for run in selected:
        conclusion = run.get("conclusion")
        jobs = data.jobs_of(run)
        if conclusion == "success":
            skipped = bool(jobs) and all(job.get("conclusion") == "skipped" for job in jobs)
            states.append("neutral" if skipped else "pass")
        elif conclusion in RUN_FAILED:
            states.append("fail")
        elif conclusion == "cancelled":
            states.append("cancelled")
        elif conclusion in ("skipped", "neutral"):
            states.append("neutral")
        else:
            states.append("pending")
    if "fail" in states:
        return "fail", "a run failed"
    if "cancelled" in states:
        return "cancelled", "a run was cancelled"
    if "pending" in states:
        return "unmeasured", "a run is unfinished or awaits approval"
    if "pass" in states:
        return "pass", "every run that ran jobs succeeded"
    return "unmeasured", "every run was skipped"


def sha_outcome(selected: list[dict[str, Any]], data: Data, gate: dict[str, Any]) -> tuple[str, str]:
    if gate.get("status") == "read":
        return required_outcome(selected, data, gate.get("checks") or [])
    return runs_outcome(selected, data)


class Context:
    """The facts one report reads, resolved once."""

    def __init__(self, data: Data, facts: dict[str, dict[str, Any]]) -> None:
        self.gate = gate_of(facts)
        branch = facts.get("default_branch")
        if branch is None:
            raise AnalyzeError("the tables hold no default_branch fact. Run collect, or name the branch with the "
                               "override key `default_branch`")
        self.branch = branch["value"]
        self.costly = list((facts.get(COSTLY_KEY) or {}).get("value") or [])
        cap = (facts.get("runner_cap") or {}).get("value")
        self.cap = cap if isinstance(cap, (int, float)) and cap > 0 else None
        self.facts = facts
        self.data = data
        self.unknown_carried: set[int] = set()

    def counts_toward_cost(self, job: dict[str, Any]) -> bool:
        return not self.costly or runner_class(job.get("labels") or []) in self.costly

    def executed(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Return the cost-class jobs that started and were not carried over from an earlier attempt."""
        found = []
        for run in rows:
            for job in self.data.jobs_of(run):
                if job.get("carried_over") is None:
                    self.unknown_carried.add(job["id"])
                    continue
                if (job["carried_over"] is False and self.data.started(job) and job.get("completed_at")
                        and self.counts_toward_cost(job)):
                    found.append(job)
        return found


def peak_concurrency(jobs: list[dict[str, Any]]) -> int:
    moves: list[tuple[float, int]] = []
    for job in jobs:
        moves.append((epoch(job["started_at"]), 1))
        moves.append((epoch(job["completed_at"]), -1))
    peak = current = 0
    for _, step in sorted(moves):
        current += step
        peak = max(peak, current)
    return peak


def minutes(job: dict[str, Any]) -> float:
    return (epoch(job["completed_at"]) - epoch(job["started_at"])) / 60


def is_code_pr(ctx: Context, number: int) -> bool:
    """A PR is a code PR when an expensive job started in one of its PR-event runs."""
    for run in ctx.data.runs_of_pr.get(number, []):
        if run.get("event") not in PR_EVENTS:
            continue
        for job in ctx.data.jobs_of(run):
            if ctx.data.started(job) and runner_class(job.get("labels") or []) in ctx.costly:
                return True
    return False


def retest_of(ctx: Context, pr: dict[str, Any], push_run: dict[str, Any]) -> dict[str, Any]:
    """Say whether a default-branch push run retested a tree the PR had already tested.

    A tree is tested when it belongs to a PR head, a run head, or a merge-group commit of the PR. A
    different tree counts as untested only when a tested commit sits on the base tip the merge landed
    on, which shows the PR head was not behind the base. Otherwise the answer is unknown.
    """
    data = ctx.data
    tested = {event["sha"] for event in data.timeline.get(pr["number"], [])
              if event.get("sha") and event.get("event") != "merged"}
    tested |= {r["head_sha"] for r in data.runs_of_pr.get(pr["number"], []) if r.get("head_sha")}
    if pr.get("head_sha"):
        tested.add(pr["head_sha"])
    tested.discard(push_run["head_sha"])

    result = {"pr": pr["number"], "run_id": push_run["id"], "sha": push_run["head_sha"]}
    pushed = data.trees.get(push_run["head_sha"])
    known = [data.trees[sha] for sha in sorted(tested) if sha in data.trees]
    if pushed is None or not known:
        return {**result, "result": "unknown", "reason": "a tree was not collected"}
    if pushed["tree"] in {t["tree"] for t in known}:
        return {**result, "result": "retested", "reason": "its tree equals one the PR tested"}
    base_tip = (pushed.get("parents") or [None])[0]
    if base_tip is not None and any(base_tip in (t.get("parents") or []) for t in known):
        return {**result, "result": "not_retested", "reason": "its tree is new and the PR head was on the base"}
    return {**result, "result": "unknown", "reason": "the PR head may have been behind the base"}


def pr_metrics(ctx: Context, pr: dict[str, Any]) -> dict[str, Any]:
    data = ctx.data
    rows = data.runs_of_pr.get(pr["number"], [])
    by_run: dict[int, dict[int, dict[str, Any]]] = {}
    for run in rows:
        by_run.setdefault(run["id"], {})[run["attempt"]] = run
    latest = [attempts[max(attempts)] for attempts in by_run.values()]

    jobs = ctx.executed(rows)
    queue = [epoch(j["started_at"]) - epoch(j["created_at"]) for j in jobs if j.get("created_at")]
    peak = peak_concurrency(jobs)

    push_jobs: list[dict[str, Any]] = []
    retests: list[dict[str, Any]] = []
    if pr.get("merged_at") and pr.get("merge_commit_sha"):
        pushes = [r for r in data.all_runs if r.get("event") == "push" and r.get("head_branch") == ctx.branch
                  and r.get("head_sha") == pr["merge_commit_sha"]]
        push_jobs = ctx.executed(pushes)
        retests = [retest_of(ctx, pr, run) for run in latest_per_run(pushes)]

    return {
        "number": pr["number"],
        "merged": bool(pr.get("merged_at")),
        "runs": len(by_run),
        "reruns": sum(rerun_count(a) for a in by_run.values()),
        "failed_runs": sum(1 for r in latest if r.get("conclusion") in RUN_FAILED),
        "cancelled_runs": sum(1 for r in latest if r.get("conclusion") == "cancelled"),
        "job_executions": len(jobs),
        "job_minutes": round(sum(minutes(j) for j in jobs), 4),
        "queue_seconds": round(sum(queue) / len(queue), 4) if queue else None,
        "peak_concurrency": peak,
        "cap_occupancy": round(peak / ctx.cap, 4) if ctx.cap else None,
        "push_job_minutes": round(sum(minutes(j) for j in push_jobs), 4) if pr.get("merged_at") else None,
        "retests": retests,
    }


METRICS = ("runs", "reruns", "failed_runs", "cancelled_runs", "job_executions", "job_minutes", "queue_seconds",
           "peak_concurrency", "cap_occupancy", "push_job_minutes")


def summaries(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {"prs": len(rows)}
    for metric in METRICS:
        result[metric] = summarize([r[metric] for r in rows if r[metric] is not None])
    return result


def period_report(ctx: Context, notes: list[str]) -> dict[str, Any]:
    """Keep pipeline periods per workflow path, so one workflow's change never splits another's."""
    entries = (ctx.facts.get("workflow_changes") or {}).get("value") or []
    by_path: dict[str, list[dict[str, Any]]] = {}
    skipped = 0
    for entry in entries:
        if not entry.get("reached_at"):
            skipped += 1
            continue
        for path in entry.get("paths") or [ALL_WORKFLOWS]:
            by_path.setdefault(path, []).append(entry)
    if skipped:
        notes.append(f"{skipped} workflow change(s) have no time they reached the default branch and are left out of "
                     "the periods")

    first_run: dict[tuple[int, str], dict[str, Any]] = {}
    for number, rows in ctx.data.runs_of_pr.items():
        for run in rows:
            if run.get("event") in PR_EVENTS and run.get("path"):
                key = (number, run["path"])
                if key not in first_run or run["created_at"] < first_run[key]["created_at"]:
                    first_run[key] = run

    report: dict[str, Any] = {}
    for path, changes in sorted(by_path.items()):
        ordered = sorted(changes, key=lambda e: e["reached_at"])
        periods = [{"start": None, "end": ordered[0]["reached_at"], "sha": None, "via": None}]
        for index, entry in enumerate(ordered):
            end = ordered[index + 1]["reached_at"] if index + 1 < len(ordered) else None
            periods.append({"start": entry["reached_at"], "end": end, "sha": entry.get("sha"), "via": entry.get("via")})
        for period in periods:
            rows = [(n, run) for (n, p), run in first_run.items()
                    if p == path and (period["start"] is None or run["created_at"] >= period["start"])
                    and (period["end"] is None or run["created_at"] < period["end"])]
            counts = [len({r["id"] for r in ctx.data.runs_of_pr[n] if r.get("path") == path
                           and r.get("event") in PR_EVENTS}) for n, _ in rows]
            period["prs"] = len(rows)
            period["runs_per_pr"] = summarize(counts)
        report[path] = periods
    return report


def collected_report(ctx: Context, start: str | None, anchor: datetime) -> dict[str, Any]:
    """Coverage asks whether the data is contiguous from the window start. Age is a separate field.

    `collect` stops at the time it ran, so data gathered before the anchor always ends before it.
    Requiring the range to reach the anchor would make every earlier collection look incomplete.
    """
    ranges = (ctx.facts.get("collected_range") or {}).get("value")
    times = [r["observed_at"] for r in ctx.data.fact_rows if r.get("observed_at")]
    covers: bool | None = None
    age: int | None = None
    if ranges:
        latest = merge_ranges(ranges)[-1]
        age = max(0, (anchor - parse_time(latest["until"])).days)
        if start is not None:
            covers = latest["since"] <= start <= latest["until"]
    return {"ranges": ranges, "collected_at": max(times) if times else None, "covers_window": covers,
            "data_age_days": age}


def first_try_of(ctx: Context, pr: dict[str, Any]) -> dict[str, Any]:
    data = ctx.data
    rows = data.runs_of_pr.get(pr["number"], [])
    sha = first_head_sha(rows)
    result: dict[str, Any] = {"pr": pr["number"], "first_head_sha": sha, "outcome": "unmeasured", "reason": "",
                              "later_passed": None}
    if sha is None:
        result["reason"] = "the PR has no pull request run"
        return result

    on_sha = [r for r in rows if r.get("event") in PR_EVENTS and r.get("head_sha") == sha]
    selected, unknown = first_try_attempts(on_sha)
    if unknown:
        result["reason"] = f"attempt 1 of run(s) {unknown} was not collected"
        return result
    if not selected:
        result["reason"] = "no first-try run was approved"
        return result

    outcome, reason = sha_outcome(selected, data, ctx.gate)
    unfetched = any(not data.jobs_of(r) and r.get("conclusion") not in NO_JOBS_EXPECTED for r in selected)
    if outcome != "fail" and unfetched:
        outcome, reason = "unmeasured", "jobs were not collected"
    result["outcome"], result["reason"] = outcome, reason

    if outcome == "fail":
        final, _ = sha_outcome(latest_per_run([r for r in rows if r.get("head_sha") == sha]), data, ctx.gate)
        result["later_passed"] = final == "pass"
    return result


def first_try_report(ctx: Context, anchor: datetime, code_prs: list[dict[str, Any]]) -> dict[str, Any]:
    report: dict[str, Any] = {
        "status": None, "reason": None, "message": None, "rate": None, "numerator": None, "denominator": None,
        "later_passed": None, "left_out": None, "override_key": None, "window": None, "collected": None,
        "details": [],
    }

    def done(status: str, reason: str, message: str, key: str | None = None) -> dict[str, Any]:
        report.update({"status": status, "reason": reason, "message": message, "override_key": key})
        return report

    if ctx.gate.get("status") != "read":
        return done("not_applicable", "no_required_checks",
                    "The repository has no required checks, so a first try has no gate to fail. There is no rate.")
    if not ctx.costly:
        return done("no_rate", "no_costly_runner_class",
                    f"No costly runner class is marked, so code PRs cannot be told from docs-only PRs. Mark one with "
                    f"the override key `{COSTLY_KEY}`.", COSTLY_KEY)

    cutoff = anchor - timedelta(days=WINDOW_DAYS)
    merged = [p for p in code_prs if p.get("merged_at")]
    in_days = sorted((p for p in merged if iso(cutoff) <= p["merged_at"] <= iso(anchor)),
                     key=lambda p: (p["merged_at"], p["number"]), reverse=True)
    included = in_days[:WINDOW_PRS]
    if len(in_days) > WINDOW_PRS:
        bound = "count"
    elif any(p["merged_at"] < iso(cutoff) for p in merged):
        bound = "days"
    else:
        bound = "none"
    start = included[-1]["merged_at"] if bound == "count" else iso(cutoff)
    report["window"] = {"anchor": iso(anchor), "start": start, "end": iso(anchor), "days": WINDOW_DAYS,
                        "max_prs": WINDOW_PRS, "bound": bound, "prs": len(included)}
    report["collected"] = collected_report(ctx, start, anchor)

    details = [first_try_of(ctx, p) for p in included]
    report["details"] = details
    passed = [d for d in details if d["outcome"] == "pass"]
    failed = [d for d in details if d["outcome"] == "fail"]
    never = [d for d in failed if not d["later_passed"]]
    later = [d for d in failed if d["later_passed"]]
    cancelled = [d for d in details if d["outcome"] == "cancelled"]
    unmeasured = [d for d in details if d["outcome"] == "unmeasured"]
    denominator = len(passed) + len(never)
    report.update({"numerator": len(never), "denominator": denominator, "later_passed": len(later),
                   "left_out": {"cancelled": len(cancelled), "unmeasured": len(unmeasured)}})

    if denominator == 0:
        reason = "no_code_prs_in_window" if not included else "every_first_try_left_out"
        message = ("No merged code PR falls in the window." if not included else
                   "Every first try in the window was left out: cancelled, unmeasured, or failed and later passed.")
        return done("no_rate", reason, message + " There is no rate.")
    report["rate"] = round(len(never) / denominator, 4)
    return done("rate", "", f"{len(never)} of {denominator} first tries failed.")


def failure_report(ctx: Context, notes: list[str]) -> dict[str, Any]:
    """Mark each extracted test failure by whether its head SHA later passed.

    The mark comes from `runs`, `jobs`, and the SHA rules, and is never stored. The SHA is judged
    by the latest attempt of each run on it, as in the first-try figure. A SHA whose outcome is
    unmeasured gives an unknown mark.
    """
    data = ctx.data
    outcomes: dict[str, bool | None] = {}

    def passed(sha: str | None) -> bool | None:
        if not sha:
            return None
        if sha not in outcomes:
            rows = latest_per_run([r for r in data.all_runs if r.get("head_sha") == sha])
            outcome, _ = sha_outcome(rows, data, ctx.gate)
            outcomes[sha] = None if outcome == "unmeasured" else outcome == "pass"
        return outcomes[sha]

    records = sorted(data.log_rows["test_failures"], key=lambda r: (r["job_id"], r["attempt"]))
    failures: list[dict[str, Any]] = []
    for record in records:
        job = data.job_by_id.get(record["job_id"]) or {}
        run = data.attempts.get(record["run_id"], {}).get(record["attempt"]) or {}
        sha = run.get("head_sha") or job.get("head_sha")
        mark = passed(sha)
        for item in record["items"]:
            failures.append({"job_id": record["job_id"], "run_id": record["run_id"], "attempt": record["attempt"],
                             "head_sha": sha, "pr": run.get("pr_number"), "failure": item, "later_passed": mark})

    fingerprints = sorted({r["pattern_fingerprint"] for r in records})
    if len(fingerprints) > 1:
        notes.append(f"The extracted test failures come from {len(fingerprints)} different pattern files. Run `logs` "
                     f"with the current one to extract them all again.")
    return {
        "records": len(records),
        "pattern_fingerprints": fingerprints,
        "failures": failures,
        "later_passed": sum(1 for f in failures if f["later_passed"] is True),
        "not_passed": sum(1 for f in failures if f["later_passed"] is False),
        "unknown": sum(1 for f in failures if f["later_passed"] is None),
    }


def analyze(out: Path, slug: str, anchor: datetime, override: dict[str, Any], override_source: str) -> dict[str, Any]:
    data = Data(out, slug)
    ctx = Context(data, resolve_facts(data.fact_rows, override, override_source))
    notes: list[str] = []

    if not ctx.costly:
        notes.append(f"No costly runner class is marked, so every runner class counts toward cost figures and code "
                     f"PRs are not told from docs-only PRs. Mark one with the override key `{COSTLY_KEY}`.")

    metrics = [pr_metrics(ctx, pr) for _, pr in sorted(data.prs.items())]
    code_numbers = {pr["number"] for pr in data.prs.values() if ctx.costly and is_code_pr(ctx, pr["number"])}
    if ctx.costly:
        stats = {"code": summaries([m for m in metrics if m["number"] in code_numbers]),
                 "docs_only": summaries([m for m in metrics if m["number"] not in code_numbers])}
    else:
        stats = {"all": summaries(metrics)}

    every_job = ctx.executed(data.all_runs)
    observed_peak = peak_concurrency(every_job)
    if ctx.cap is None:
        notes.append(f"No runner cap was given, so occupancy is not computed. The observed peak concurrency is "
                     f"{observed_peak}. Give a cap with the override key `runner_cap`.")

    checks = ctx.gate.get("checks") or []
    unmeasured_checks = sorted(c for c in checks if c not in data.job_names)
    if unmeasured_checks:
        notes.append(f"Required checks that no Actions job in the tables produced are unmeasured: {unmeasured_checks}")
    if ctx.unknown_carried:
        notes.append(f"{len(ctx.unknown_carried)} job row(s) have an unknown carried-over flag and are left out of the "
                     "execution and job-minute counts.")

    retests = [r for m in metrics for r in m["retests"]]
    conclusions: dict[str, int] = {}
    for run in latest_per_run(data.all_runs):
        key = run.get("conclusion") or run.get("status") or "unknown"
        conclusions[key] = conclusions.get(key, 0) + 1

    overlaps = [{"run_id": run["id"], "join": run.get("pr_join"), "candidates": run["pr_candidates"]}
                for run in latest_per_run(data.all_runs) if len(run.get("pr_candidates") or []) > 1]

    code_prs = [pr for number, pr in sorted(data.prs.items()) if number in code_numbers]
    used = ["default_branch", GATE_KEY, "workflow_changes", "collected_range"]
    if ctx.costly:
        used.append(COSTLY_KEY)
    if ctx.cap is not None:
        used.append("runner_cap")
    facts_used = [{"fact": name, **ctx.facts[name]} for name in used if name in ctx.facts]
    for name in ("workflow_changes", "collected_range"):
        if name not in ctx.facts:
            notes.append(f"The tables hold no {name} fact.")

    return {
        "report_version": REPORT_VERSION,
        "repo": slug,
        "anchor": iso(anchor),
        "facts": facts_used,
        "notes": notes,
        "required_checks": {"status": ctx.gate.get("status"), "checks": checks, "unmeasured": unmeasured_checks},
        "runner": {"costly_classes": ctx.costly or None, "cap": ctx.cap, "observed_peak_concurrency": observed_peak},
        "stats": stats,
        "run_conclusions": dict(sorted(conclusions.items())),
        "push_retests": {
            "retested": sum(1 for r in retests if r["result"] == "retested"),
            "not_retested": sum(1 for r in retests if r["result"] == "not_retested"),
            "unknown": sum(1 for r in retests if r["result"] == "unknown"),
            "runs": retests,
        },
        "periods": period_report(ctx, notes),
        "overlaps": overlaps,
        "first_try": first_try_report(ctx, anchor, code_prs),
        "test_failures": failure_report(ctx, notes),
    }


def render_stats(label: str, group: dict[str, Any]) -> list[str]:
    lines = [f"{label}: {group['prs']} PR(s)", f"  {'metric':<18}{'n':>5}{'min':>10}{'median':>10}{'mean':>10}"
             f"{'p90':>10}{'max':>10}"]
    for metric in METRICS:
        s = group[metric]
        cells = ["-" if s[k] is None else f"{s[k]:g}" for k in ("min", "median", "mean", "p90", "max")]
        lines.append(f"  {metric:<18}{s['n']:>5}" + "".join(f"{c:>10}" for c in cells))
    return lines


def render_text(report: dict[str, Any]) -> str:
    lines = [f"CI iteration report for {report['repo']}, anchored at {report['anchor']}", ""]
    lines.append("Facts used")
    for fact in report["facts"]:
        lines.append(f"  {fact['fact']}: {json.dumps(fact['value'], sort_keys=True)}")
        lines.append(f"    source {fact['source'] or '-'}, observed_at {fact['observed_at'] or '-'}")
    for note in report["notes"]:
        lines.append(f"Note: {note}")
    lines.append("")

    for label, group in report["stats"].items():
        lines += render_stats(label, group) + [""]

    pushes = report["push_retests"]
    lines.append(f"Default-branch pushes: {pushes['retested']} retested a tested tree, {pushes['not_retested']} did "
                 f"not, {pushes['unknown']} unknown")
    lines.append("Run conclusions (latest attempts): " + ", ".join(f"{k} {v}" for k, v in report["run_conclusions"].items()))
    for item in report["overlaps"]:
        lines.append(f"Overlap: run {item['run_id']} joined by {item['join']} could belong to PRs {item['candidates']}")
    lines.append("")

    lines.append("Periods per workflow path")
    for path, periods in report["periods"].items():
        lines.append(f"  {path}")
        for p in periods:
            lines.append(f"    {p['start'] or 'start'} to {p['end'] or 'now'}: {p['prs']} PR(s), sha {p['sha'] or '-'}, "
                         f"via {p['via'] or '-'}")
    lines.append("")

    ft = report["first_try"]
    lines.append(f"First-try failure rate: {ft['status']}. {ft['message']}")
    if ft["numerator"] is not None:
        lines.append(f"  numerator {ft['numerator']}, denominator {ft['denominator']}, failed and later passed "
                     f"{ft['later_passed']}, left out {ft['left_out']}")
    if ft["rate"] is not None:
        lines.append(f"  rate {ft['rate'] * 100:.1f}%")
    if ft["window"]:
        w = ft["window"]
        lines.append(f"  window {w['start']} to {w['end']}, {w['prs']} PR(s), bound by {w['bound']}")
        c = ft["collected"]
        lines.append(f"  collected {json.dumps(c['ranges'])} at {c['collected_at']}, "
                     f"data age {c['data_age_days']} day(s)")
        if c["covers_window"] is False:
            lines.append("  WARNING: the window reaches past the start of the collected data, or the data has a gap")
        elif c["covers_window"] is None:
            lines.append("  WARNING: the collected range is unknown")

    tf = report["test_failures"]
    lines.append("")
    lines.append(f"Extracted test failures: {len(tf['failures'])} in {tf['records']} job record(s), "
                 f"{tf['later_passed']} on a SHA that later passed, {tf['not_passed']} on one that did not, "
                 f"{tf['unknown']} unknown")
    marks = {True: "later passed", False: "not passed", None: "unknown"}
    for f in tf["failures"]:
        lines.append(f"  job {f['job_id']} attempt {f['attempt']}, sha {f['head_sha'] or '-'}: "
                     f"{json.dumps(f['failure'], sort_keys=True)}, {marks[f['later_passed']]}")
    return "\n".join(lines) + "\n"


# -- logs ----------------------------------------------------------------------------------------

PATTERN_SECTIONS = ("test_failures", "phases")
PHASE_RESERVED = ("phase", "started_at", "ended_at", "seconds")
LOG_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?Z ?")


class PatternError(CollectError):
    pass


class Patterns:
    """A pattern file, read and compiled. It holds the only rules that decide what a log yields."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.fingerprint = hashlib.sha256(
            json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
        self.sections = [name for name in PATTERN_SECTIONS if name in data]
        self.failures = [self.failure(number, entry) for number, entry in enumerate(data.get("test_failures", []))]
        self.phases: list[dict[str, Any]] = []
        for number, entry in enumerate(data.get("phases", [])):
            self.phases.append(self.phase(number, entry))

    @staticmethod
    def compile(where: str, text: Any) -> re.Pattern[str]:
        if not isinstance(text, str):
            raise PatternError(f"{where} must be a regular expression string")
        try:
            return re.compile(text)
        except re.error as e:
            raise PatternError(f"{where} is not a valid regular expression: {e}") from e

    @staticmethod
    def groups(where: str, entry: dict[str, Any], regex: re.Pattern[str], reserved: tuple[str, ...] = ()) -> list[str]:
        declared = entry.get("groups", [])
        if not isinstance(declared, list) or not all(isinstance(g, str) for g in declared):
            raise PatternError(f"{where} `groups` must be a list of group names")
        if len(set(declared)) != len(declared):
            raise PatternError(f"{where} `groups` names a group twice")
        for group in declared:
            if group not in regex.groupindex:
                raise PatternError(f"{where} declares the group {group!r}, which its regular expression does not name")
            if group in reserved:
                raise PatternError(f"{where} declares {group!r}, which a phase item already holds")
        return declared

    def failure(self, number: int, entry: Any) -> dict[str, Any]:
        where = f"test_failures[{number}]"
        if not isinstance(entry, dict) or set(entry) - {"pattern", "groups"} or "pattern" not in entry:
            raise PatternError(f"{where} must be an object with `pattern` and optional `groups`")
        regex = self.compile(f"{where}.pattern", entry["pattern"])
        return {"regex": regex, "groups": self.groups(where, entry, regex)}

    def phase(self, number: int, entry: Any) -> dict[str, Any]:
        where = f"phases[{number}]"
        if not isinstance(entry, dict) or set(entry) - {"name", "start", "end", "groups"} \
                or not {"name", "start", "end"} <= set(entry):
            raise PatternError(f"{where} must be an object with `name`, `start`, `end`, and optional `groups`")
        if not isinstance(entry["name"], str) or not entry["name"]:
            raise PatternError(f"{where}.name must be a non-empty string")
        start = self.compile(f"{where}.start", entry["start"])
        end = self.compile(f"{where}.end", entry["end"])
        return {"name": entry["name"], "start": start, "end": end,
                "groups": self.groups(where, entry, start, PHASE_RESERVED)}


def load_patterns(path: Path) -> Patterns:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PatternError(f"cannot read the pattern file {path}: {e}") from e
    if not isinstance(data, dict):
        raise PatternError(f"the pattern file {path} must hold a JSON object")
    unknown = sorted(set(data) - set(PATTERN_SECTIONS))
    if unknown:
        raise PatternError(f"the pattern file {path} has unknown keys {unknown}. Known keys: {list(PATTERN_SECTIONS)}")
    if not data:
        raise PatternError(f"the pattern file {path} declares no `test_failures` or `phases`")
    for section in PATTERN_SECTIONS:
        if section in data and not isinstance(data[section], list):
            raise PatternError(f"`{section}` in the pattern file {path} must be a list")
    names = [entry.get("name") for entry in data.get("phases", []) if isinstance(entry, dict)]
    if len(set(names)) != len(names):
        raise PatternError(f"the pattern file {path} names a phase twice")
    return Patterns(data)


def split_stamp(line: str) -> tuple[str | None, str]:
    """Split the timestamp GitHub puts at the start of each log line from the text after it.

    A raw job log starts with a UTF-8 byte order mark, which would hide the first line's timestamp.
    """
    line = line.lstrip("\ufeff")
    match = LOG_STAMP.match(line)
    if not match:
        return None, line
    return match.group(0).strip(), line[match.end():]


def stamp_seconds(stamp: str) -> float | None:
    match = LOG_STAMP.match(stamp)
    if not match:
        return None
    try:
        whole = parse_time(match.group(1) + "Z").timestamp()
    except CollectError:
        return None
    return whole + float(match.group(2) or 0)


def captured(match: re.Match[str], groups: list[str]) -> dict[str, Any]:
    """Return only the groups the pattern file declares. Any other named group is dropped."""
    return {group: match.group(group) for group in groups}


def extract_failures(lines: list[str], patterns: Patterns) -> list[dict[str, Any]]:
    """List the declared groups of each matching line. A repeated line yields one item."""
    items: list[dict[str, Any]] = []
    for line in lines:
        _, text = split_stamp(line)
        for rule in patterns.failures:
            match = rule["regex"].search(text)
            if match:
                item = captured(match, rule["groups"])
                if item not in items:
                    items.append(item)
    return items


def extract_phases(lines: list[str], patterns: Patterns) -> list[dict[str, Any]]:
    """Time each phase from its first start line to the first end line after it."""
    split = [split_stamp(line) for line in lines]
    items: list[dict[str, Any]] = []
    for phase in patterns.phases:
        for index, (started, text) in enumerate(split):
            match = phase["start"].search(text)
            if not match:
                continue
            end_index = next((i for i in range(index + 1, len(split)) if phase["end"].search(split[i][1])), None)
            ended = split[end_index][0] if end_index is not None else None
            begin, finish = (stamp_seconds(started) if started else None), (stamp_seconds(ended) if ended else None)
            seconds = round(finish - begin, 3) if begin is not None and finish is not None else None
            items.append({"phase": phase["name"], "started_at": started, "ended_at": ended, "seconds": seconds,
                          **captured(match, phase["groups"])})
            break
    return items


def log_record(slug: str, job: dict[str, Any], items: list[dict[str, Any]], fingerprint: str,
               extracted_at: str) -> dict[str, Any]:
    return {"repo": slug, "job_id": job["id"], "run_id": job["run_id"], "attempt": job["attempt"], "items": items,
            "pattern_fingerprint": fingerprint, "extracted_at": extracted_at, "schema_version": SCHEMA_VERSION}


def wants_log(job: dict[str, Any]) -> bool:
    """A completed job that ran has a log. A carried-over copy repeats an earlier attempt's job."""
    return (job.get("status") == "completed" and job.get("carried_over") is not True and bool(job.get("started_at"))
            and job.get("conclusion") != "skipped")


def cache_path(cache: Path, slug: str, job_id: int) -> Path:
    return cache / slug.replace("/", "__") / f"{job_id}.log"


def write_cache(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def extract_logs(slug: str, tables: Path, cache: Path, patterns: Patterns, now: datetime) -> dict[str, Any]:
    """Fetch the logs of completed jobs into `cache`, then write one record per job attempt.

    A job whose stored record already holds this pattern file's fingerprint is left alone, so its
    log is not fetched again. Any other job is read from the cache, or fetched when the cache lacks
    it. A log that GitHub no longer serves is reported and its old record stays.
    """
    check_versions(tables, LOG_TABLES)
    jobs = sorted((j for j in read_table(tables, "jobs") if j["repo"] == slug and wants_log(j)),
                  key=lambda j: (j["id"], j["attempt"]))
    stored = {name: {record_key(name, r): r for r in read_table(tables, name) if r["repo"] == slug}
              for name in patterns.sections}
    stats: dict[str, Any] = {"jobs": len(jobs), "fetched": 0, "cached": 0, "current": 0, "expired": []}
    records: dict[str, list[dict[str, Any]]] = {name: [] for name in patterns.sections}
    extracted_at = iso(now)

    def write_records() -> None:
        for name, fetched in records.items():
            if fetched:
                merge_table(tables, name, fetched)

    try:
        for job in jobs:
            key = (slug, job["id"], job["attempt"])
            if all(stored[name].get(key, {}).get("pattern_fingerprint") == patterns.fingerprint
                   for name in patterns.sections):
                stats["current"] += 1
                continue

            path = cache_path(cache, slug, job["id"])
            if path.exists():
                stats["cached"] += 1
            else:
                try:
                    text = api_text(f"repos/{slug}/actions/jobs/{job['id']}/logs")
                except pr_watch.GhError as e:
                    if not is_gone(e):
                        raise
                    stats["expired"].append(job["id"])
                    continue
                write_cache(path, text)
                stats["fetched"] += 1

            lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
            if "test_failures" in records:
                items = extract_failures(lines, patterns)
                records["test_failures"].append(log_record(slug, job, items, patterns.fingerprint, extracted_at))
            if "phases" in records:
                items = extract_phases(lines, patterns)
                records["phases"].append(log_record(slug, job, items, patterns.fingerprint, extracted_at))
    except BaseException:
        # What was extracted before the stop is kept, but a failed write must not hide the real error.
        with contextlib.suppress(Exception):
            write_records()
        raise
    write_records()

    stats["records"] = {name: sum(1 for r in read_table(tables, name) if r["repo"] == slug) for name in LOG_TABLES}
    stats["pattern_fingerprint"] = patterns.fingerprint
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

    analyze_parser = sub.add_parser("analyze", help="Report CI iteration statistics from the JSONL tables.")
    analyze_parser.add_argument("--tables", required=True, type=Path, help="directory that holds the tables")
    analyze_parser.add_argument("--anchor", required=True, help="end of the first-try window, in UTC")
    analyze_parser.add_argument("--override", type=Path, help="JSON file that replaces derived facts")
    analyze_parser.add_argument("--json", action="store_true", help="print the machine-readable report")

    logs_parser = sub.add_parser("logs", help="Extract failing tests and phase timings from job logs.")
    logs_parser.add_argument("--tables", required=True, type=Path,
                             help="directory that holds the tables. Records are written here.")
    logs_parser.add_argument("--cache", required=True, type=Path, help="directory that holds the downloaded logs")
    logs_parser.add_argument("--patterns", required=True, type=Path, help="JSON pattern file")
    return parser


def analysis_repo(arg: str | None, tables: Path) -> str:
    """Name the repository to report on. It is the only one the tables hold, unless `--repo` says."""
    if arg:
        return arg
    repos = sorted({r["repo"] for r in read_table(tables, "prs") if r.get("repo")})
    if len(repos) == 1:
        return repos[0]
    raise AnalyzeError(f"the tables hold {len(repos)} repositories ({repos}). Pass --repo OWNER/NAME")


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "analyze":
        try:
            report = analyze(args.tables, analysis_repo(args.repo, args.tables), parse_time(args.anchor),
                             load_override(args.override), f"override:{args.override}" if args.override else "")
        except CollectError as e:
            print(json.dumps({"error": str(e)}), file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(report, indent=1, sort_keys=True))
        else:
            print(render_text(report), end="")
        return 0
    if args.command == "logs":
        try:
            owner, name = pr_watch.repo_slug(args.repo)
            stats = extract_logs(f"{owner}/{name}", args.tables, args.cache, load_patterns(args.patterns),
                                 datetime.now(timezone.utc).replace(microsecond=0))
        except (CollectError, pr_watch.GhError) as e:
            print(json.dumps({"error": str(e)}), file=sys.stderr)
            return 1
        print(json.dumps(stats, indent=1))
        return 0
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
