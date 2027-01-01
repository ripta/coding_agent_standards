"""Tests for pr_watch.py. Run: uv run --with pytest pytest claude/scripts"""

import json
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import pr_watch


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    """Keep preflight off the real pr-targets.json and branches.json. A test that saves one writes it here."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def _run(name, status="COMPLETED", conclusion="SUCCESS", url=None):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion, "detailsUrl": url}


def _comment(cid, body, login="reviewer", typename="User"):
    return {"id": cid, "body": body, "createdAt": "t", "url": f"u/{cid}",
            "author": {"login": login, "__typename": typename}}


def _pr(checks=(), threads=(), reviews=(), comments=(), sha="s1", **extra):
    pr = {
        "number": 7, "state": "OPEN", "merged": False, "headRefOid": sha, "mergeStateStatus": "BLOCKED",
        "commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": list(checks)}}}}]},
        "reviewThreads": {"nodes": list(threads)},
        "reviews": {"nodes": list(reviews)},
        "comments": {"nodes": list(comments)},
    }
    pr.update(extra)
    return pr


def _thread(tid, *comments, resolved=False):
    return {"id": tid, "isResolved": resolved, "isOutdated": False, "path": "a.py", "line": 3,
            "comments": {"nodes": list(comments)}}


def _kinds(events):
    return [e["event"] for e in events]


def test_status_context_and_check_run_buckets():
    assert pr_watch.normalize_check({"__typename": "StatusContext", "context": "ci", "state": "ERROR"})["bucket"] == "fail"
    assert pr_watch.normalize_check({"__typename": "StatusContext", "context": "ci", "state": "EXPECTED"})["bucket"] == "pending"
    assert pr_watch.normalize_check(_run("x", conclusion="SKIPPED"))["bucket"] == "pass"
    assert pr_watch.normalize_check(_run("x", conclusion="TIMED_OUT"))["bucket"] == "fail"
    assert pr_watch.normalize_check(_run("x", status="IN_PROGRESS", conclusion=None))["bucket"] == "pending"


def test_failure_is_reported_before_the_rest_finish_and_only_once():
    state = {}
    pr = _pr([_run("lint", conclusion="FAILURE"), _run("test", status="QUEUED", conclusion=None)])
    assert _kinds(pr_watch.pr_events(state, pr, 0, 600)) == ["check-failed"]
    assert pr_watch.pr_events(state, pr, 1, 600) == []

    done = _pr([_run("lint", conclusion="FAILURE"), _run("test")])
    events = pr_watch.pr_events(state, done, 2, 600)
    assert _kinds(events) == ["checks-done"]
    assert events[0]["failed"] == ["lint"] and events[0]["passed"] == ["test"]


def test_rerun_on_the_same_head_reports_again():
    """A rerun keeps the head SHA. Its pending state starts the check over, so its result is reported again.

    Catches a watch that keys reported checks by head alone and goes silent after `gh run rerun`.
    """
    state = {}
    first = _pr([_run("test", conclusion="FAILURE", url="job/1")])
    assert _kinds(pr_watch.pr_events(state, first, 0, 600)) == ["check-failed", "checks-done"]

    rerun = _pr([_run("test", status="QUEUED", conclusion=None, url="job/2")])
    assert pr_watch.pr_events(state, rerun, 1, 600) == []

    again = _pr([_run("test", conclusion="FAILURE", url="job/2")])
    events = pr_watch.pr_events(state, again, 2, 600)
    assert _kinds(events) == ["check-failed", "checks-done"]
    assert events[0]["url"] == "job/2" and events[1]["failed"] == ["test"]


def test_rerun_that_finishes_between_polls_is_reported_by_its_new_url():
    """A rerun can finish inside one poll interval, so no poll sees it pending. Its new URL marks it.

    Catches a reset that only watches for a check returning to pending.
    """
    state = {}
    pr_watch.pr_events(state, _pr([_run("test", conclusion="FAILURE", url="job/1")]), 0, 600)

    events = pr_watch.pr_events(state, _pr([_run("test", url="job/2")]), 1, 600)
    assert _kinds(events) == ["checks-done"]
    assert events[0]["passed"] == ["test"] and events[0]["failed"] == []
    assert pr_watch.pr_events(state, _pr([_run("test", url="job/2")]), 2, 600) == []


def test_watch_until_checks_waits_out_a_rerun_on_a_finished_head(tmp_path):
    """A state file that saw the head finish must not end a watch armed while a rerun is pending."""
    clock = _Clock()
    state = tmp_path / "s.json"
    pr_watch.watch([7], state, 3600, 60, 600, "checks", lambda n: _pr([_run("t", conclusion="FAILURE", url="job/1")]),
                   [].append, clock, clock.sleep)

    polls = iter([_pr([_run("t", status="IN_PROGRESS", conclusion=None, url="job/2")]), _pr([_run("t", url="job/2")])])
    out = []
    status = pr_watch.watch([7], state, 3600, 60, 600, "checks", lambda n: next(polls), out.append, clock, clock.sleep)
    assert status == 0 and _kinds(out) == ["checks-done"] and out[0]["passed"] == ["t"]


def test_new_head_starts_the_checks_over():
    state = {}
    pr_watch.pr_events(state, _pr([_run("test", conclusion="FAILURE")]), 0, 600)
    events = pr_watch.pr_events(state, _pr([_run("test", conclusion="FAILURE")], sha="s2"), 1, 600)
    assert _kinds(events) == ["check-failed", "checks-done"]


def test_no_checks_waits_for_the_appear_timeout():
    state = {}
    assert pr_watch.pr_events(state, _pr(), 0, 600) == []
    assert pr_watch.pr_events(state, _pr(), 599, 600) == []
    assert _kinds(pr_watch.pr_events(state, _pr(), 600, 600)) == ["no-checks"]
    assert pr_watch.pr_events(state, _pr(), 900, 600) == []


def test_loop_comments_are_skipped_and_bots_are_flagged():
    state = {}
    thread = _thread("T1", _comment("c1", "nit: rename", "coderabbitai", "Bot"),
                     _comment("c2", "Renamed.\n\n" + pr_watch.MARKER, "ripta"))
    events = pr_watch.pr_events(state, _pr(threads=[thread]), 0, 600)
    assert _kinds(events) == ["comment"]
    assert events[0]["bot"] is True and events[0]["thread"] == "T1"

    thread["comments"]["nodes"].append(_comment("c3", "thanks, but also X", "coderabbitai", "Bot"))
    events = pr_watch.pr_events(state, _pr(threads=[thread]), 1, 600)
    assert [e["id"] for e in events] == ["c3"]


def test_user_comment_from_same_login_is_reported():
    events = pr_watch.pr_events({}, _pr(comments=[_comment("i1", "please split this", "ripta")]), 0, 600)
    assert _kinds(events) == ["comment"] and events[0]["kind"] == "conversation"


def test_empty_approval_is_not_an_event_but_changes_requested_is():
    reviews = [
        {"id": "r1", "state": "APPROVED", "body": "", "author": {"login": "h", "__typename": "User"}},
        {"id": "r2", "state": "CHANGES_REQUESTED", "body": "", "author": {"login": "h", "__typename": "User"}},
    ]
    events = pr_watch.pr_events({}, _pr(reviews=reviews), 0, 600)
    assert [e["id"] for e in events] == ["r2"]


def test_behind_is_reported_once_per_head():
    state = {}
    assert _kinds(pr_watch.pr_events(state, _pr(mergeStateStatus="BEHIND"), 0, 600)) == ["behind"]
    assert pr_watch.pr_events(state, _pr(mergeStateStatus="BEHIND"), 1, 600) == []
    assert _kinds(pr_watch.pr_events(state, _pr(mergeStateStatus="BEHIND", sha="s2"), 2, 600)) == ["behind"]


def test_merged_and_conflict_events():
    state = {}
    events = pr_watch.pr_events(state, _pr(mergeStateStatus="DIRTY"), 0, 600)
    assert _kinds(events) == ["conflict"]
    assert _kinds(pr_watch.pr_events(state, _pr(merged=True, state="MERGED"), 1, 600)) == ["merged"]
    assert pr_watch.pr_events(state, _pr(merged=True, state="MERGED"), 2, 600) == []


_AUTO = {"enabledAt": "t", "mergeMethod": "MERGE"}


def test_auto_merge_left_open_on_a_clean_pr_is_reported_once_after_the_grace():
    """Catches a loop that waits out its budget on an auto-merge GitHub never fires, as after a rerun."""
    state = {}
    clean = _pr([_run("t")], mergeStateStatus="CLEAN", autoMergeRequest=_AUTO)
    assert _kinds(pr_watch.pr_events(state, clean, 0, 600)) == ["checks-done"]
    assert pr_watch.pr_events(state, clean, pr_watch.AUTO_MERGE_GRACE - 1, 600) == []

    events = pr_watch.pr_events(state, clean, pr_watch.AUTO_MERGE_GRACE, 600)
    assert _kinds(events) == ["auto-merge-stalled"]
    assert events[0]["method"] == "MERGE" and events[0]["sha"] == "s1"
    assert pr_watch.pr_events(state, clean, pr_watch.AUTO_MERGE_GRACE + 60, 600) == []


def test_auto_merge_grace_restarts_when_the_pr_stops_being_clean():
    """Catches a stall reported for time the PR spent blocked, or on a rerun that is still running."""
    state = {}
    clean = _pr([_run("t")], mergeStateStatus="CLEAN", autoMergeRequest=_AUTO)
    pr_watch.pr_events(state, clean, 0, 600)
    pr_watch.pr_events(state, _pr([_run("t", status="QUEUED", conclusion=None)], mergeStateStatus="BLOCKED",
                                  autoMergeRequest=_AUTO), 100, 600)
    assert _kinds(pr_watch.pr_events(state, clean, 200, 600)) == ["checks-done"]
    assert pr_watch.pr_events(state, clean, 200 + pr_watch.AUTO_MERGE_GRACE - 1, 600) == []
    assert _kinds(pr_watch.pr_events(state, clean, 200 + pr_watch.AUTO_MERGE_GRACE, 600)) == ["auto-merge-stalled"]


def test_no_stall_without_auto_merge_or_while_the_pr_sits_in_a_merge_queue():
    """Catches a direct merge offered on a PR that never asked for one, or one a merge queue is handling."""
    for extra in ({"autoMergeRequest": None}, {"autoMergeRequest": _AUTO, "isInMergeQueue": True}):
        state = {}
        pr = _pr([_run("t")], mergeStateStatus="CLEAN", **extra)
        pr_watch.pr_events(state, pr, 0, 600)
        assert pr_watch.pr_events(state, pr, pr_watch.AUTO_MERGE_GRACE * 2, 600) == []


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_watch_exits_on_first_event_and_resumes_from_state(tmp_path):
    clock = _Clock()
    polls = iter([_pr([_run("t", status="QUEUED", conclusion=None)]), _pr([_run("t")])])
    out = []
    state = tmp_path / "state.json"
    status = pr_watch.watch([7], state, 3600, 60, 600, "event", lambda n: next(polls), out.append, clock, clock.sleep)
    assert status == 0 and _kinds(out) == ["checks-done"] and clock.now == 60

    out.clear()
    status = pr_watch.watch([7], state, 120, 60, 600, "event", lambda n: _pr([_run("t")]), out.append,
                            clock, clock.sleep)
    assert status == 124 and _kinds(out) == ["timeout"]
    assert json.loads(state.read_text())["prs"]["7"]["heads"]["s1"]["done"] is True


def test_watch_until_checks_waits_for_every_pr(tmp_path):
    clock = _Clock()
    prs = {7: iter([_pr(), _pr([_run("t")])]), 8: iter([_pr([_run("t")], number=8), _pr([_run("t")], number=8)])}
    out = []
    status = pr_watch.watch([7, 8], tmp_path / "s.json", 3600, 60, 600, "checks", lambda n: next(prs[n]),
                            out.append, clock, clock.sleep)
    assert status == 0
    assert [(e["pr"], e["event"]) for e in out] == [(8, "checks-done"), (7, "checks-done")]


def test_watch_reports_repeated_errors(tmp_path):
    clock = _Clock()

    def fail(n):
        raise pr_watch.GhError("HTTP 502")

    out = []
    status = pr_watch.watch([7], tmp_path / "s.json", 3600, 60, 600, "event", fail, out.append, clock, clock.sleep)
    assert status == 2 and out == [{"event": "error", "message": "HTTP 502", "consecutive": 3}]


def test_protection_merges_rulesets_and_classic():
    rules = [
        {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "ci"}]}},
        {"type": "pull_request", "parameters": {"required_approving_review_count": 1,
                                                "required_review_thread_resolution": True}},
    ]
    classic = {"required_status_checks": {"contexts": ["lint"]},
               "required_pull_request_reviews": {"required_approving_review_count": 2}}
    merged = pr_watch.merge_protection(pr_watch.protection_from_rules(rules), pr_watch.protection_from_classic(classic))
    assert merged == {"required_checks": ["ci", "lint"], "required_approvals": 2, "thread_resolution": True}


def reader_fetch(routes):
    def fetch(args):
        reply = routes[args[1]]
        if isinstance(reply, Exception):
            raise reply
        return reply
    return fetch


RULES_PATH = "repos/o/r/rules/branches/main"
CLASSIC_PATH = "repos/o/r/branches/main/protection"
BRANCH_PATH = "repos/o/r/branches/main"
BRANCH_BODY = {"protected": True, "protection": {"enabled": True, "required_status_checks": {"contexts": ["ci"]}}}


UNPROTECTED_BODY = {"protected": False, "protection": {"enabled": False, "required_status_checks": {"contexts": []}}}


def test_a_403_from_protection_is_unreadable_and_never_none():
    hidden = reader_fetch({RULES_PATH: [], CLASSIC_PATH: pr_watch.GhError("HTTP 403: Forbidden")})

    read = pr_watch.read_protection("o/r", "main", fetch=hidden)

    assert len(read.unreadable) == 1 and read.unreadable[0].startswith("branch protection")


def test_a_404_from_protection_on_a_protected_branch_reads_the_checks_from_the_branch_endpoint():
    """GitHub answers a non-admin's /protection read with 404, so a 404 cannot mean none.

    The branch endpoint carries no `strict` flag, so the read must say strictness is unknown.
    """
    fetch = reader_fetch({RULES_PATH: [], CLASSIC_PATH: pr_watch.GhError("HTTP 404: Not Found"), BRANCH_PATH: BRANCH_BODY})

    read = pr_watch.read_protection("o/r", "main", fetch=fetch)

    assert read.protection["required_checks"] == ["ci"]
    assert len(read.unreadable) == 1 and "strict" in read.unreadable[0]


def test_a_404_from_protection_on_an_unprotected_branch_is_none():
    fetch = reader_fetch({RULES_PATH: [], CLASSIC_PATH: pr_watch.GhError("HTTP 404: Not Found"), BRANCH_PATH: UNPROTECTED_BODY})

    read = pr_watch.read_protection("o/r", "main", fetch=fetch)

    assert (read.unreadable, read.protection["required_checks"]) == ([], [])


def test_a_404_from_protection_with_an_unreadable_branch_endpoint_is_unreadable():
    fetch = reader_fetch({RULES_PATH: [], CLASSIC_PATH: pr_watch.GhError("HTTP 404: Not Found"),
                          BRANCH_PATH: pr_watch.GhError("HTTP 500: boom")})

    read = pr_watch.read_protection("o/r", "main", fetch=fetch)

    assert len(read.unreadable) == 1


def test_the_protection_reader_reads_required_checks_from_the_branch_endpoint():
    fetch = reader_fetch({RULES_PATH: [], BRANCH_PATH: BRANCH_BODY})

    read = pr_watch.read_protection("o/r", "main", pr_watch.CLASSIC_BRANCH, fetch=fetch)

    assert read.unreadable == [] and read.protection["required_checks"] == ["ci"]
    assert read.classic == BRANCH_BODY["protection"]


def test_a_404_from_the_branch_endpoint_is_an_error_never_none():
    fetch = reader_fetch({RULES_PATH: [], BRANCH_PATH: pr_watch.GhError("HTTP 404: Not Found")})

    read = pr_watch.read_protection("o/r", "main", pr_watch.CLASSIC_BRANCH, fetch=fetch)

    assert len(read.unreadable) == 1


def test_none_from_the_branch_endpoint_comes_only_from_a_body_that_shows_none():
    unprotected = UNPROTECTED_BODY
    hidden = {"protected": True}

    none = pr_watch.read_protection("o/r", "main", pr_watch.CLASSIC_BRANCH,
                                    fetch=reader_fetch({RULES_PATH: [], BRANCH_PATH: unprotected}))
    unknown = pr_watch.read_protection("o/r", "main", pr_watch.CLASSIC_BRANCH,
                                       fetch=reader_fetch({RULES_PATH: [], BRANCH_PATH: hidden}))

    assert none.unreadable == [] and none.protection["required_checks"] == []
    assert len(unknown.unreadable) == 1


def test_one_unreadable_part_is_reported_though_the_other_returned_checks():
    rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "from-rules"}]}}]
    fetch = reader_fetch({RULES_PATH: rules, BRANCH_PATH: pr_watch.GhError("HTTP 403: Forbidden")})

    read = pr_watch.read_protection("o/r", "main", pr_watch.CLASSIC_BRANCH, fetch=fetch)

    assert read.protection["required_checks"] == ["from-rules"] and len(read.unreadable) == 1


def test_ci_systems(tmp_path):
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
    (tmp_path / "cloudbuild.yaml").write_text("steps: []\n")
    assert [s["system"] for s in pr_watch.ci_systems(tmp_path)] == ["github-actions", "cloud-build"]


def _monorepo(root):
    """A git repo with workflows at the root, and a Cloud Build config at the root and in each app."""
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for rel, text in {".github/workflows/ci.yml": "on: pull_request\n", "cloudbuild.yaml": "steps: []\n",
                      "apps/a/cloudbuild.yaml": "steps: []\n", "apps/b/cloudbuild-pr.yml": "steps: []\n",
                      "apps/b/README.md": "no config here\n", "node_modules/x/cloudbuild.yaml": "steps: []\n",
                      ".gitignore": "node_modules/\n"}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    return root / "apps" / "a"


def test_ci_systems_reads_the_checkout_root_from_a_subdirectory(tmp_path):
    """Catches preflight reporting no CI when run from an app directory of a monorepo.

    The workflows live at the repo root. A search rooted at the working directory misses them.
    """
    app = _monorepo(tmp_path)
    systems = {s["system"]: s for s in pr_watch.ci_systems(app)}
    assert set(systems) == {"github-actions", "cloud-build"}


def test_ci_systems_lists_every_cloud_build_config_at_any_depth(tmp_path):
    """Catches a per-app config going unreported, so callers cannot tell the apps apart.

    Ignored directories stay out of the list.
    """
    app = _monorepo(tmp_path)
    cloud_build = next(s for s in pr_watch.ci_systems(app) if s["system"] == "cloud-build")
    assert cloud_build["configs"] == ["apps/a/cloudbuild.yaml", "apps/b/cloudbuild-pr.yml", "cloudbuild.yaml"]


def test_ci_systems_sees_a_cloud_build_config_only_in_an_app(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "apps" / "a").mkdir(parents=True)
    (tmp_path / "apps" / "a" / "cloudbuild.yaml").write_text("steps: []\n")
    systems = pr_watch.ci_systems(tmp_path)
    assert [(s["system"], s["configs"]) for s in systems] == [("cloud-build", ["apps/a/cloudbuild.yaml"])]


def test_ci_other_bases_reads_workflows_at_the_checkout_root_from_a_subdirectory(tmp_path):
    """Catches a verdict of no CI system for an app directory whose repo root holds the workflows."""
    app = _monorepo(tmp_path)
    systems = [s for s in pr_watch.ci_systems(app) if s["system"] == "github-actions"]
    assert pr_watch.ci_other_bases(app, systems)["answer"] == "yes"


def test_preflight_reports_ci_from_a_subdirectory_of_the_checkout(monkeypatch, tmp_path):
    """Catches a monorepo app's preflight reporting no CI, so the loop never reads its logs."""
    app = _monorepo(tmp_path)
    monkeypatch.chdir(app)
    report = _preflight_with_origin(monkeypatch)
    assert [s["system"] for s in report["ci"]] == ["github-actions", "cloud-build"]
    assert report["ci"][1]["configs"] == ["apps/a/cloudbuild.yaml", "apps/b/cloudbuild-pr.yml", "cloudbuild.yaml"]
    assert Path(report["repo_root"]).samefile(tmp_path)


def _preflight_with_origin(monkeypatch):
    """Run preflight in the working directory, a checkout whose only remote is the base repo."""
    subprocess.run(["git", "remote", "add", "origin", "https://github.com/acme/widget.git"], check=True)
    repo = {"nameWithOwner": "acme/widget", "viewerPermission": "WRITE", "autoMergeAllowed": True,
            "mergeCommitAllowed": True, "squashMergeAllowed": True, "rebaseMergeAllowed": False,
            "deleteBranchOnMerge": True, "viewerDefaultMergeMethod": "MERGE", "defaultBranchRef": {"name": "main"},
            "isFork": False, "parent": None}

    def fake_gh_json(args):
        if args[1].endswith("/protection"):
            raise pr_watch.GhError("HTTP 404")
        if args[1].endswith("/branches/main") and "/rules/" not in args[1]:
            return UNPROTECTED_BODY
        return []

    monkeypatch.setattr(pr_watch, "gh", lambda args: "acme/widget\n" if args[:2] == ["repo", "view"] else "")
    monkeypatch.setattr(pr_watch, "gh_json", fake_gh_json)
    monkeypatch.setattr(pr_watch, "graphql", lambda query, **kw: {"repository": repo})
    monkeypatch.setattr(pr_watch, "gcloud_status", lambda: "ok")
    monkeypatch.setattr(pr_watch, "cloud_build_verdict",
                        lambda *args: {"answer": "unknown", "reason": "triggers not read in this test"})
    return pr_watch.preflight("main")


def test_failures_extract_log_ids():
    pr = _pr([
        _run("unit", conclusion="FAILURE", url="https://github.com/o/r/actions/runs/123/job/456"),
        _run("gcb", conclusion="FAILURE",
             url="https://console.cloud.google.com/cloud-build/builds;region=us-west1/"
                 "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0?project=p"),
        _run("ok"),
    ])
    unit, gcb = pr_watch.failures_of(pr)
    assert (unit["system"], unit["run"], unit["job"]) == ("github-actions", "123", "456")
    assert (gcb["system"], gcb["region"], gcb["build"]) == ("cloud-build", "us-west1", "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0")


NOT_ACQUIRED = "The job was not acquired by Runner of type hosted even after multiple attempts"
SUPERSEDED = "Canceling since a higher priority waiting request for ci-refs/pull/7/merge exists"
CAPACITY = "Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times."


def _never_started(monkeypatch, *messages, conclusion="CANCELLED", job="/job/456", **fields):
    """Run `failures_of` on one failed Actions check whose job and annotations GitHub answers as given."""
    answers = {
        "repos/o/r/actions/jobs/456": {"runner_name": "", "steps": [], **fields},
        "repos/o/r/check-runs/456/annotations?per_page=100": [{"message": m} for m in messages],
    }
    monkeypatch.setattr(pr_watch, "gh_json", lambda args: answers[args[1]])
    check = _run("mac", conclusion=conclusion, url=f"https://github.com/o/r/actions/runs/123{job}")
    return pr_watch.failures_of(_pr([check]))[0]


def test_a_job_no_runner_took_is_marked_never_started(monkeypatch):
    assert _never_started(monkeypatch, CAPACITY, NOT_ACQUIRED)["never_started"] == "yes"


@pytest.mark.parametrize("messages, extra", [
    pytest.param([CAPACITY, SUPERSEDED], {}, id="a newer push cancelled it in the queue"),
    pytest.param([], {}, id="cancelled with no annotation"),
    pytest.param([NOT_ACQUIRED], {"runner_name": "GitHub Actions 1"}, id="a runner took it, so its own steps wrote the text"),
    pytest.param([NOT_ACQUIRED], {"steps": [{"name": "build"}]}, id="it ran a step that wrote the text"),
    pytest.param([NOT_ACQUIRED], {"conclusion": "FAILURE"}, id="it failed instead of being cancelled"),
])
def test_other_failures_are_not_marked_never_started(monkeypatch, messages, extra):
    """Catches a rule that trusts one sign. Each sign alone also fits a job that says something about the PR."""
    assert _never_started(monkeypatch, *messages, **extra)["never_started"] == "no"


def test_an_unreadable_answer_is_unknown_and_keeps_the_other_failures(monkeypatch):
    def refuse(args):
        raise pr_watch.GhError("HTTP 403")

    monkeypatch.setattr(pr_watch, "gh_json", refuse)
    mac, unit = pr_watch.failures_of(_pr([
        _run("mac", conclusion="CANCELLED", url="https://github.com/o/r/actions/runs/123/job/456"),
        _run("unit", conclusion="FAILURE", url="https://github.com/o/r/actions/runs/123/job/789"),
    ]))
    assert (mac["never_started"], mac["never_started_error"]) == ("unknown", "HTTP 403")
    assert unit["never_started"] == "no"


def test_a_cancelled_check_whose_url_names_no_job_is_unknown(monkeypatch):
    assert _never_started(monkeypatch, NOT_ACQUIRED, job="")["never_started"] == "unknown"


def test_marker_is_added_once():
    assert pr_watch.marked("done").endswith(pr_watch.MARKER)
    assert pr_watch.marked(pr_watch.marked("done")).count(pr_watch.MARKER) == 1


REPO = {"mergeCommitAllowed": True, "squashMergeAllowed": True, "rebaseMergeAllowed": False}


def test_merge_methods_start_from_repo_switches():
    assert pr_watch.merge_methods(REPO, []) == {"allowed": ["MERGE", "SQUASH"], "merge_queue": None}
    assert pr_watch.merge_methods(REPO, None)["allowed"] == ["MERGE", "SQUASH"]


def test_merge_methods_are_narrowed_by_rulesets():
    linear = pr_watch.merge_methods(REPO, [{"type": "required_linear_history"}])
    assert linear["allowed"] == ["SQUASH"]

    restricted = [{"type": "pull_request", "parameters": {"allowed_merge_methods": ["merge", "rebase"]}}]
    assert pr_watch.merge_methods(REPO, restricted)["allowed"] == ["MERGE"]

    unrestricted = [{"type": "pull_request", "parameters": {"required_approving_review_count": 1}}]
    assert pr_watch.merge_methods(REPO, unrestricted)["allowed"] == ["MERGE", "SQUASH"]


def test_merge_queue_makes_stacking_unviable():
    methods = pr_watch.merge_methods(REPO, [{"type": "merge_queue", "parameters": {"merge_method": "SQUASH"}}])
    assert methods["merge_queue"] == {"merge_method": "SQUASH"}
    summary = pr_watch.stacking_summary(methods)
    assert summary["viable"] is False and summary["reasons"] == ["the base uses a merge queue"]


def test_stacking_needs_merge_commits():
    methods = pr_watch.merge_methods(REPO, [{"type": "required_linear_history"}])
    assert pr_watch.stacking_summary(methods) == {
        "viable": False, "reasons": ["merge commits are not allowed on the base"]}
    assert pr_watch.stacking_summary(pr_watch.merge_methods(REPO, [])) == {"viable": True, "reasons": []}


def test_strict_up_to_date_from_rulesets_and_classic():
    strict_rule = {"type": "required_status_checks",
                   "parameters": {"strict_required_status_checks_policy": True, "required_status_checks": []}}
    loose_rule = {"type": "required_status_checks", "parameters": {"strict_required_status_checks_policy": False}}
    assert pr_watch.strict_from_rules([strict_rule]) is True
    assert pr_watch.strict_from_rules([loose_rule]) is False
    assert pr_watch.strict_from_classic({"required_status_checks": {"strict": True}}) is True
    assert pr_watch.strict_from_classic({"required_status_checks": {"strict": False}}) is False
    assert pr_watch.strict_from_classic({}) is False


WORKFLOWS = {
    "plain": ("on:\n  push:\n    branches: [main]\n  pull_request:\njobs: {}\n", "yes"),
    "types only": ("on:\n  pull_request:\n    types: [opened]\n  push:\n", "yes"),
    "inline list": ("on: [push, pull_request]\n", "yes"),
    "inline scalar": ("on: pull_request\n", "yes"),
    "list item": ("on:\n  - push\n  - pull_request\n", "yes"),
    "literal branches": ("on:\n  pull_request:\n    branches:\n      - main\n      - 'release'\n", "no"),
    "inline branches": ("on:\n  pull_request:\n    branches: [main]\n", "no"),
    "glob branches": ("on:\n  pull_request:\n    branches:\n      - 'agent/**'\n", "unknown"),
    "ignore": ("on:\n  pull_request:\n    branches-ignore:\n      - docs\n", "unknown"),
    "inline mapping filter": ("on:\n  pull_request: {branches: [main]}\n", "unknown"),
    "push filter only": ("on:\n  push:\n    branches: [main]\n", None),
    "target is not pull_request": ("on:\n  pull_request_target:\n", None),
    "event name in a condition": ("on: push\njobs:\n  a:\n    if: github.event_name == 'pull_request'\n", None),
    "comment": ("on:\n  push:\n  # pull_request:\n", None),
}


def test_workflow_pr_bases():
    for label, (text, expected) in WORKFLOWS.items():
        assert pr_watch.workflow_pr_bases(text) == expected, label


def _workflows(root, **files):
    folder = root / ".github" / "workflows"
    folder.mkdir(parents=True)
    for name, text in files.items():
        (folder / f"{name}.yml").write_text(text)
    return pr_watch.ci_systems(root)


def test_ci_other_bases_is_yes_when_every_pr_workflow_builds_any_base(tmp_path):
    systems = _workflows(tmp_path, ci=WORKFLOWS["plain"][0], lint=WORKFLOWS["types only"][0])
    assert pr_watch.ci_other_bases(tmp_path, systems)["answer"] == "yes"


def test_ci_other_bases_is_unknown_when_workflows_disagree(tmp_path):
    """The required check may come from the filtered workflow, so one unfiltered workflow proves nothing."""
    systems = _workflows(tmp_path, ci=WORKFLOWS["plain"][0], lint=WORKFLOWS["inline branches"][0])
    assert pr_watch.ci_other_bases(tmp_path, systems)["answer"] == "unknown"


def test_ci_other_bases_is_no_when_every_pr_workflow_filters(tmp_path):
    systems = _workflows(tmp_path, ci=WORKFLOWS["inline branches"][0], push=WORKFLOWS["push filter only"][0])
    assert pr_watch.ci_other_bases(tmp_path, systems)["answer"] == "no"


def test_ci_other_bases_is_no_without_pr_workflows(tmp_path):
    systems = _workflows(tmp_path, push=WORKFLOWS["push filter only"][0])
    answer = pr_watch.ci_other_bases(tmp_path, systems)
    assert answer["answer"] == "no" and "pull_request" in answer["reason"]


def test_ci_other_bases_unknown_for_filters_and_other_systems(tmp_path):
    systems = _workflows(tmp_path, ci=WORKFLOWS["plain"][0], lint=WORKFLOWS["ignore"][0])
    assert pr_watch.ci_other_bases(tmp_path, systems)["answer"] == "unknown"

    (tmp_path / "cloudbuild.yaml").write_text("steps: []\n")
    systems = pr_watch.ci_systems(tmp_path)
    answer = pr_watch.ci_other_bases(tmp_path, [s for s in systems if s["system"] == "cloud-build"])
    assert answer["answer"] == "unknown" and "outside the checkout" in answer["reason"]


def test_ci_other_bases_unknown_without_ci(tmp_path):
    assert pr_watch.ci_other_bases(tmp_path, [])["answer"] == "unknown"


BUILD_URL = "https://console.cloud.google.com/cloud-build/builds;region=us-central1/build-1?project=111"
TRIGGER_URL = "https://console.cloud.google.com/cloud-build/triggers;region=us-central1/edit/trig-1?project=111"
GLOBAL_BUILD_URL = "https://console.cloud.google.com/cloud-build/builds/build-1?project=111"


def _cb_run(name="ci (proj-a)", url=BUILD_URL, app="google-cloud-developer-connect"):
    return {"name": name, "app": {"slug": app}, "details_url": url}


def _fake_cloud(monkeypatch, runs, trigger, merged=(("1", "sha1"),), build_trigger="trig-1", fail=None):
    gcloud_calls = []

    def fake_gh_json(args):
        if args[:2] == ["pr", "list"]:
            return [{"number": int(n), "headRefOid": sha} for n, sha in merged]
        return {"check_runs": runs.get(args[1].split("/commits/")[1].split("/")[0], [])}

    def fake_gcloud(args):
        gcloud_calls.append(args)
        if fail and fail in args:
            raise pr_watch.GcloudError(f"{fail} denied")
        if args[:2] == ["projects", "describe"]:
            return "proj-a\n"
        if args[:2] == ["builds", "describe"]:
            return build_trigger + "\n"
        return json.dumps(trigger)

    monkeypatch.setattr(pr_watch, "gh_json", fake_gh_json)
    monkeypatch.setattr(pr_watch, "gcloud", fake_gcloud)
    return gcloud_calls


def _verdict(required=()):
    return pr_watch.cloud_build_verdict("o/r", "main", list(required), "agent/topic/batch")


def test_cloud_build_developer_connect_trigger_matching_everything_is_yes(monkeypatch):
    calls = _fake_cloud(monkeypatch, {"sha1": [_cb_run()]},
                        {"name": "t", "developerConnectEventConfig": {"pullRequest": {"branch": ".*"}}})
    assert _verdict()["answer"] == "yes"
    assert ["builds", "describe", "build-1", "--project", "proj-a", "--region", "us-central1",
            "--format=value(buildTriggerId)"] in calls


def test_cloud_build_first_gen_trigger_filtered_to_main_is_no(monkeypatch):
    _fake_cloud(monkeypatch, {"sha1": [_cb_run(app="google-cloud-build")]},
                {"name": "main-only", "github": {"pullRequest": {"branch": "^main$"}}})
    answer = _verdict()
    assert answer["answer"] == "no" and "main-only" in answer["reason"]


def test_cloud_build_trigger_url_skips_the_build_lookup(monkeypatch):
    calls = _fake_cloud(monkeypatch, {"sha1": [_cb_run(url=TRIGGER_URL)]},
                        {"repositoryEventConfig": {"pullRequest": {"branch": ".*"}}})
    assert _verdict()["answer"] == "yes"
    assert not any(c[:2] == ["builds", "describe"] for c in calls)


def test_cloud_build_global_build_url_omits_region(monkeypatch):
    calls = _fake_cloud(monkeypatch, {"sha1": [_cb_run(url=GLOBAL_BUILD_URL)]},
                        {"github": {"pullRequest": {"branch": ".*"}}})
    assert _verdict()["answer"] == "yes"
    assert all("--region" not in c for c in calls)


def test_cloud_build_push_trigger_does_not_build_prs(monkeypatch):
    _fake_cloud(monkeypatch, {"sha1": [_cb_run()]}, {"name": "pusher", "github": {"push": {"branch": ".*"}}})
    assert _verdict()["answer"] == "no"


def test_cloud_build_re2_pattern_python_rejects_is_unknown(monkeypatch):
    _fake_cloud(monkeypatch, {"sha1": [_cb_run()]}, {"github": {"pullRequest": {"branch": "(?P<x"}}})
    assert _verdict()["answer"] == "unknown"


def test_cloud_build_lookup_failure_is_unknown_with_the_step(monkeypatch):
    _fake_cloud(monkeypatch, {"sha1": [_cb_run()]}, {}, fail="projects")
    answer = _verdict()
    assert answer["answer"] == "unknown" and "projects denied" in answer["reason"]


def test_cloud_build_without_check_runs_is_unknown(monkeypatch):
    _fake_cloud(monkeypatch, {"sha1": [_cb_run(app="github-actions")]}, {})
    answer = _verdict()
    assert answer["answer"] == "unknown" and "no Cloud Build check runs" in answer["reason"]


def test_cloud_build_uses_the_newest_pr_with_cloud_build_checks_and_looks_each_trigger_up_once(monkeypatch):
    calls = _fake_cloud(monkeypatch, {"sha1": [], "sha2": [_cb_run("a"), _cb_run("b")]},
                        {"github": {"pullRequest": {"branch": ".*"}}}, merged=(("1", "sha1"), ("2", "sha2")))
    assert _verdict()["answer"] == "yes"
    assert sum(c[:3] == ["builds", "triggers", "describe"] for c in calls) == 1
    assert sum(c[:2] == ["projects", "describe"] for c in calls) == 1


def test_cloud_build_only_required_checks_count(monkeypatch):
    _fake_cloud(monkeypatch, {"sha1": [_cb_run("required"), _cb_run("optional", url=TRIGGER_URL)]},
                {"github": {"pullRequest": {"branch": "^main$"}}})
    assert _verdict(["other"])["answer"] == "unknown"
    assert _verdict(["required"])["answer"] == "no"


def test_ci_other_bases_takes_the_cloud_build_verdict(tmp_path):
    (tmp_path / "cloudbuild.yaml").write_text("steps: []\n")
    systems = pr_watch.ci_systems(tmp_path)
    assert pr_watch.ci_other_bases(tmp_path, systems, {"answer": "yes", "reason": "r"})["answer"] == "yes"
    unreadable = {"answer": "unknown", "reason": "gcloud is unauthenticated"}
    assert pr_watch.ci_other_bases(tmp_path, systems, unreadable)["reason"] == "gcloud is unauthenticated"


def _fake_gcloud(monkeypatch, tmp_path, refresh):
    """Put a gcloud on PATH that lists one account, and whose forced refresh runs the `refresh` shell lines."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "gcloud"
    script.write_text(f"""#!/bin/sh
case "$1 $2" in
  "auth list") echo dev@example.com ;;
  "config config-helper")
    case "$*" in
      *--force-auth-refresh*) ;;
      *) echo 2026-01-01T00:00:00Z; exit 0 ;;
    esac
    {refresh}
    ;;
  *) echo "unexpected gcloud call: $*" >&2; exit 64 ;;
esac
""")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")


def test_gcloud_status_is_not_ok_when_the_listed_account_cannot_refresh(monkeypatch, tmp_path):
    """A listed account proves nothing about its credentials. gcloud lists an account whose refresh token
    has expired, and it answers from a cached access token unless the refresh is forced.

    This cannot prove that a real gcloud fails the same way. It pins the calls and how a failure reads.
    """
    _fake_gcloud(monkeypatch, tmp_path, """
    echo "ERROR: (gcloud.config.config-helper) There was a problem refreshing your current auth tokens: reauth" >&2
    echo "Please run:" >&2
    echo "  $ gcloud auth login" >&2
    exit 1""")
    assert pr_watch.gcloud_status() == "error: There was a problem refreshing your current auth tokens: reauth"


def test_gcloud_status_is_ok_when_the_forced_refresh_works(monkeypatch, tmp_path):
    _fake_gcloud(monkeypatch, tmp_path, "echo 2026-01-01T00:00:00Z")
    assert pr_watch.gcloud_status() == "ok"


REPO_SLUG = "example-owner/example-repo"


# -- pr_watch --repo ---------------------------------------------------------------------------


def test_repo_override_skips_the_checkout_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(args):
        raise AssertionError("must not ask the checkout")

    monkeypatch.setattr(pr_watch, "gh", forbidden)
    assert pr_watch.repo_slug("example-owner/example-repo") == ("example-owner", "example-repo")


@pytest.mark.parametrize("bad", ["example-repo", "a/b/c", "a b/c", "#12"])
def test_repo_override_must_look_like_owner_slash_name(bad: str) -> None:
    with pytest.raises(pr_watch.GhError, match="OWNER/NAME"):
        pr_watch.repo_slug(bad)


def test_snapshot_with_repo_queries_that_repository(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    seen = []

    def fake_fetch(owner, name, number):
        seen.append((owner, name, number))
        return {"number": number, "state": "OPEN", "merged": False, "headRefOid": "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"}

    monkeypatch.setattr(pr_watch, "fetch_pr", fake_fetch)
    assert pr_watch.main(["pr_watch.py", "--repo", REPO_SLUG, "snapshot", "--pr", "4"]) == 0
    assert seen == [("example-owner", "example-repo", 4)]
    assert json.loads(capsys.readouterr().out)["number"] == 4


def test_comment_with_repo_targets_that_repository(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = []
    monkeypatch.setattr(pr_watch, "gh", lambda args: calls.append(args) or "https://example.invalid/c\n")
    body = tmp_path / "body.md"
    body.write_text("hello")
    assert pr_watch.main(["pr_watch.py", "--repo", REPO_SLUG, "comment", "--pr", "4", "--body-file", str(body)]) == 0
    assert calls[0][:5] == ["pr", "comment", "4", "-R", REPO_SLUG]


def _step(name, status="completed", number=1):
    return {"name": name, "status": status, "conclusion": "success" if status == "completed" else None,
            "number": number}


def _job(name, status="in_progress", steps=(), jid=11):
    return {"id": jid, "name": name, "status": status, "conclusion": "success" if status == "completed" else None,
            "html_url": f"https://example.test/job/{jid}", "steps": list(steps)}


def _wait(polls, *, run=None, job="build", step=None, cancel=False, timeout=3600, cancel_result=True):
    """Drive wait_job with scripted polls. Each poll is (run_or_None, jobs) or an exception to raise."""
    clock = _Clock()
    polls = iter(polls)
    cancelled = []
    out = []

    def poll():
        item = next(polls)
        if isinstance(item, Exception):
            raise item
        return item

    def do_cancel(run_id):
        cancelled.append(run_id)
        return cancel_result

    status = pr_watch.wait_job(poll, job, step, cancel, timeout, 30, do_cancel, out.append, clock, clock.sleep)
    return status, out, cancelled, clock


_RUN = {"id": 900, "status": "in_progress", "name": "ci", "html_url": "https://example.test/run/900"}
_DONE_RUN = {**_RUN, "status": "completed"}


def test_wait_job_cancels_once_the_step_finishes_while_the_job_runs():
    status, out, cancelled, clock = _wait([
        (None, []),
        (_RUN, [_job("build", steps=[_step("unit", "in_progress")])]),
        (_RUN, [_job("build", steps=[_step("unit"), _step("lint", "in_progress", 2)])]),
    ], step="unit", cancel=True)
    assert status == 0 and cancelled == [900] and clock.now == 60
    assert _kinds(out) == ["run-found", "step-done"]
    assert out[-1]["cancelled"] is True and out[-1]["job_id"] == 11
    assert out[-1]["log_command"] == "gh run view 900 --job 11 --log"


def test_wait_job_skips_the_cancel_when_the_run_already_finished():
    status, out, cancelled, _ = _wait([(_DONE_RUN, [_job("build", "completed", [_step("unit")])])],
                                      step="unit", cancel=True)
    assert status == 0 and cancelled == [] and out[-1]["cancelled"] is False


def test_wait_job_reports_a_cancel_that_lost_the_race_to_the_run_ending():
    status, out, cancelled, _ = _wait([(_RUN, [_job("build", steps=[_step("unit")])])],
                                      step="unit", cancel=True, cancel_result=False)
    assert status == 0 and cancelled == [900] and out[-1]["cancelled"] is False


def test_wait_job_without_a_step_waits_for_the_whole_job():
    status, out, _, _ = _wait([
        (_RUN, [_job("build", steps=[_step("unit")])]),
        (_RUN, [_job("build", "completed", [_step("unit")])]),
    ])
    assert status == 0 and _kinds(out) == ["run-found", "job-done"]


def test_wait_job_matches_matrix_names_exactly_and_lists_them_on_a_miss():
    jobs = [_job("build (linux)", jid=1), _job("build (mac)", jid=2)]
    status, out, _, _ = _wait([(_DONE_RUN, jobs)], job="build")
    assert status == 1 and out[-1]["event"] == "not-found" and out[-1]["available"] == ["build (linux)", "build (mac)"]

    status, out, _, _ = _wait([(_RUN, [_job("build (mac)", "completed", jid=2), jobs[0]])], job="build (mac)")
    assert status == 0 and out[-1]["job_id"] == 2


def test_wait_job_keeps_waiting_for_a_job_that_has_not_started_yet():
    status, out, _, _ = _wait([
        (_RUN, [_job("setup")]),
        (_RUN, [_job("setup", "completed"), _job("build", "completed", jid=12)]),
    ])
    assert status == 0 and out[-1]["job_id"] == 12


def test_wait_job_reports_a_missing_step_once_the_job_ends():
    status, out, _, _ = _wait([
        (_RUN, [_job("build", steps=[_step("unit", "in_progress")])]),
        (_RUN, [_job("build", "completed", [_step("unit")])]),
    ], step="integration")
    assert status == 1 and out[-1] == {"event": "not-found", "kind": "step", "name": "integration",
                                       "available": ["unit"]}


def test_wait_job_times_out_waiting_for_the_run():
    status, out, _, _ = _wait([(None, [])] * 3, timeout=60)
    assert status == 124 and out == [{"event": "timeout", "after": 60}]


def test_wait_job_tolerates_blips_but_reports_repeated_errors():
    blip = pr_watch.GhError("HTTP 502")
    status, out, _, _ = _wait([blip, blip, (_RUN, [_job("build", "completed")])])
    assert status == 0 and _kinds(out) == ["run-found", "job-done"]

    status, out, _, _ = _wait([blip, blip, blip])
    assert status == 2 and out == [{"event": "error", "message": "HTTP 502", "consecutive": 3}]


def _runs(*runs):
    return [{"id": rid, "name": name, "path": f".github/workflows/{path}", "event": "push",
             "status": "in_progress", "html_url": f"u/{rid}"} for rid, name, path in runs]


_WORKFLOWS = [{"name": "CI", "path": ".github/workflows/ci.yml"}, {"name": "Lint", "path": ".github/workflows/lint.yaml"}]


def test_workflow_is_named_by_display_name_file_name_or_stem():
    ci = {".github/workflows/ci.yml"}
    assert pr_watch.workflow_paths(_WORKFLOWS, "CI") == ci
    assert pr_watch.workflow_paths(_WORKFLOWS, "ci.yml") == ci
    assert pr_watch.workflow_paths(_WORKFLOWS, "ci") == ci
    assert pr_watch.workflow_paths(_WORKFLOWS, "lint") == {".github/workflows/lint.yaml"}
    assert pr_watch.workflow_paths(_WORKFLOWS, "deploy") == set()


def test_run_for_sha_picks_the_newest_run_of_the_named_workflow():
    runs = _runs((5, "CI", "ci.yml"), (9, "CI", "ci.yml"), (7, "Lint", "lint.yaml"))
    assert pr_watch.pick_run(runs, {".github/workflows/ci.yml"})["id"] == 9
    assert pr_watch.pick_run(runs, {".github/workflows/lint.yaml"})["id"] == 7
    assert pr_watch.pick_run(runs[:2], {".github/workflows/lint.yaml"}) is None
    assert pr_watch.pick_run([], None) is None


def test_run_for_sha_without_a_workflow_must_be_unambiguous():
    # `run-name:` gives each run of one workflow its own name, so ambiguity is judged by path.
    assert pr_watch.pick_run(_runs((5, "CI for main", "ci.yml"), (9, "CI for pr", "ci.yml")), None)["id"] == 9
    with pytest.raises(pr_watch.Ambiguous) as e:
        pr_watch.pick_run(_runs((5, "CI", "ci.yml"), (7, "Lint", "lint.yaml")), None)
    assert e.value.available == [".github/workflows/ci.yml", ".github/workflows/lint.yaml"]


def test_jobs_are_paged_past_the_first_hundred(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = {1: {"total_count": 101, "jobs": [_job(f"j{i}", jid=i) for i in range(100)]},
             2: {"total_count": 101, "jobs": [_job("j100", jid=100)]}}
    calls = []

    def fake(args):
        calls.append(args[1])
        return pages[int(args[1].rsplit("page=", 1)[1])]

    monkeypatch.setattr(pr_watch, "gh_json", fake)
    jobs = pr_watch.fetch_jobs("o", "r", 900)
    assert len(jobs) == 101 and len(calls) == 2
    assert calls[0] == "repos/o/r/actions/runs/900/jobs?filter=latest&per_page=100&page=1"


# -- remotes ------------------------------------------------------------------------------------


@pytest.mark.parametrize("url, slug", [
    ("https://github.com/acme/widget.git", "acme/widget"),
    ("https://github.com/acme/widget", "acme/widget"),
    ("https://github.com/acme/widget/", "acme/widget"),
    ("git@github.com:acme/widget.git", "acme/widget"),
    ("ssh://git@github.com/acme/widget.git", "acme/widget"),
    ("git@gh-work:acme/widget.git", "acme/widget"),
    ("https://user@github.com/acme/widget.git", "acme/widget"),
    ("https://ghe.example.invalid/acme/widget.git", "acme/widget"),
    ("ssh://git@ghe.example.invalid:2222/acme/widget.git", "acme/widget"),
    ("/srv/git/widget.git", None),
    ("widget", None),
])
def test_remote_slug(url, slug):
    assert pr_watch.remote_slug(url) == slug


def _lookup(table):
    calls = []

    def lookup(slug):
        calls.append(slug)
        value = table[slug]
        if isinstance(value, Exception):
            raise value
        return value

    return lookup, calls


@pytest.mark.parametrize("url", ["git@gh-work:acme/widget.git", "https://user@github.com/acme/widget.git",
                                 "https://ghe.example.invalid/acme/widget.git"])
def test_single_remote_on_any_host_is_the_mainline(url):
    """Regression: matching only literal github.com URLs left an SSH alias or GHE checkout with no mainline."""
    lookup, _ = _lookup({})
    got = pr_watch.resolve_remotes({"origin": url}, "acme/widget", None, None, lookup)
    assert (got["mainline"], got["push"], got["needs"]) == ("origin", "origin", [])


def test_same_repo_checkout_pushes_where_it_fetches():
    """A checkout whose only remote is the base must keep today's behavior: no fork, no head prefix."""
    lookup, calls = _lookup({})
    got = pr_watch.resolve_remotes({"origin": "git@github.com:acme/widget.git"}, "acme/widget", None, None, lookup)
    assert got == {"mainline": "origin", "push": "origin", "push_repo": "acme/widget", "fork": False,
                   "head_prefix": "", "needs": []}
    assert calls == []


def test_fork_checkout_fetches_upstream_and_pushes_to_the_fork():
    """Regression: the skills read the mainline from origin and opened the PR with a bare head branch."""
    remotes = {"origin": "https://github.com/someone/widget.git", "upstream": "https://github.com/acme/widget.git"}
    lookup, _ = _lookup({"someone/widget": {"parent": "acme/widget", "can_push": True}})
    got = pr_watch.resolve_remotes(remotes, "acme/widget", "upstream", None, lookup)
    assert got == {"mainline": "upstream", "push": "origin", "push_repo": "someone/widget", "fork": True,
                   "head_prefix": "someone:", "needs": []}


def test_push_default_names_the_push_remote():
    remotes = {"origin": "https://github.com/someone/widget.git", "upstream": "https://github.com/acme/widget.git"}
    lookup, calls = _lookup({})
    got = pr_watch.resolve_remotes(remotes, "acme/widget", None, "upstream", lookup)
    assert (got["push"], got["fork"], got["head_prefix"]) == ("upstream", False, "")
    assert calls == []


def test_unrelated_remote_is_not_a_push_target():
    remotes = {"origin": "https://github.com/acme/widget.git", "mirror": "https://github.com/other/thing.git"}
    lookup, _ = _lookup({"other/thing": {"parent": None, "can_push": True}})
    got = pr_watch.resolve_remotes(remotes, "acme/widget", None, None, lookup)
    assert (got["mainline"], got["push"], got["fork"]) == ("origin", "origin", False)


def test_no_remote_for_the_base_is_a_need():
    lookup, _ = _lookup({})
    got = pr_watch.resolve_remotes({"origin": "https://github.com/someone/widget.git"}, "acme/widget", None, None,
                                   lookup)
    assert got["mainline"] is None and got["push"] is None
    assert "acme/widget" in got["needs"][0] and "git remote add" in got["needs"][0]


def test_two_forks_without_origin_among_them_is_a_need():
    remotes = {"upstream": "https://github.com/acme/widget.git",
               "a": "https://github.com/one/widget.git", "b": "https://github.com/two/widget.git"}
    fork = {"parent": "acme/widget", "can_push": True}
    lookup, _ = _lookup({"one/widget": fork, "two/widget": fork})
    got = pr_watch.resolve_remotes(remotes, "acme/widget", None, None, lookup)
    assert got["push"] is None and "remote.pushDefault" in got["needs"][0]


def test_fork_the_viewer_cannot_push_to_is_a_need():
    remotes = {"origin": "https://github.com/someone/widget.git", "upstream": "https://github.com/acme/widget.git"}
    lookup, _ = _lookup({"someone/widget": {"parent": "acme/widget", "can_push": False}})
    got = pr_watch.resolve_remotes(remotes, "acme/widget", None, None, lookup)
    assert got["push"] == "origin" and "someone/widget" in got["needs"][0]


def test_unreadable_remote_is_a_need_not_a_guess():
    remotes = {"origin": "https://github.com/someone/widget.git", "upstream": "https://github.com/acme/widget.git"}
    lookup, _ = _lookup({"someone/widget": pr_watch.GhError("HTTP 404")})
    got = pr_watch.resolve_remotes(remotes, "acme/widget", None, None, lookup)
    assert got["push"] is None and "HTTP 404" in got["needs"][0]


def test_git_remotes_reads_urls_resolution_and_push_default(tmp_path):
    import subprocess
    for args in (["init", "-q"], ["remote", "add", "origin", "https://github.com/someone/widget.git"],
                 ["remote", "add", "upstream", "https://github.com/acme/widget.git"],
                 ["config", "remote.upstream.gh-resolved", "base"], ["config", "remote.pushDefault", "origin"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    assert pr_watch.git_remotes(tmp_path) == (
        {"origin": "https://github.com/someone/widget.git", "upstream": "https://github.com/acme/widget.git"},
        "upstream", "origin")


def test_fork_push_makes_stacking_unviable():
    methods = pr_watch.merge_methods(REPO, [])
    assert pr_watch.stacking_summary(methods, fork=True) == {
        "viable": False, "reasons": ["branches push to a fork, and a PR's base must be a branch of the base repo"]}


def test_preflight_reports_fork_remotes_and_takes_stacking_off(monkeypatch, tmp_path):
    """Callers read `remotes` from preflight, so a fork checkout must surface there and veto stacking."""
    import subprocess
    for args in (["init", "-q"], ["remote", "add", "origin", "git@github.com:someone/widget.git"],
                 ["remote", "add", "upstream", "https://github.com/acme/widget.git"],
                 ["config", "remote.upstream.gh-resolved", "base"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)

    repo = {"nameWithOwner": "acme/widget", "viewerPermission": "WRITE", "autoMergeAllowed": True,
            "mergeCommitAllowed": True, "squashMergeAllowed": True, "rebaseMergeAllowed": False,
            "deleteBranchOnMerge": True, "viewerDefaultMergeMethod": "MERGE", "defaultBranchRef": {"name": "main"},
            "isFork": False, "parent": None}

    def fake_gh(args):
        return "acme/widget\n" if args[:2] == ["repo", "view"] else ""

    def fake_gh_json(args):
        if args == ["api", "repos/someone/widget"]:
            return {"parent": {"full_name": "acme/widget"}, "permissions": {"push": True}}
        if args[1].endswith("/protection"):
            raise pr_watch.GhError("HTTP 404")
        if args[1].endswith("/branches/main") and "/rules/" not in args[1]:
            return UNPROTECTED_BODY
        return []

    monkeypatch.setattr(pr_watch, "gh", fake_gh)
    monkeypatch.setattr(pr_watch, "gh_json", fake_gh_json)
    monkeypatch.setattr(pr_watch, "graphql", lambda query, **kw: {"repository": repo})

    report = pr_watch.preflight("main")
    assert report["remotes"] == {"mainline": "upstream", "push": "origin", "push_repo": "someone/widget",
                                 "fork": True, "head_prefix": "someone:"}
    assert report["needs"] == []
    assert report["stacking"]["viable"] is False


def _preflight_in_fork_only_checkout(monkeypatch, tmp_path, resolved):
    """Run preflight where the only remote is a fork, and gh resolves the checkout to that fork."""
    import subprocess
    for args in (["init", "-q"], ["remote", "add", "origin", "git@github.com:someone/widget.git"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    if resolved:
        subprocess.run(["git", "config", "remote.origin.gh-resolved", "base"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)

    repo = {"nameWithOwner": "someone/widget", "viewerPermission": "ADMIN", "autoMergeAllowed": True,
            "mergeCommitAllowed": True, "squashMergeAllowed": True, "rebaseMergeAllowed": False,
            "deleteBranchOnMerge": True, "viewerDefaultMergeMethod": "MERGE", "defaultBranchRef": {"name": "main"},
            "isFork": True, "parent": {"nameWithOwner": "acme/widget"}}

    def fake_gh_json(args):
        if args[1].endswith("/protection"):
            raise pr_watch.GhError("HTTP 404")
        if args[1].endswith("/branches/main") and "/rules/" not in args[1]:
            return UNPROTECTED_BODY
        return []

    monkeypatch.setattr(pr_watch, "gh", lambda args: "someone/widget\n" if args[:2] == ["repo", "view"] else "")
    monkeypatch.setattr(pr_watch, "gh_json", fake_gh_json)
    monkeypatch.setattr(pr_watch, "graphql", lambda query, **kw: {"repository": repo})
    return pr_watch.preflight("main")


def test_preflight_holds_the_remotes_when_gh_falls_back_to_a_fork(monkeypatch, tmp_path):
    """Catches a fork-only checkout planned against the fork's stale mainline and the fork's empty protection.

    With no remote for the parent and no `gh repo set-default`, gh resolves the checkout to the
    fork by default, not by choice. Preflight cannot tell which repo the PRs should land in.
    """
    report = _preflight_in_fork_only_checkout(monkeypatch, tmp_path, resolved=False)

    assert report["remotes"]["mainline"] is None and report["remotes"]["push"] is None
    assert report["stacking"]["viable"] is False
    assert any("acme/widget" in need and "someone/widget" in need and "pr-targets.json" in need
               for need in report["needs"])


def test_preflight_takes_a_fork_chosen_with_set_default_as_the_base(monkeypatch, tmp_path):
    """Catches a need that keeps nagging a user who chose to land PRs in their own fork."""
    report = _preflight_in_fork_only_checkout(monkeypatch, tmp_path, resolved=True)

    assert report["remotes"]["mainline"] == "origin" and report["remotes"]["fork"] is False
    assert report["needs"] == []


@pytest.mark.parametrize("url, slug, want", [
    ("git@github.com:someone/widget.git", "acme/widget", "git@github.com:acme/widget.git"),
    ("https://github.com/someone/widget", "acme/widget", "https://github.com/acme/widget"),
    ("https://user@github.com/someone/widget-fork.git/", "acme/widget", "https://user@github.com/acme/widget.git/"),
    ("git@gh-work:someone/widget.git", "acme/widget", "git@gh-work:acme/widget.git"),
    ("ssh://git@ghe.example.invalid:2222/someone/widget.git", "acme/widget",
     "ssh://git@ghe.example.invalid:2222/acme/widget.git"),
    ("/srv/git/widget.git", "acme/widget", None),
])
def test_sibling_url_keeps_the_host_and_scheme(url, slug, want):
    """Catches an added parent remote that hardcodes github.com over HTTPS for an SSH alias or GHE fork."""
    assert pr_watch.sibling_url(url, slug) == want


FORK_REPO = {"nameWithOwner": "someone/widget", "viewerPermission": "ADMIN", "autoMergeAllowed": True,
             "mergeCommitAllowed": True, "squashMergeAllowed": True, "rebaseMergeAllowed": False,
             "deleteBranchOnMerge": True, "viewerDefaultMergeMethod": "MERGE", "defaultBranchRef": {"name": "main"},
             "isFork": True, "parent": {"nameWithOwner": "acme/widget"}}
PARENT_REPO = {**FORK_REPO, "nameWithOwner": "acme/widget", "viewerPermission": "WRITE", "isFork": False,
               "parent": None}


API_CALLS: list = []


def _target_preflight(monkeypatch, tmp_path, remotes, gh_picks, *, resolved=None, saved=None, fetch_error=None,
                      key="github.com/someone/widget", read_only=False):
    """Run preflight in a checkout with `remotes`, where gh's own pick is `gh_picks`.

    `saved` is the PR target saved under `key`. Returns the report, the gh set-default calls, and
    the remote URLs after the run. `git fetch` is faked, since the URLs point nowhere.
    """
    import subprocess
    API_CALLS.clear()
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=checkout, check=True)
    for name, url in remotes.items():
        subprocess.run(["git", "remote", "add", name, url], cwd=checkout, check=True)
    if resolved:
        subprocess.run(["git", "config", f"remote.{resolved}.gh-resolved", "base"], cwd=checkout, check=True)
    monkeypatch.chdir(checkout)
    if saved:
        config = tmp_path / "home" / ".config" / "coding_agent_standards"
        config.mkdir(parents=True)
        (config / "pr-targets.json").write_text(json.dumps({"repos": {key: {"target": saved}}}))

    defaults = []
    repos = {"someone/widget": FORK_REPO, "acme/widget": PARENT_REPO}

    def fake_gh(args):
        if args[:2] == ["repo", "view"]:
            return gh_picks + "\n"
        if args[:2] == ["repo", "set-default"]:
            defaults.append(args[2])
        return ""

    def fake_gh_json(args):
        API_CALLS.append(args)
        if args == ["api", "repos/someone/widget"]:
            return {"parent": {"full_name": "acme/widget"}, "permissions": {"push": True}}
        if args in (["api", "repos/acme/widget"], ["api", "repos/other/thing"]):
            return {"parent": None, "permissions": {"push": True}}
        if args[1].endswith("/protection"):
            raise pr_watch.GhError("HTTP 404")
        if args[1].endswith("/branches/main") and "/rules/" not in args[1]:
            return UNPROTECTED_BODY
        return []

    real_change = pr_watch.git_change

    def fake_change(cwd, *args):
        return fetch_error if args[0] == "fetch" else real_change(cwd, *args)

    monkeypatch.setattr(pr_watch, "gh", fake_gh)
    monkeypatch.setattr(pr_watch, "gh_json", fake_gh_json)
    monkeypatch.setattr(pr_watch, "git_change", fake_change)
    monkeypatch.setattr(pr_watch, "graphql", lambda query, owner, name: {"repository": repos[f"{owner}/{name}"]})
    report = pr_watch.preflight("main", read_only=read_only)
    return report, defaults, pr_watch.git_remotes(checkout)[0]


LONE = {"origin": "git@github.com:someone/widget.git"}
BOTH = {"origin": "git@github.com:someone/widget.git", "upstream": "https://github.com/acme/widget.git"}


def test_lone_fork_saved_as_fork_lands_in_the_fork_and_sets_gh_default(monkeypatch, tmp_path):
    """Catches a saved choice that preflight honors while `gh pr create` still asks gh, and lands elsewhere."""
    report, defaults, _ = _target_preflight(monkeypatch, tmp_path, LONE, "someone/widget", saved="fork")

    assert report["needs"] == []
    assert report["repo"]["nameWithOwner"] == "someone/widget"
    assert report["remotes"]["mainline"] == "origin" and report["remotes"]["fork"] is False
    assert defaults == ["github.com/someone/widget"]
    assert report["pr_target"]["target"] == "fork"
    assert report["pr_target"]["changed"] == ["gh repo set-default github.com/someone/widget"]


def test_lone_fork_saved_as_parent_adds_upstream_from_the_fork_url(monkeypatch, tmp_path):
    """Catches a fresh clone of a fork that needs the parent remote added by hand on every clone."""
    report, defaults, urls = _target_preflight(monkeypatch, tmp_path, LONE, "someone/widget", saved="parent")

    assert report["needs"] == []
    assert urls["upstream"] == "git@github.com:acme/widget.git"
    assert report["repo"]["nameWithOwner"] == "acme/widget"
    assert report["remotes"] == {"mainline": "upstream", "push": "origin", "push_repo": "someone/widget",
                                 "fork": True, "head_prefix": "someone:"}
    assert defaults == ["github.com/acme/widget"]
    assert report["pr_target"]["changed"] == ["git remote add upstream git@github.com:acme/widget.git",
                                              "git fetch upstream", "gh repo set-default github.com/acme/widget"]


def test_lone_fork_on_another_host_adds_upstream_on_that_host(monkeypatch, tmp_path):
    """Catches a GHE or SSH-alias fork whose added parent remote points at github.com."""
    remotes = {"origin": "ssh://git@ghe.example.invalid:2222/someone/widget.git"}
    report, defaults, urls = _target_preflight(monkeypatch, tmp_path, remotes, "someone/widget", saved="parent",
                                               key="ghe.example.invalid/someone/widget")

    assert report["needs"] == []
    assert urls["upstream"] == "ssh://git@ghe.example.invalid:2222/acme/widget.git"
    assert defaults == ["ghe.example.invalid/acme/widget"]
    assert report["pr_target"]["key"] == "ghe.example.invalid/someone/widget"


def test_failed_fetch_of_the_added_upstream_is_a_need(monkeypatch, tmp_path):
    report, defaults, urls = _target_preflight(monkeypatch, tmp_path, LONE, "someone/widget", saved="parent",
                                               fetch_error="Permission denied (publickey)")

    assert report["remotes"]["mainline"] is None
    assert any("git fetch upstream" in need and "Permission denied" in need for need in report["needs"])
    assert defaults == []


def test_upstream_pointing_elsewhere_is_never_reused(monkeypatch, tmp_path):
    remotes = {"origin": "git@github.com:someone/widget.git", "upstream": "https://github.com/other/thing.git"}
    report, defaults, urls = _target_preflight(monkeypatch, tmp_path, remotes, "someone/widget", saved="parent")

    assert urls["upstream"] == "https://github.com/other/thing.git"
    assert report["remotes"]["mainline"] is None
    assert any("other/thing" in need for need in report["needs"])
    assert defaults == []


def test_fork_with_parent_remote_and_no_target_asks(monkeypatch, tmp_path):
    """Catches a fork checkout whose PRs silently land in the parent when the user wants them in the fork."""
    report, defaults, _ = _target_preflight(monkeypatch, tmp_path, BOTH, "acme/widget")

    assert report["remotes"]["mainline"] is None
    assert report["pr_target"]["target"] is None and report["pr_target"]["key"] == "github.com/someone/widget"
    assert any("pr-targets.json" in need and "someone/widget" in need for need in report["needs"])
    assert defaults == []


def test_fork_with_parent_remote_saved_as_fork_switches_gh_to_the_fork(monkeypatch, tmp_path):
    report, defaults, _ = _target_preflight(monkeypatch, tmp_path, BOTH, "acme/widget", saved="fork")

    assert report["needs"] == []
    assert report["repo"]["nameWithOwner"] == "someone/widget"
    assert report["remotes"]["mainline"] == "origin" and report["remotes"]["fork"] is False
    assert defaults == ["github.com/someone/widget"]


def test_fork_with_parent_remote_saved_as_parent_pins_gh_to_the_parent(monkeypatch, tmp_path):
    report, defaults, urls = _target_preflight(monkeypatch, tmp_path, BOTH, "acme/widget", saved="parent")

    assert report["needs"] == []
    assert report["remotes"]["mainline"] == "upstream" and report["remotes"]["fork"] is True
    assert defaults == ["github.com/acme/widget"]
    assert urls == BOTH


def test_saved_target_that_contradicts_set_default_is_a_need(monkeypatch, tmp_path):
    """Catches a saved target that silently overrides, or is overridden by, an explicit set-default."""
    report, defaults, _ = _target_preflight(monkeypatch, tmp_path, BOTH, "acme/widget", resolved="upstream",
                                            saved="fork")

    assert report["remotes"]["mainline"] is None
    assert any("gh repo set-default --unset" in need for need in report["needs"])
    assert defaults == []


def test_fork_chosen_with_set_default_beside_a_parent_remote_needs_nothing(monkeypatch, tmp_path):
    report, defaults, _ = _target_preflight(monkeypatch, tmp_path, BOTH, "someone/widget", resolved="origin")

    assert report["needs"] == []
    assert report["pr_target"]["target"] == "fork" and report["pr_target"]["explicit"] == "fork"
    assert defaults == []


def test_unparseable_pr_targets_file_is_a_need(monkeypatch, tmp_path):
    config = tmp_path / "home" / ".config" / "coding_agent_standards"
    config.mkdir(parents=True)
    (config / "pr-targets.json").write_text("{not json")
    report, defaults, _ = _target_preflight(monkeypatch, tmp_path, LONE, "someone/widget")

    assert report["remotes"]["mainline"] is None
    assert any("pr-targets.json cannot be read" in need for need in report["needs"])


def test_invalid_saved_target_is_a_need(monkeypatch, tmp_path):
    report, _, _ = _target_preflight(monkeypatch, tmp_path, LONE, "someone/widget", saved="upstream")
    assert any("'upstream'" in need and "parent, fork" in need for need in report["needs"])


def _preflight_with_rules(monkeypatch, tmp_path, prefix, rules_for, bypass, *,
                          remote="https://github.com/acme/widget.git", key="github.com/acme/widget", repo_flag=None):
    """Run preflight in a plain checkout. `rules_for` maps a branch name to its rulesets' rules.

    A `prefix` lands in a branches.json under a throwaway home, saved under `key`.
    """
    import subprocess
    checkout, home = tmp_path / "checkout", tmp_path / "home"
    checkout.mkdir()
    for args in (["init", "-q"], ["remote", "add", "origin", remote]):
        subprocess.run(["git", *args], cwd=checkout, check=True)
    monkeypatch.chdir(checkout)
    monkeypatch.setenv("HOME", str(home))
    if prefix is not None:
        config = home / ".config" / "coding_agent_standards"
        config.mkdir(parents=True)
        (config / "branches.json").write_text(json.dumps({"repos": {key: {"prefix": prefix}}}))

    repo = {"nameWithOwner": "acme/widget", "viewerPermission": "WRITE", "autoMergeAllowed": True,
            "mergeCommitAllowed": True, "squashMergeAllowed": True, "rebaseMergeAllowed": False,
            "deleteBranchOnMerge": True, "viewerDefaultMergeMethod": "MERGE", "defaultBranchRef": {"name": "main"},
            "isFork": False, "parent": None}
    asked = []

    def fake_gh_json(args):
        path = args[1]
        if path.endswith("/protection"):
            raise pr_watch.GhError("HTTP 404")
        if path.endswith("/branches/main") and "/rules/" not in path:
            return UNPROTECTED_BODY
        if path.startswith("repos/acme/widget/rules/branches/"):
            branch = urllib.parse.unquote(path.rsplit("/", 1)[1])
            if branch != "main":
                asked.append(branch)
            return rules_for.get(branch, [])
        if path.startswith("repos/acme/widget/rulesets/"):
            return {"id": 7, "name": "No nested branches", "current_user_can_bypass": bypass}
        return []

    monkeypatch.setattr(pr_watch, "gh", lambda args: "acme/widget\n" if args[:2] == ["repo", "view"] else "")
    monkeypatch.setattr(pr_watch, "gh_json", fake_gh_json)
    monkeypatch.setattr(pr_watch, "graphql", lambda query, **kw: {"repository": repo})
    return pr_watch.preflight("main", repo_flag), asked


NESTED = [{"type": "creation", "ruleset_id": 7}, {"type": "update", "ruleset_id": 7},
          {"type": "max_file_size", "ruleset_id": 9}]


def test_preflight_names_the_ruleset_that_rejects_agent_branches(monkeypatch, tmp_path):
    """Catches a run that pushes branch after branch into a ruleset it cannot bypass."""
    report, asked = _preflight_with_rules(monkeypatch, tmp_path, None, {"agent/topic/batch": NESTED}, "never")

    assert asked == ["agent/topic/batch"]
    assert report["branches"]["prefix"] == "agent/" and report["branches"]["source"] == "default"
    assert report["branches"]["key"] == "github.com/acme/widget"
    assert report["branches"]["blocked_by"] == [
        {"ruleset_id": 7, "name": "No nested branches", "rules": ["creation", "update"], "bypass": "never"}]
    assert any("No nested branches" in need and "branches.json" in need and "github.com/acme/widget" in need
               for need in report["needs"])


def test_preflight_passes_a_ruleset_the_viewer_can_bypass(monkeypatch, tmp_path):
    report, _ = _preflight_with_rules(monkeypatch, tmp_path, None, {"agent/topic/batch": NESTED}, "always")
    assert report["branches"]["blocked_by"] == [] and report["needs"] == []


def test_preflight_probes_the_configured_prefix(monkeypatch, tmp_path):
    """Catches a probe that keeps testing agent/ after branches.json set a flat prefix."""
    report, asked = _preflight_with_rules(monkeypatch, tmp_path, "me.agent.", {"agent/topic/batch": NESTED}, "never")

    assert asked == ["me.agent.topic.batch"]
    assert report["branches"] == {"prefix": "me.agent.", "source": "config", "key": "github.com/acme/widget",
                                  "sample": "me.agent.topic.batch", "blocked_by": []}
    assert report["needs"] == []


@pytest.mark.parametrize("remote", ["git@github.com:acme/widget.git", "ssh://git@github.com/Acme/Widget",
                                    "https://github.com/acme/widget"])
def test_every_clone_url_form_finds_the_same_prefix(monkeypatch, tmp_path, remote):
    """Catches a prefix saved from one clone that another clone of the same repo cannot find."""
    report, _ = _preflight_with_rules(monkeypatch, tmp_path, "me.agent.", {}, "never", remote=remote)
    assert report["branches"]["prefix"] == "me.agent."


def test_preflight_without_a_checkout_reads_the_prefix_by_repo(monkeypatch, tmp_path):
    """Catches a sweep over repos with no checkout that ignores their saved prefix."""
    report, asked = _preflight_with_rules(monkeypatch, tmp_path, "me.agent.", {}, "never", repo_flag="acme/widget")
    assert asked == ["me.agent.topic.batch"]


def test_preflight_reports_a_prefix_without_a_separator_as_a_need(monkeypatch, tmp_path):
    report, asked = _preflight_with_rules(monkeypatch, tmp_path, "me.agent", {}, "never")
    assert asked == []
    assert any("branches.json" in need and "separator" in need for need in report["needs"])


@pytest.mark.parametrize("prefix,parts,name", [
    ("agent/", ("topic",), "agent/topic"),
    ("agent/", ("topic", "batch"), "agent/topic/batch"),
    ("me.agent.", ("topic", "batch"), "me.agent.topic.batch"),
])
def test_branch_name_joins_parts_with_the_prefix_separator(prefix, parts, name):
    assert pr_watch.branch_name(prefix, *parts) == name


@pytest.mark.parametrize("prefix,parts", [
    ("me.agent", ("topic",)),
    ("", ("topic",)),
    ("me.agent.", ("a/b",)),
    ("agent/", ("",)),
    ("agent/", ("bad..name",)),
])
def test_branch_name_refuses_names_that_break_the_scheme(prefix, parts):
    with pytest.raises(ValueError):
        pr_watch.branch_name(prefix, *parts)


def test_cloud_build_probes_the_branch_it_is_given(monkeypatch):
    """Catches a trigger probe that still tries agent/ after the prefix changed."""
    _fake_cloud(monkeypatch, {"sha1": [_cb_run()]},
                {"name": "t", "developerConnectEventConfig": {"pullRequest": {"branch": "^agent/"}}})
    assert pr_watch.cloud_build_verdict("o/r", "main", [], "me.agent.topic.batch")["answer"] == "no"


def test_read_only_preflight_leaves_a_lone_fork_without_an_upstream_remote(monkeypatch, tmp_path):
    """Catches a read-only preflight that still adds and fetches `upstream` in a fork checkout.

    It cannot show that the protection read is unchanged by the flag. Other tests cover that read.
    """
    report, defaults, urls = _target_preflight(monkeypatch, tmp_path, LONE, "someone/widget", saved="parent",
                                               read_only=True)

    assert urls == LONE
    assert defaults == []
    assert report["pr_target"]["changed"] == []
    assert report["pr_target"]["target"] == "parent"
    assert report["repo"]["nameWithOwner"] == "acme/widget"
    assert len(report["needs"]) == 1
    assert "no git remote points at acme/widget" in report["needs"][0]
    assert "git remote add upstream git@github.com:acme/widget.git" in report["needs"][0]


def test_read_only_preflight_reports_the_set_default_it_skipped(monkeypatch, tmp_path):
    """Catches a read-only preflight that runs `gh repo set-default`, or skips it without saying so."""
    report, defaults, urls = _target_preflight(monkeypatch, tmp_path, BOTH, "acme/widget", saved="fork",
                                               read_only=True)

    assert defaults == []
    assert urls == BOTH
    assert report["pr_target"]["changed"] == []
    assert report["repo"]["nameWithOwner"] == "someone/widget"
    assert len(report["needs"]) == 1
    assert "gh repo set-default github.com/someone/widget" in report["needs"][0]


def test_read_only_preflight_still_reads_protection_of_the_settled_repo(monkeypatch, tmp_path):
    """Catches a read-only mode that skips the protection read the heuristic exists to make."""
    report, _, _ = _target_preflight(monkeypatch, tmp_path, LONE, "someone/widget", saved="parent", read_only=True)

    assert report["base"] == "main"
    assert report["protection_unreadable"] == []
    assert ["api", "repos/acme/widget/rules/branches/main"] in API_CALLS
    assert ["api", "repos/someone/widget/rules/branches/main"] not in API_CALLS


def test_read_only_flag_reaches_preflight(monkeypatch):
    """Catches a `--read-only` flag the parser accepts but the subcommand never passes on."""
    seen = {}
    monkeypatch.setattr(pr_watch, "preflight", lambda base, repo=None, prefix=None, read_only=False:
                        seen.update(read_only=read_only) or {})
    assert pr_watch.main(["pr_watch.py", "preflight", "--read-only"]) == 0
    assert seen == {"read_only": True}
