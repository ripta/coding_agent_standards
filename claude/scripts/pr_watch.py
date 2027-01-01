#!/usr/bin/env python3
"""Watch GitHub pull requests for CI results and review activity, and act on review threads.

    python3 pr_watch.py [--repo OWNER/NAME] preflight [--base BRANCH] [--branch-prefix PREFIX] [--read-only]
    python3 pr_watch.py snapshot --pr N
    python3 pr_watch.py watch --pr N [--pr M ...] --state FILE --timeout SECONDS
    python3 pr_watch.py threads --pr N
    python3 pr_watch.py failures --pr N
    python3 pr_watch.py reply --thread ID --body-file FILE
    python3 pr_watch.py comment --pr N --body-file FILE
    python3 pr_watch.py resolve --thread ID
    python3 pr_watch.py wait-job (--run ID | --sha SHA [--workflow NAME]) --job NAME [--step NAME] [--cancel] --timeout SECONDS

Every subcommand prints JSON on stdout. `watch` and `wait-job` print one JSON object per line, one per event.
Run it from inside the repository's checkout, or pass the global `--repo OWNER/NAME` before the
subcommand to work on a repository without a checkout. One invocation names one repository, so a
sweep over several repositories runs one process per repository. With `--repo`, `preflight` skips
the checkout's CI files and answers unknown for whether CI builds PRs against other bases.

`preflight` reads the CI files from the checkout's top, wherever in the checkout it runs, and
reports that top as `repo_root`. With `--repo` there is no checkout, so `repo_root` is absent. The
`ci` list names each system found. Its Cloud Build entry lists every `cloudbuild*.y*ml` config in
the checkout, at any depth, as paths relative to `repo_root`. A monorepo's per-app configs show up
there.

`preflight` also settles the prefix of agent-owned branch names: `--branch-prefix`, else the
base repo's entry in ~/.config/coding_agent_standards/branches.json, else `agent/`. It reports
the rulesets that would reject a branch named that way.

In a fork checkout, `preflight` settles which repo PRs land in from the fork's saved PR target in
~/.config/coding_agent_standards/pr-targets.json, or from `gh repo set-default`. It then makes the
checkout agree, so later gh calls resolve the same repo: it adds and fetches an `upstream` remote
for a parent no remote holds, and runs `gh repo set-default`. It reports what it changed in
`pr_target.changed`. With `--read-only`, `preflight` changes nothing in the checkout. It adds no
remote, fetches nothing, and runs no `gh repo set-default`. Each change it would have made goes in
`needs` instead, `pr_target.changed` stays empty, and the protection read is the same. Callers that
only read protection, such as a risk check, pass it.

`failures` marks each failing Actions job with `never_started`. It is `yes` when GitHub cancelled the
job because no runner took it, so the failure says nothing about the PR. It is `unknown`, with the
cause in `never_started_error`, when a cancelled job could not be read. Otherwise it is `no`.

`gh` reads its credentials from ~/.config/gh, which a sandboxed shell cannot read, so run this
script through cg or with the sandbox disabled.

Replies and comments this script posts carry MARKER. `watch` never reports a comment that carries
it, so the loop's own replies do not wake the loop. The replies come from the user's own `gh`
identity, so filtering by author would also drop the user's real comments.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from base_remote import (PR_TARGETS_FILE, GhError, decide_pr_target, git_remotes, pick_mainline, remote_slug,
                         repo_key, resolve_remotes, saved_pr_target, sibling_url)

MARKER = "<!-- merge-fix-loop -->"

PENDING, PASS, FAIL = "pending", "pass", "fail"

# CheckRun conclusions that count as passing. Everything else that is COMPLETED fails.
PASSING_CONCLUSIONS = {"SUCCESS", "NEUTRAL", "SKIPPED"}

# Consecutive failed polls before `watch` reports an error. A single failed request is usually a
# network blip or a rate-limit window, not a reason to wake the loop.
ERROR_THRESHOLD = 3

# The start of the annotation GitHub puts on a hosted-runner job it cancelled because no runner took it.
NOT_ACQUIRED = "The job was not acquired by Runner"

# Seconds a PR may sit open, CLEAN, with its checks done and auto-merge on, before `watch` reports
# the auto-merge as stalled. GitHub sometimes never fires an auto-merge, as after a failed check is
# rerun to green, so the loop merges directly instead of waiting out its budget.
AUTO_MERGE_GRACE = 300

PR_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      number url state merged isDraft mergeable mergeStateStatus headRefName baseRefName headRefOid isInMergeQueue
      autoMergeRequest { enabledAt mergeMethod }
      commits(last: 1) { nodes { commit { oid statusCheckRollup { state
        contexts(first: 100) { pageInfo { hasNextPage } nodes {
          __typename
          ... on CheckRun { name status conclusion detailsUrl }
          ... on StatusContext { context state targetUrl }
        } }
      } } } }
      reviewThreads(first: 100) { pageInfo { hasNextPage } nodes {
        id isResolved isOutdated path line
        comments(first: 50) { nodes {
          id databaseId body createdAt url author { login __typename }
        } }
      } }
      reviews(last: 50) { nodes { id state body submittedAt url author { login __typename } } }
      comments(last: 50) { nodes { id body createdAt url author { login __typename } } }
    }
  }
}
"""

REPO_QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner viewerPermission autoMergeAllowed mergeCommitAllowed squashMergeAllowed
    rebaseMergeAllowed deleteBranchOnMerge viewerDefaultMergeMethod defaultBranchRef { name }
    isFork parent { nameWithOwner }
  }
}
"""

REPLY_MUTATION = """
mutation($thread: ID!, $body: String!) {
  addPullRequestReviewThreadReply(input: {pullRequestReviewThreadId: $thread, body: $body}) {
    comment { id url }
  }
}
"""

RESOLVE_MUTATION = """
mutation($thread: ID!) {
  resolveReviewThread(input: {threadId: $thread}) { thread { id isResolved } }
}
"""


def gh(args: list[str]) -> str:
    try:
        result = subprocess.run(["gh", *args], capture_output=True, text=True)
    except FileNotFoundError as e:
        raise GhError("gh is not installed") from e
    if result.returncode != 0:
        raise GhError(result.stderr.strip() or f"gh {' '.join(args)} exited {result.returncode}")
    return result.stdout


def gh_json(args: list[str]) -> Any:
    return json.loads(gh(args))


def graphql(query: str, **variables: Any) -> dict[str, Any]:
    args = ["api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        flag = "-F" if isinstance(value, int) else "-f"
        args += [flag, f"{key}={value}"]
    data = gh_json(args)
    if data.get("errors"):
        raise GhError("; ".join(e.get("message", "") for e in data["errors"]))
    return data["data"]


REPO_SLUG = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def repo_slug(override: str | None = None) -> tuple[str, str]:
    """Return (owner, name) from `--repo` when given, else from the checkout's remote."""
    if override:
        if not REPO_SLUG.match(override):
            raise GhError(f"--repo must look like OWNER/NAME, got {override!r}")
        owner, name = override.split("/")
        return owner, name
    owner, name = gh(["repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"]).strip().split("/")
    return owner, name


def fetch_pr(owner: str, name: str, number: int) -> dict[str, Any]:
    pr = graphql(PR_QUERY, owner=owner, name=name, number=number)["repository"]["pullRequest"]
    if pr is None:
        raise GhError(f"PR #{number} not found in {owner}/{name}")
    return pr


# -- normalization ---------------------------------------------------------------------------


def author_of(node: dict[str, Any]) -> dict[str, Any]:
    author = node.get("author") or {}
    login = author.get("login") or "ghost"
    return {"author": login, "bot": author.get("__typename") == "Bot" or login.endswith("[bot]")}


def normalize_check(node: dict[str, Any]) -> dict[str, Any]:
    if node.get("__typename") == "StatusContext":
        state = node.get("state")
        bucket = PASS if state == "SUCCESS" else FAIL if state in ("FAILURE", "ERROR") else PENDING
        return {"name": node.get("context"), "bucket": bucket, "detail": state, "url": node.get("targetUrl")}

    if node.get("status") != "COMPLETED":
        bucket, detail = PENDING, node.get("status")
    else:
        detail = node.get("conclusion")
        bucket = PASS if detail in PASSING_CONCLUSIONS else FAIL
    return {"name": node.get("name"), "bucket": bucket, "detail": detail, "url": node.get("detailsUrl")}


def checks_of(pr: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    nodes = pr.get("commits", {}).get("nodes") or []
    rollup = (nodes[0]["commit"].get("statusCheckRollup") if nodes else None) or {}
    contexts = rollup.get("contexts") or {}
    checks = [normalize_check(n) for n in contexts.get("nodes") or []]
    return checks, bool((contexts.get("pageInfo") or {}).get("hasNextPage"))


def summarize(pr: dict[str, Any]) -> dict[str, Any]:
    checks, truncated = checks_of(pr)
    threads = pr.get("reviewThreads") or {}
    unresolved = [t for t in threads.get("nodes") or [] if not t.get("isResolved")]
    return {
        "number": pr["number"],
        "url": pr.get("url"),
        "state": pr.get("state"),
        "merged": pr.get("merged"),
        "draft": pr.get("isDraft"),
        "head": pr.get("headRefName"),
        "base": pr.get("baseRefName"),
        "sha": pr.get("headRefOid"),
        "mergeable": pr.get("mergeable"),
        "merge_state": pr.get("mergeStateStatus"),
        "auto_merge": pr.get("autoMergeRequest"),
        "in_merge_queue": bool(pr.get("isInMergeQueue")),
        "checks": checks,
        "checks_truncated": truncated,
        "pending": sorted(c["name"] for c in checks if c["bucket"] == PENDING),
        "failed": sorted(c["name"] for c in checks if c["bucket"] == FAIL),
        "unresolved_threads": len(unresolved),
        "threads_truncated": bool((threads.get("pageInfo") or {}).get("hasNextPage")),
    }


def thread_view(thread: dict[str, Any]) -> dict[str, Any]:
    comments = [
        {"id": c["id"], "url": c.get("url"), "body": c.get("body", ""), "created": c.get("createdAt"),
         "ours": MARKER in (c.get("body") or ""), **author_of(c)}
        for c in (thread.get("comments") or {}).get("nodes") or []
    ]
    return {"thread": thread["id"], "path": thread.get("path"), "line": thread.get("line"),
            "resolved": thread.get("isResolved"), "outdated": thread.get("isOutdated"), "comments": comments}


# -- events ----------------------------------------------------------------------------------


def pr_events(state: dict[str, Any], pr: dict[str, Any], now: float, appear_timeout: float) -> list[dict[str, Any]]:
    """Compare one poll of a PR against what earlier polls reported, and return the new events.

    `state` is mutated to record what was reported, so the same event is never emitted twice, even
    across separate runs that share a state file. Check events are keyed by head SHA, so a push
    starts the checks over.

    A rerun keeps the head SHA, so it starts one check over instead. A check is a rerun when it
    returns to pending, or when its URL changes. The URL catches a rerun that finished between two
    polls. The pending state catches a status whose URL stays the same. Either one clears that
    check's report and the head's `done`, so the rerun's result is reported again.
    """
    number = pr["number"]
    events: list[dict[str, Any]] = []
    seen: set[str] = set(state.setdefault("seen", []))
    per_pr = state.setdefault("prs", {}).setdefault(str(number), {})

    def emit(event: str, **fields: Any) -> None:
        events.append({"event": event, "pr": number, **fields})

    if pr.get("merged"):
        if not per_pr.get("merged"):
            per_pr["merged"] = True
            emit("merged")
        return events
    if pr.get("state") == "CLOSED":
        if not per_pr.get("closed"):
            per_pr["closed"] = True
            emit("closed")
        return events

    sha = pr.get("headRefOid") or ""
    head = per_pr.setdefault("heads", {}).setdefault(sha, {"first_seen": now, "reported": {}})
    checks, _ = checks_of(pr)
    urls = head.setdefault("urls", {})

    for check in checks:
        name = check["name"]
        moved = name in urls and urls[name] != check["url"]
        urls[name] = check["url"]
        if moved or check["bucket"] == PENDING:
            head["reported"].pop(name, None)
            head.pop("done", None)

        if check["bucket"] == FAIL and head["reported"].get(name) != FAIL:
            head["reported"][name] = FAIL
            emit("check-failed", sha=sha, name=name, detail=check["detail"], url=check["url"])

    if checks and all(c["bucket"] != PENDING for c in checks) and not head.get("done"):
        head["done"] = True
        emit("checks-done", sha=sha,
             passed=sorted(c["name"] for c in checks if c["bucket"] == PASS),
             failed=sorted(c["name"] for c in checks if c["bucket"] == FAIL),
             merge_state=pr.get("mergeStateStatus"))
    elif not checks and now - head["first_seen"] >= appear_timeout and not head.get("no_checks"):
        head["no_checks"] = True
        emit("no-checks", sha=sha, waited=int(now - head["first_seen"]))

    auto = pr.get("autoMergeRequest")
    if head.get("done") and auto and pr.get("mergeStateStatus") == "CLEAN" and not pr.get("isInMergeQueue"):
        since = head.setdefault("clean_since", now)
        if now - since >= AUTO_MERGE_GRACE and not head.get("stalled"):
            head["stalled"] = True
            emit("auto-merge-stalled", sha=sha, method=auto.get("mergeMethod"), waited=int(now - since))
    else:
        head.pop("clean_since", None)
        head.pop("stalled", None)

    if pr.get("mergeStateStatus") == "DIRTY" and not head.get("conflict"):
        head["conflict"] = True
        emit("conflict", sha=sha)

    if pr.get("mergeStateStatus") == "BEHIND" and not head.get("behind"):
        head["behind"] = True
        emit("behind", sha=sha)

    for thread in (pr.get("reviewThreads") or {}).get("nodes") or []:
        view = thread_view(thread)
        for comment in view["comments"]:
            if comment["id"] in seen:
                continue
            seen.add(comment["id"])
            if not comment["ours"]:
                emit("comment", kind="thread", thread=view["thread"], path=view["path"], line=view["line"],
                     resolved=view["resolved"], outdated=view["outdated"],
                     **{k: comment[k] for k in ("id", "author", "bot", "body", "url")})

    for review in (pr.get("reviews") or {}).get("nodes") or []:
        if review["id"] in seen:
            continue
        seen.add(review["id"])
        body = review.get("body") or ""
        if MARKER not in body and (body.strip() or review.get("state") == "CHANGES_REQUESTED"):
            emit("review", id=review["id"], state=review.get("state"), body=body, url=review.get("url"),
                 **author_of(review))

    for comment in (pr.get("comments") or {}).get("nodes") or []:
        if comment["id"] in seen:
            continue
        seen.add(comment["id"])
        body = comment.get("body") or ""
        if MARKER not in body:
            emit("comment", kind="conversation", id=comment["id"], body=body, url=comment.get("url"),
                 **author_of(comment))

    state["seen"] = sorted(seen)
    return events


def finished(pr: dict[str, Any], state: dict[str, Any], until: str) -> bool:
    per_pr = state.get("prs", {}).get(str(pr["number"]), {})
    if per_pr.get("merged") or per_pr.get("closed"):
        return True
    if until != "checks":
        return False
    head = per_pr.get("heads", {}).get(pr.get("headRefOid") or "", {})
    return bool(head.get("done") or head.get("no_checks"))


def load_state(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)
    with os.fdopen(fd, "w") as f:
        json.dump(state, f)
    os.replace(tmp, path)


def watch(
    numbers: list[int],
    state_path: Path,
    timeout: float,
    interval: float,
    appear_timeout: float,
    until: str,
    fetch: Callable[[int], dict[str, Any]],
    out: Callable[[dict[str, Any]], None],
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Poll until the exit condition holds. Return the process exit status.

    `until` picks the exit condition:

    - event: exit after the first poll that reports anything. Also exit once every PR merged or closed.
    - checks: exit once every PR's checks finished or never appeared. A closed PR counts as finished.
    - merged: exit once every PR merged or closed. Until then, report events as a stream.
    """
    deadline = clock() + timeout
    failures = 0

    while True:
        state = load_state(state_path)
        events: list[dict[str, Any]] = []
        polled: list[dict[str, Any]] = []
        try:
            for number in numbers:
                pr = fetch(number)
                polled.append(pr)
                events += pr_events(state, pr, clock(), appear_timeout)
            failures = 0
        except GhError as e:
            failures += 1
            if failures >= ERROR_THRESHOLD:
                out({"event": "error", "message": str(e), "consecutive": failures})
                if until == "event":
                    return 2
                failures = 0

        save_state(state_path, state)
        for event in events:
            out(event)

        if until == "event" and events:
            return 0
        if len(polled) == len(numbers) and all(finished(pr, state, until) for pr in polled):
            return 0

        remaining = deadline - clock()
        if remaining <= 0:
            out({"event": "timeout", "prs": numbers, "after": int(timeout)})
            return 124
        sleep(min(interval, remaining))


# -- preflight -------------------------------------------------------------------------------


def checkout_root(start: Path) -> Path:
    """Return the top of the git checkout holding `start`, or `start` outside a checkout.

    Preflight may run from an app directory of a monorepo. File lookups that name a repo-relative
    path, such as `.github/workflows`, must start here and not at the working directory.
    """
    result = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=start, capture_output=True, text=True)
    top = result.stdout.strip()
    return Path(top) if result.returncode == 0 and top else start


def cloud_build_configs(root: Path) -> list[str]:
    """List every Cloud Build config in the checkout, as paths relative to `root`.

    A monorepo keeps one config per app, so the search covers every depth. It reads git's file list,
    which leaves out ignored directories. Outside a checkout only `root` itself is searched.
    """
    pathspec = ":(glob)**/cloudbuild*.y*ml"
    result = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", pathspec],
                            cwd=root, capture_output=True, text=True)
    if result.returncode != 0:
        return sorted(path.name for path in root.glob("cloudbuild*.y*ml"))
    return sorted({rel for rel in result.stdout.split("\0") if rel and (root / rel).is_file()})


def ci_systems(start: Path) -> list[dict[str, Any]]:
    """Name the CI systems the checkout holding `start` configures, and what reading their logs needs.

    A Cloud Build entry also lists each config's path, so a caller can tell a monorepo's apps apart.
    """
    root = checkout_root(start)
    found = []
    workflows = root / ".github" / "workflows"
    if workflows.is_dir() and any(workflows.glob("*.y*ml")):
        found.append({"system": "github-actions", "logs": "gh run view --log-failed", "needs": ["gh"]})
    configs = cloud_build_configs(root)
    if configs:
        found.append({"system": "cloud-build", "logs": "gcloud builds log", "needs": ["gcloud"], "configs": configs})
    others = {
        ".circleci/config.yml": "circleci",
        ".buildkite": "buildkite",
        "Jenkinsfile": "jenkins",
        "azure-pipelines.yml": "azure-pipelines",
        ".travis.yml": "travis",
    }
    for rel, system in others.items():
        if (root / rel).exists():
            found.append({"system": system, "logs": "the check's details URL", "needs": []})
    return found


def protection_from_rules(rules: list[dict[str, Any]]) -> dict[str, Any]:
    checks: set[str] = set()
    approvals = 0
    threads = False
    for rule in rules:
        params = rule.get("parameters") or {}
        if rule.get("type") == "required_status_checks":
            checks |= {c.get("context") for c in params.get("required_status_checks") or [] if c.get("context")}
        elif rule.get("type") == "pull_request":
            approvals = max(approvals, params.get("required_approving_review_count") or 0)
            threads = threads or bool(params.get("required_review_thread_resolution"))
    return {"required_checks": sorted(checks), "required_approvals": approvals, "thread_resolution": threads}


def protection_from_classic(protection: dict[str, Any]) -> dict[str, Any]:
    status = protection.get("required_status_checks") or {}
    checks = set(status.get("contexts") or []) | {c.get("context") for c in status.get("checks") or []}
    reviews = protection.get("required_pull_request_reviews") or {}
    return {
        "required_checks": sorted(c for c in checks if c),
        "required_approvals": reviews.get("required_approving_review_count") or 0,
        "thread_resolution": bool((protection.get("required_conversation_resolution") or {}).get("enabled")),
    }


def merge_protection(*parts: dict[str, Any]) -> dict[str, Any]:
    return {
        "required_checks": sorted({c for p in parts for c in p["required_checks"]}),
        "required_approvals": max([p["required_approvals"] for p in parts] or [0]),
        "thread_resolution": any(p["thread_resolution"] for p in parts),
    }


CLASSIC_PROTECTION, CLASSIC_BRANCH = "protection", "branch"


@dataclass
class ProtectionRead:
    """What one read of a branch's protection found.

    `protection` is the merged result, or None when no part could be read. `unreadable` names each
    part that could not be, so the caller can tell "no protection" from "protection it cannot see".
    `rules` and `classic` are the raw bodies, for callers that read more than the required checks.
    """

    protection: dict[str, Any] | None
    unreadable: list[str]
    rules: list[dict[str, Any]] | None
    classic: dict[str, Any] | None


def read_branch_protection(get: Callable[[list[str]], Any], slug: str, base: str,
                           parts: list[dict[str, Any]], unreadable: list[str]) -> dict[str, Any] | None:
    """Read classic protection from `GET branches/{base}`, which needs no admin rights.

    Adds the parsed protection to `parts` and returns the raw object. A failed read, or a protected
    branch whose body has no protection object, adds to `unreadable`. "None" comes only from a body
    that shows none.
    """
    try:
        body = get(["api", f"repos/{slug}/branches/{base}"])
    except GhError as e:
        unreadable.append(f"branch protection: {e}")
        return None

    if not isinstance(body, dict):
        unreadable.append("branch protection: the branch endpoint did not return an object")
        return None

    protection = body.get("protection")
    if isinstance(protection, dict) and protection.get("enabled") is not False:
        parts.append(protection_from_classic(protection))
        return protection

    if body.get("protected") and not isinstance(protection, dict):
        unreadable.append("branch protection: the branch is protected but its body has no protection object")

    return None


def read_protection(slug: str, base: str, classic_source: str = CLASSIC_PROTECTION,
                    fetch: Callable[[list[str]], Any] | None = None) -> ProtectionRead:
    """Read a branch's rulesets and its classic protection, and merge them.

    `classic_source` picks the classic endpoint. `CLASSIC_PROTECTION` reads `/protection`, which
    needs admin rights, so a 404 may mean "none" or "hidden". It then reads the branch endpoint to
    tell which. `CLASSIC_BRANCH` reads `GET branches/{base}` alone, whose `protection` object needs
    no admin rights. There a 404 means the branch is missing, which is an error, so "none" comes
    only from a body that shows none.

    `fetch` replaces `gh_json` for callers that route their own gh calls.
    """
    get = fetch or gh_json
    parts: list[dict[str, Any]] = []
    unreadable: list[str] = []
    rules: list[dict[str, Any]] | None = None
    classic: dict[str, Any] | None = None

    try:
        rules = get(["api", f"repos/{slug}/rules/branches/{base}"])
        parts.append(protection_from_rules(rules))
    except GhError as e:
        unreadable.append(f"rulesets: {e}")

    if classic_source == CLASSIC_BRANCH:
        classic = read_branch_protection(get, slug, base, parts, unreadable)
    else:
        try:
            classic = get(["api", f"repos/{slug}/branches/{base}/protection"])
            parts.append(protection_from_classic(classic))
        except GhError as e:
            if "404" in str(e) or "Not Found" in str(e):
                # GitHub answers a non-admin with 404, so a 404 cannot be taken as "none".
                # The branch endpoint can say which it is, but it carries no `strict` flag.
                classic = read_branch_protection(get, slug, base, parts, unreadable)
                if classic is not None:
                    unreadable.append("branch protection: strict_required_status_checks is hidden from non-admins")
            else:
                unreadable.append(f"branch protection: {e}")

    return ProtectionRead(merge_protection(*parts) if parts else None, unreadable, rules, classic)


def merge_methods(repo: dict[str, Any], rules: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Narrow the repo's merge-method switches by the rulesets that apply to the base.

    `rules` is None when the rulesets could not be read. The answer then comes from the repo
    switches alone. Classic branch protection cannot restrict merge methods, so it adds nothing.
    """
    allowed = {
        method for method, key in (("MERGE", "mergeCommitAllowed"), ("SQUASH", "squashMergeAllowed"),
                                   ("REBASE", "rebaseMergeAllowed"))
        if repo.get(key)
    }
    queue = None
    for rule in rules or []:
        params = rule.get("parameters") or {}
        kind = rule.get("type")
        if kind == "required_linear_history":
            allowed.discard("MERGE")
        elif kind == "pull_request" and params.get("allowed_merge_methods"):
            allowed &= {str(m).upper() for m in params["allowed_merge_methods"]}
        elif kind == "merge_queue":
            queue = {"merge_method": params.get("merge_method")}
    return {"allowed": sorted(allowed), "merge_queue": queue}


def strict_from_rules(rules: list[dict[str, Any]]) -> bool:
    return any(
        bool((rule.get("parameters") or {}).get("strict_required_status_checks_policy"))
        for rule in rules if rule.get("type") == "required_status_checks"
    )


def strict_from_classic(protection: dict[str, Any]) -> bool:
    return bool((protection.get("required_status_checks") or {}).get("strict"))


def stacking_summary(methods: dict[str, Any], fork: bool = False) -> dict[str, Any]:
    """Report the stacking conditions a script can read. CI and the run's merge method are not among them."""
    reasons = []
    if "MERGE" not in methods["allowed"]:
        reasons.append("merge commits are not allowed on the base")
    if methods["merge_queue"]:
        reasons.append("the base uses a merge queue")
    if fork:
        reasons.append("branches push to a fork, and a PR's base must be a branch of the base repo")
    return {"viable": not reasons, "reasons": reasons}


def lookup_repo(slug: str) -> dict[str, Any]:
    repo = gh_json(["api", f"repos/{slug}"])
    return {"parent": (repo.get("parent") or {}).get("full_name"),
            "can_push": bool((repo.get("permissions") or {}).get("push"))}


COMMENT = re.compile(r"\s+#.*$")
UNQUOTE = re.compile(r"""^['"]|['"]$""")
GLOB_CHARS = set("*?[]!{}")


def _branch_values(block: list[str], index: int, indent: int) -> list[str]:
    rest = block[index].split(":", 1)[1].strip()
    if rest.startswith("["):
        items = rest.strip("[]").split(",")
    elif rest:
        items = [rest]
    else:
        items = []
        for line in block[index + 1:]:
            if len(line) - len(line.lstrip()) <= indent or not line.lstrip().startswith("-"):
                break
            items.append(line.lstrip()[1:].strip())
    return [UNQUOTE.sub("", item.strip()) for item in items if item.strip()]


def workflow_pr_bases(text: str) -> str | None:
    """Say whether a workflow builds PRs against any base: yes, no, or unknown.

    Return None when the workflow has no `pull_request` trigger. This reads lines, not YAML.
    It decides only the plain shapes. Anything else is unknown.
    """
    lines = [COMMENT.sub("", line).rstrip() for line in text.splitlines()]
    lines = [line for line in lines if line.strip()]
    for i, line in enumerate(lines):
        key = re.match(r"^(\s*)pull_request\s*:\s*(.*)$", line)
        if not key and (re.match(r"^\s*-\s*pull_request\s*$", line) or re.match(r"^on\s*:.*\bpull_request\b", line)):
            return "unknown" if "branches" in line else "yes"
        if not key:
            continue

        indent, rest = len(key.group(1)), key.group(2)
        if rest:
            return "unknown" if "branches" in rest else "yes"

        block = []
        for follow in lines[i + 1:]:
            if len(follow) - len(follow.lstrip()) <= indent:
                break
            block.append(follow)
        for j, entry in enumerate(block):
            name = entry.strip()
            if name.startswith("branches-ignore"):
                return "unknown"
            if name.startswith("branches"):
                values = _branch_values(block, j, len(entry) - len(entry.lstrip()))
                if values and not any(GLOB_CHARS & set(v) for v in values):
                    return "no"
                return "unknown"
        return "yes"
    return None


def ci_other_bases(start: Path, systems: list[dict[str, Any]],
                   cloud_build: dict[str, str] | None = None) -> dict[str, str]:
    """Say whether CI builds PRs whose base is not the mainline.

    Only GitHub Actions triggers live in the checkout holding `start`. Cloud Build triggers live in
    the cloud, so the caller resolves them and passes the verdict in `cloud_build`. Every other
    system, and Cloud Build without a verdict, answers unknown.
    """
    root = checkout_root(start)
    verdicts: list[tuple[str, str]] = []
    for system in systems:
        if system["system"] == "cloud-build" and cloud_build:
            verdicts.append((cloud_build["answer"], cloud_build["reason"]))
        elif system["system"] != "github-actions":
            verdicts.append(("unknown", f"{system['system']} triggers are configured outside the checkout"))
    for path in sorted((root / ".github" / "workflows").glob("*.y*ml")):
        try:
            verdict = workflow_pr_bases(path.read_text())
        except OSError:
            verdict = "unknown"
        if verdict:
            verdicts.append((verdict, f"{path.name}: {verdict}"))

    if not systems:
        return {"answer": "unknown", "reason": "no CI system found in the checkout"}
    for answer, reason in verdicts:
        if answer == "unknown":
            return {"answer": "unknown", "reason": reason}
    answers = {answer for answer, _ in verdicts}
    if answers == {"yes", "no"}:
        # The required check may come from the filtered workflow. Nothing here maps checks to workflows.
        no = next(r for a, r in verdicts if a == "no")
        return {"answer": "unknown", "reason": f"workflows disagree; {no} filters its branches"}
    if answers == {"yes"}:
        return {"answer": "yes", "reason": next(r for a, r in verdicts if a == "yes")}
    if verdicts:
        return {"answer": "no", "reason": verdicts[0][1] + " (branch filter excludes other bases)"}
    return {"answer": "no", "reason": "no workflow runs on pull_request"}


class GcloudError(Exception):
    pass


def gcloud(args: list[str]) -> str:
    try:
        result = subprocess.run(["gcloud", *args], capture_output=True, text=True)
    except FileNotFoundError as e:
        raise GcloudError("gcloud is not installed") from e
    if result.returncode != 0:
        raise GcloudError(result.stderr.strip() or f"gcloud {' '.join(args)} exited {result.returncode}")
    return result.stdout


CLOUD_BUILD_APPS = {"google-cloud-build", "google-cloud-developer-connect"}
BUILD_URL = re.compile(r"/cloud-build/builds(?:;region=([\w-]+))?/([\w-]+)")
TRIGGER_URL = re.compile(r"/cloud-build/triggers(?:;region=([\w-]+))?/edit/([\w-]+)")
PR_CONFIG_KEYS = ("developerConnectEventConfig", "github", "repositoryEventConfig")
DEFAULT_BRANCH_PREFIX = "agent/"
BRANCHES_FILE = "~/.config/coding_agent_standards/branches.json"
BRANCH_SEPARATORS = "/._-"
BLOCKING_RULES = ("creation", "update")
BYPASSING = ("always", "exempt")


def branch_name(prefix: str, *parts: str) -> str:
    """Name an agent-owned branch: the prefix, then the parts joined by the prefix's last character.

    The prefix ends with its separator, so `agent/` names `agent/<topic>/<batch>` and `me.agent.`
    names `me.agent.<topic>.<batch>`. A part may hold neither a slash nor the separator, so a repo
    that rejects slashes never gets one back from a topic or batch name.
    """
    if not prefix or prefix[-1] not in BRANCH_SEPARATORS:
        raise ValueError(f"branch prefix {prefix!r} must end with a separator, one of {BRANCH_SEPARATORS!r}")
    separator = prefix[-1]
    for part in parts:
        if not part or "/" in part or separator in part:
            raise ValueError(f"branch name part {part!r} must be non-empty, with no '/' or {separator!r}")

    name = prefix + separator.join(parts)
    if subprocess.run(["git", "check-ref-format", "--branch", name], capture_output=True).returncode != 0:
        raise ValueError(f"{name!r} is not a valid branch name")
    return name


def base_repo_key(slug: str, cwd: Path | None) -> str:
    """Key the base repo as its remote's host/path. Without a checkout, the repo is on github.com."""
    if cwd is not None:
        urls, _, _ = git_remotes(cwd)
        for url in urls.values():
            if (remote_slug(url) or "").lower() == slug.lower():
                key = repo_key(url)
                if key:
                    return key
    return f"github.com/{slug}"


def configured_branch_prefix(key: str) -> str | None:
    """Read the prefix saved for `key` in branches.json, shaped {"repos": {key: {"prefix": ...}}}.

    Keys match case-insensitively. A file that is missing, or names no prefix for the repo, gives
    None. A file that cannot be parsed raises ValueError.
    """
    path = Path(BRANCHES_FILE).expanduser()
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"{BRANCHES_FILE} cannot be read: {e}") from e

    for saved, settings in ((data.get("repos") if isinstance(data, dict) else None) or {}).items():
        if saved.lower() == key.lower() and isinstance(settings, dict) and settings.get("prefix") is not None:
            prefix = settings["prefix"]
            if not isinstance(prefix, str):
                raise ValueError(f"{BRANCHES_FILE}: the prefix for {saved} is not a string")
            return prefix
    return None


def branch_blockers(slug: str, branch: str) -> list[dict[str, Any]]:
    """Return the rulesets that stop the viewer creating or updating `branch`.

    A ruleset whose bypass setting cannot be read counts as blocking, with `bypass` None.
    """
    rules = gh_json(["api", f"repos/{slug}/rules/branches/{urllib.parse.quote(branch, safe='')}"]) or []
    found: dict[int, list[str]] = {}
    for rule in rules:
        if rule.get("type") in BLOCKING_RULES:
            found.setdefault(rule["ruleset_id"], []).append(rule["type"])

    blockers = []
    for ruleset_id, types in found.items():
        try:
            ruleset = gh_json(["api", f"repos/{slug}/rulesets/{ruleset_id}"])
        except GhError:
            ruleset = {}
        bypass = ruleset.get("current_user_can_bypass")
        if bypass not in BYPASSING:
            blockers.append({"ruleset_id": ruleset_id, "name": ruleset.get("name"), "rules": sorted(types),
                             "bypass": bypass})
    return blockers


def branch_report(slug: str, cwd: Path | None, override: str | None) -> tuple[dict[str, Any], list[str]]:
    """Settle the agent-owned branch prefix, and check a sample batch branch against the rulesets."""
    key = base_repo_key(slug, cwd)
    where = f'`repos["{key}"].prefix` in {BRANCHES_FILE}'
    try:
        configured = override or configured_branch_prefix(key)
    except ValueError as e:
        return ({"prefix": None, "source": "config", "key": key, "sample": None, "blocked_by": []},
                [f"{e}. Fix the file, then rerun preflight."])

    prefix = configured or DEFAULT_BRANCH_PREFIX
    report: dict[str, Any] = {"prefix": prefix, "source": ("flag" if override else "config" if configured
                                                            else "default"), "key": key}
    try:
        report["sample"] = branch_name(prefix, "topic", "batch")
    except ValueError as e:
        report["sample"] = None
        report["blocked_by"] = []
        return report, [f"{e}. Set {where} to one that does."]

    try:
        report["blocked_by"] = branch_blockers(slug, report["sample"])
    except GhError as e:
        report["blocked_by"] = []
        report["unreadable"] = f"rulesets for {report['sample']}: {e}"
        return report, []

    needs = [f"ruleset {b['name'] or b['ruleset_id']} rejects {' and '.join(b['rules'])} of {report['sample']}, "
             f"and the viewer cannot bypass it. Set {where} to a prefix it allows, then rerun preflight."
             for b in report["blocked_by"]]
    return report, needs


def parse_cloud_build_url(url: str) -> dict[str, str | None] | None:
    """Pull the kind, ID, region, and project number out of a Cloud Build details URL."""
    project = re.search(r"[?&]project=([\w-]+)", url or "")
    for kind, pattern in (("build", BUILD_URL), ("trigger", TRIGGER_URL)):
        match = pattern.search(url or "")
        if match and project:
            return {"kind": kind, "region": match.group(1), "id": match.group(2), "project": project.group(1)}
    return None


def recent_cloud_build_checks(slug: str, base: str, required: list[str]) -> list[dict[str, Any]]:
    """Return the Cloud Build check runs of the newest merged PR into `base` that has any."""
    merged = gh_json(["pr", "list", "--base", base, "--state", "merged", "--limit", "5",
                      "--json", "number,headRefOid"])
    for pr in merged:
        data = gh_json(["api", f"repos/{slug}/commits/{pr['headRefOid']}/check-runs?per_page=100"])
        runs = [
            run for run in data.get("check_runs") or []
            if (run.get("app") or {}).get("slug") in CLOUD_BUILD_APPS and (not required or run.get("name") in required)
        ]
        if runs:
            return runs
    return []


def trigger_pr_branch(trigger: dict[str, Any]) -> str | None:
    """Return the trigger's pull request branch regex, or None when it does not build PRs."""
    for key in PR_CONFIG_KEYS:
        pull_request = (trigger.get(key) or {}).get("pullRequest")
        if pull_request:
            return pull_request.get("branch") or ""
    return None


def cloud_build_verdict(slug: str, base: str, required: list[str], branch: str) -> dict[str, str]:
    """Say whether the Cloud Build triggers behind the base's recent checks build PRs for any base.

    The triggers are found through the check runs of a recent merged PR. Each trigger's pull request
    branch regex is tried against `branch`, a sample batch branch name. Cloud Build uses RE2. A
    pattern Python cannot compile answers unknown.
    """
    try:
        runs = recent_cloud_build_checks(slug, base, required)
    except GhError as e:
        return {"answer": "unknown", "reason": f"cloud-build: reading recent check runs failed: {e}"}
    if not runs:
        return {"answer": "unknown", "reason": f"cloud-build: no Cloud Build check runs on recent merged PRs into {base}"}

    projects: dict[str, str] = {}
    triggers: dict[tuple[str, str | None, str], dict[str, Any]] = {}
    try:
        for run in runs:
            target = parse_cloud_build_url(run.get("details_url") or "")
            if not target:
                raise GcloudError(f"check {run.get('name')} has no Cloud Build details URL")
            number, region = target["project"], target["region"]
            if number not in projects:
                projects[number] = gcloud(["projects", "describe", number, "--format=value(projectId)"]).strip()
            project = projects[number]
            region_args = ["--region", region] if region else []

            trigger_id = target["id"]
            if target["kind"] == "build":
                trigger_id = gcloud(["builds", "describe", target["id"], "--project", project, *region_args,
                                     "--format=value(buildTriggerId)"]).strip()
                if not trigger_id:
                    raise GcloudError(f"build {target['id']} was not started by a trigger")
            key = (project, region, trigger_id)
            if key not in triggers:
                triggers[key] = json.loads(gcloud(["builds", "triggers", "describe", trigger_id, "--project",
                                                   project, *region_args, "--format=json"]))
    except (GcloudError, ValueError) as e:
        return {"answer": "unknown", "reason": f"cloud-build: trigger lookup failed: {e}"}

    for (project, _region, trigger_id), trigger in triggers.items():
        name = trigger.get("name") or trigger_id
        pattern = trigger_pr_branch(trigger)
        if pattern is None:
            return {"answer": "no", "reason": f"cloud-build trigger {name} in {project} does not build pull requests"}
        try:
            matches = re.search(pattern, branch)
        except re.error as e:
            return {"answer": "unknown", "reason": f"cloud-build trigger {name}: branch pattern {pattern!r}: {e}"}
        if not matches:
            return {"answer": "no", "reason": f"cloud-build trigger {name} in {project} only builds PRs "
                                              f"whose base matches {pattern!r}"}
    return {"answer": "yes", "reason": f"cloud-build: {len(triggers)} trigger(s) build PRs for any base"}


def gcloud_status() -> str:
    try:
        result = subprocess.run(["gcloud", "auth", "list", "--filter=status:ACTIVE", "--format=value(account)"],
                                capture_output=True, text=True)
    except FileNotFoundError:
        return "missing"
    if result.returncode != 0:
        return "error: " + (result.stderr.strip().splitlines() or ["unknown"])[-1]
    if not result.stdout.strip():
        return "unauthenticated"

    # A listed account says nothing about its credentials. gcloud lists an account whose refresh token has
    # expired, and other commands answer from a cached access token until that expires too. Only a forced
    # refresh shows whether the credentials will last the run.
    #
    # The format keeps the access token out of the output. Without a terminal on stdin, a reauthentication
    # prompt fails instead of waiting.
    refresh = subprocess.run(["gcloud", "config", "config-helper", "--force-auth-refresh",
                              "--format=value(credential.token_expiry)"],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if refresh.returncode == 0:
        return "ok"

    lines = refresh.stderr.strip().splitlines() or ["unknown"]
    errors = [line for line in lines if line.startswith("ERROR:")]
    return "error: " + re.sub(r"^ERROR: (\(gcloud[\w.-]*\) )?", "", (errors or lines[-1:])[0])


def git_change(cwd: Path, *args: str) -> str | None:
    """Run a git command that changes the checkout. Returns its error, or None when it worked."""
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if result.returncode == 0:
        return None
    return result.stderr.strip() or f"git {' '.join(args)} exited {result.returncode}"


def fork_facts(urls: dict[str, str], resolved: str | None, push_default: str | None, repo: dict[str, Any],
               lookup: Callable[[str], dict[str, Any]]) -> dict[str, Any] | None:
    """Find the fork and parent a PR target chooses between, or None when no fork is involved.

    gh's repo is the parent when another remote is a fork of it. Otherwise gh's repo is the fork when
    gh says it has a parent. A remote that cannot be read, or several forks with no way to pick one,
    give None here. `resolve_remotes` reports those as needs.
    """
    slug = repo["nameWithOwner"]
    slugs = {name: remote_slug(url) for name, url in urls.items()}
    holders = sorted(name for name, s in slugs.items() if s and s.lower() == slug.lower())

    forks = {}
    for name in sorted(urls):
        if name in holders or not slugs[name]:
            continue
        try:
            info = lookup(slugs[name])
        except GhError:
            return None
        if (info.get("parent") or "").lower() == slug.lower():
            forks[name] = slugs[name]

    if forks:
        if push_default in forks:
            fork_remote = push_default
        elif len(forks) == 1:
            fork_remote = next(iter(forks))
        elif "origin" in forks:
            fork_remote = "origin"
        else:
            return None
        fork, parent = forks[fork_remote], slug
    elif (repo.get("parent") or {}).get("nameWithOwner") and holders:
        fork_remote = pick_mainline(holders, resolved)
        fork, parent = slug, repo["parent"]["nameWithOwner"]
    else:
        return None

    chosen = (slugs.get(resolved) or "").lower() if resolved else ""
    explicit = "fork" if chosen == fork.lower() else "parent" if chosen == parent.lower() else None
    return {"fork": fork, "parent": parent, "fork_remote": fork_remote, "explicit": explicit,
            "key": repo_key(urls[fork_remote]) or f"github.com/{fork}"}


def settle_pr_target(cwd: Path, repo: dict[str, Any], lookup: Callable[[str], dict[str, Any]],
                     read_only: bool = False) -> tuple[dict[str, Any] | None, str | None, list[str]]:
    """Choose the repo a fork checkout's PRs land in, and make the checkout's gh default agree.

    Returns the `pr_target` report, the settled repo's slug or None when it stays unsettled, and
    the needs. The changes are local and reversible: an `upstream` remote and gh's default repo.
    With `read_only`, nothing changes. Each change goes in the needs, and the settled repo is still
    returned so the caller reads the right repo's protection.
    """
    urls, resolved, push_default = git_remotes(cwd)
    facts = fork_facts(urls, resolved, push_default, repo, lookup)
    if facts is None:
        return None, repo["nameWithOwner"], []

    fork, parent, key = facts["fork"], facts["parent"], facts["key"]
    report = {**facts, "saved": None, "target": None, "file": PR_TARGETS_FILE, "changed": []}
    try:
        report["saved"] = saved_pr_target(key)
    except ValueError as e:
        return report, None, [f"{e}. Fix the file, then rerun preflight."]
    target, need = decide_pr_target(fork, parent, key, report["saved"], facts["explicit"])
    if target is None:
        return report, None, [need or ""]
    report["target"] = target

    slugs = {name: remote_slug(url) for name, url in urls.items()}
    want = fork if target == "fork" else parent
    holders = sorted(name for name, s in slugs.items() if s and s.lower() == want.lower())
    if not holders:
        url = sibling_url(urls[facts["fork_remote"]], parent)
        if "upstream" in urls:
            return report, None, [f"PRs land in {parent}, which no remote here holds, and remote upstream points at "
                                  f"{slugs['upstream'] or urls['upstream']}. Add a remote for {parent} under another "
                                  f"name, fetch it, then rerun preflight."]
        if url is None:
            return report, None, [f"PRs land in {parent}, which no remote here holds, and its URL cannot be "
                                  f"derived from {urls[facts['fork_remote']]}. Add a remote for it, then rerun."]
        if read_only:
            return report, want, []
        error = git_change(cwd, "remote", "add", "upstream", url)
        if error:
            return report, None, [f"adding remote upstream for {parent} failed: {error}"]
        report["changed"].append(f"git remote add upstream {url}")
        error = git_change(cwd, "fetch", "upstream")
        if error:
            return report, None, [f"remote upstream for {parent} was added, but `git fetch upstream` failed: {error}. "
                                  f"Fix access to {url}, then rerun preflight."]
        report["changed"].append("git fetch upstream")
        urls["upstream"] = url
        holders = ["upstream"]

    if facts["explicit"] != target:
        name = pick_mainline(holders, resolved)
        default = repo_key(urls[name]) or want
        if read_only:
            return report, want, [f"gh's default repo is not {want}. Run `gh repo set-default {default}`, "
                                  f"then rerun preflight without --read-only."]
        try:
            gh(["repo", "set-default", default])
        except GhError as e:
            return report, None, [f"`gh repo set-default {default}` failed: {e}"]
        report["changed"].append(f"gh repo set-default {default}")
    return report, want, []


def preflight(base: str | None, repo_override: str | None = None,
              branch_prefix: str | None = None, read_only: bool = False) -> dict[str, Any]:
    report: dict[str, Any] = {"needs": []}
    try:
        gh(["auth", "status"])
        report["gh"] = "ok"
    except GhError as e:
        report["gh"] = f"error: {e}"
        report["needs"].append("gh cannot authenticate. Run it outside the sandbox, or run `gh auth login`.")
        return report

    owner, name = repo_slug(repo_override)
    repo = graphql(REPO_QUERY, owner=owner, name=name)["repository"]

    seen: dict[str, dict[str, Any]] = {}

    def lookup(remote: str) -> dict[str, Any]:
        if remote not in seen:
            seen[remote] = lookup_repo(remote)
        return seen[remote]

    settled: str | None = repo["nameWithOwner"]
    report["pr_target"] = None
    if not repo_override:
        report["pr_target"], settled, target_needs = settle_pr_target(Path.cwd(), repo, lookup, read_only)
        report["needs"] += target_needs
        if settled and settled.lower() != repo["nameWithOwner"].lower():
            owner, name = settled.split("/")
            repo = graphql(REPO_QUERY, owner=owner, name=name)["repository"]

    base = base or repo["defaultBranchRef"]["name"]
    report["repo"] = {k: v for k, v in repo.items() if k != "defaultBranchRef"}
    report["base"] = base
    if repo.get("viewerPermission") not in ("WRITE", "MAINTAIN", "ADMIN"):
        report["needs"].append(f"viewer permission is {repo.get('viewerPermission')}; merging a PR, and pushing a branch to it, need WRITE.")
    if not repo.get("autoMergeAllowed"):
        report["needs"].append("auto-merge is off for this repo; the loop must merge with `gh pr merge` once green.")

    slug = repo["nameWithOwner"]
    read = read_protection(slug, base)
    rules, classic, unknown = read.rules, read.classic, read.unreadable
    report["protection"] = read.protection
    report["protection_unreadable"] = unknown

    report["merge_methods"] = merge_methods(repo, rules)
    report["branches"], branch_needs = branch_report(slug, None if repo_override else Path.cwd(), branch_prefix)
    report["needs"] += branch_needs
    strict = strict_from_rules(rules or []) or strict_from_classic(classic or {})
    report["strict_up_to_date"] = strict or (None if unknown else False)

    if repo_override:
        report["remotes"] = None
        report["stacking"] = stacking_summary(report["merge_methods"])
        report["ci"] = []
        report["ci_builds_other_bases"] = {"answer": "unknown",
                                           "reason": "--repo names a repository without a checkout to read"}
        return report

    urls, resolved, push_default = git_remotes(Path.cwd())
    remotes = resolve_remotes(urls, slug, resolved, push_default, lookup)
    report["needs"] += remotes.pop("needs")
    if settled is None:
        # Until the user picks a PR target, every fact above may belong to the wrong repo, so the
        # remotes stay unsettled. A guess would plan against the wrong mainline and protection.
        remotes.update(mainline=None, push=None, push_repo=None, fork=False, head_prefix="")

    report["remotes"] = remotes
    report["stacking"] = stacking_summary(report["merge_methods"], fork=remotes["fork"])
    if remotes["mainline"] is None:
        report["stacking"] = {"viable": False,
                              "reasons": report["stacking"]["reasons"] + ["the base repo is not settled; see needs"]}

    report["repo_root"] = str(checkout_root(Path.cwd()))
    report["ci"] = ci_systems(Path.cwd())
    cloud_build = None
    if any("gcloud" in system["needs"] for system in report["ci"]):
        report["gcloud"] = gcloud_status()
        if report["gcloud"] != "ok":
            report["needs"].append(f"Cloud Build logs need gcloud, which is {report['gcloud']}. "
                                   "Run `gcloud auth login` before the loop starts.")
            cloud_build = {"answer": "unknown",
                           "reason": f"cloud-build triggers cannot be read: gcloud is {report['gcloud']}"}
        else:
            required = (report["protection"] or {}).get("required_checks") or []
            sample = report["branches"]["sample"] or branch_name(DEFAULT_BRANCH_PREFIX, "topic", "batch")
            cloud_build = cloud_build_verdict(slug, base, required, sample)
    report["ci_builds_other_bases"] = ci_other_bases(Path.cwd(), report["ci"], cloud_build)
    return report


# -- thread actions --------------------------------------------------------------------------


def marked(body: str) -> str:
    return body if MARKER in body else f"{body.rstrip()}\n\n{MARKER}"


def never_started(slug: str, job_id: str | None, conclusion: str | None) -> dict[str, str]:
    """Say whether GitHub cancelled this job because no runner took it.

    A job that a newer push cancelled in the queue has no runner and no steps either, so only the
    annotation tells the two apart. The annotation is not enough alone, since a job's own steps can
    write one with any text.
    """
    if conclusion != "CANCELLED":
        return {"never_started": "no"}
    if job_id is None:
        return {"never_started": "unknown", "never_started_error": "the check's URL names no job"}

    try:
        job = gh_json(["api", f"repos/{slug}/actions/jobs/{job_id}"])
        if job.get("runner_name") or job.get("steps"):
            return {"never_started": "no"}
        annotations = gh_json(["api", f"repos/{slug}/check-runs/{job_id}/annotations?per_page=100"])
    except (GhError, ValueError) as e:
        return {"never_started": "unknown", "never_started_error": str(e)}

    found = any((a.get("message") or "").startswith(NOT_ACQUIRED) for a in annotations)
    return {"never_started": "yes" if found else "no"}


def failures_of(pr: dict[str, Any]) -> list[dict[str, Any]]:
    checks, _ = checks_of(pr)
    result = []
    for check in checks:
        if check["bucket"] != FAIL:
            continue
        url = check["url"] or ""
        entry = {**check, "system": "other"}
        actions = re.search(r"/([^/]+/[^/]+)/actions/runs/(\d+)(?:/job/(\d+))?", url)
        if actions:
            slug, run, job = actions.groups()
            entry.update(system="github-actions", run=run, job=job, **never_started(slug, job, check["detail"]))
        elif "cloud-build" in url or "cloudbuild" in url:
            build = re.search(r"/builds(?:;region=[^/]+)?/([0-9a-f-]{36})", url)
            region = re.search(r"region=([a-z0-9-]+)", url)
            entry.update(system="cloud-build", build=build.group(1) if build else None,
                         region=region.group(1) if region else None)
        result.append(entry)
    return result


# -- actions runs ----------------------------------------------------------------------------


class Ambiguous(Exception):
    def __init__(self, available: list[str]):
        super().__init__("the commit has runs from several workflows; pass --workflow")
        self.available = available


def workflow_paths(workflows: list[dict[str, Any]], workflow: str) -> set[str]:
    """Return the paths of the workflows named by display name, file name, or file name without the extension.

    A run's own `name` is its run name, which `run-name:` can set per run, so runs are matched to a
    workflow by path instead.
    """
    paths = set()
    for w in workflows:
        filename = (w.get("path") or "").rsplit("/", 1)[-1]
        if workflow in (w.get("name"), filename, re.sub(r"\.ya?ml$", "", filename)):
            paths.add(w.get("path") or "")
    return paths


def pick_run(runs: list[dict[str, Any]], paths: set[str] | None) -> dict[str, Any] | None:
    """Return the newest run of the workflow at one of `paths`, or None when none has started yet.

    One commit can start the same workflow more than once, such as on push and on pull_request.
    The newest run wins. Without `paths`, runs from more than one workflow are ambiguous.
    """
    if paths is not None:
        runs = [r for r in runs if r.get("path") in paths]
    elif len({r.get("path") for r in runs}) > 1:
        raise Ambiguous(sorted({r.get("path") or "" for r in runs}))
    return max(runs, key=lambda r: r["id"]) if runs else None


def fetch_jobs(owner: str, name: str, run_id: int) -> list[dict[str, Any]]:
    """Return every job in the run's latest attempt. `filter=latest` drops the jobs a rerun replaced."""
    jobs: list[dict[str, Any]] = []
    page = 1
    while True:
        data = gh_json(["api", f"repos/{owner}/{name}/actions/runs/{run_id}/jobs?filter=latest&per_page=100&page={page}"])
        batch = data.get("jobs") or []
        jobs += batch
        if not batch or len(jobs) >= data.get("total_count", 0):
            return jobs
        page += 1


def cancel_run(owner: str, name: str, run_id: int) -> bool:
    """Cancel the run. Return False when it already finished, which GitHub answers with HTTP 409."""
    try:
        gh(["api", "-X", "POST", f"repos/{owner}/{name}/actions/runs/{run_id}/cancel"])
    except GhError as e:
        if "HTTP 409" in str(e):
            return False
        raise
    return True


def job_progress(run: dict[str, Any], jobs: list[dict[str, Any]], job_name: str,
                 step_name: str | None) -> dict[str, Any] | None:
    """Return the event that ends the wait, or None to keep polling.

    Names match exactly, so a matrix job is named in full, as in `build (ubuntu-latest)`. A job or
    step that is missing is reported only once the run or job that would hold it has ended. Until
    then it may simply not have started.
    """
    matches = [j for j in jobs if j.get("name") == job_name]
    if not matches:
        if run.get("status") == "completed":
            return {"event": "not-found", "kind": "job", "name": job_name,
                    "available": sorted(j.get("name") or "" for j in jobs)}
        return None

    job = matches[0]
    job_done = job.get("status") == "completed"
    done = {"run": run["id"], "run_status": run.get("status"), "job": job_name, "job_id": job["id"],
            "job_status": job.get("status"), "job_conclusion": job.get("conclusion"), "url": job.get("html_url"),
            "log_command": f"gh run view {run['id']} --job {job['id']} --log"}
    if step_name is None:
        return {"event": "job-done", **done} if job_done else None

    steps = [s for s in job.get("steps") or [] if s.get("name") == step_name]
    if not steps:
        if job_done:
            return {"event": "not-found", "kind": "step", "name": step_name,
                    "available": [s.get("name") or "" for s in job.get("steps") or []]}
        return None

    step = steps[0]
    if step.get("status") != "completed" and not job_done:
        return None
    return {"event": "step-done", **done, "step": step_name, "step_conclusion": step.get("conclusion")}


def wait_job(
    poll: Callable[[], tuple[dict[str, Any] | None, list[dict[str, Any]]]],
    job_name: str,
    step_name: str | None,
    cancel: bool,
    timeout: float,
    interval: float,
    do_cancel: Callable[[int], bool],
    out: Callable[[dict[str, Any]], None],
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Poll one Actions run until a job, or one step in it, finishes. Return the process exit status.

    `poll` returns the run, or None while it has not started, and the run's jobs. Exits 0 when the
    target finished, 1 when it does not exist, 2 on repeated errors or a failed cancel, and 124 on
    timeout.

    GitHub serves a job's log only once the job ends. To read an early step's log without waiting
    out the rest of a long job, pass `cancel`. It cancels the whole run once the target finishes,
    unless the run already ended. The finished job then serves its log, and `log_command` reads it.
    """
    deadline = clock() + timeout
    failures = 0
    announced = False

    while True:
        result = None
        try:
            run, jobs = poll()
            failures = 0
            if run is not None:
                if not announced:
                    announced = True
                    out({"event": "run-found", "run": run["id"], "workflow": run.get("path"), "run_name": run.get("name"),
                         "url": run.get("html_url")})
                result = job_progress(run, jobs, job_name, step_name)
        except Ambiguous as e:
            out({"event": "not-found", "kind": "workflow", "message": str(e), "available": e.available})
            return 1
        except GhError as e:
            failures += 1
            if failures >= ERROR_THRESHOLD:
                out({"event": "error", "message": str(e), "consecutive": failures})
                return 2

        if result is not None:
            if result["event"] == "not-found":
                out(result)
                return 1

            result["cancelled"] = False
            if cancel and result["run_status"] != "completed":
                try:
                    result["cancelled"] = do_cancel(result["run"])
                except GhError as e:
                    result["cancel_error"] = str(e)
                    out(result)
                    return 2
            out(result)
            return 0

        remaining = deadline - clock()
        if remaining <= 0:
            out({"event": "timeout", "after": int(timeout)})
            return 124
        sleep(min(interval, remaining))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pr_watch.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", metavar="OWNER/NAME",
                        help="work on this repository instead of the checkout's; goes before the subcommand")
    sub =parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("preflight", help="report gh access, merge settings, protection, stacking facts, and CI log needs")
    p.add_argument("--base", help="branch the PRs target; defaults to the repo's default branch")
    p.add_argument("--branch-prefix", help="prefix for agent-owned branches, ending in its separator; "
                                           "defaults to the repo's entry in branches.json, else agent/")
    p.add_argument("--read-only", action="store_true",
                   help="change nothing in the checkout: no upstream remote, no fetch, no gh repo set-default; "
                        "report each skipped change in needs")

    p = sub.add_parser("snapshot", help="print one PR's state, checks, and unresolved thread count")
    p.add_argument("--pr", type=int, required=True)

    p = sub.add_parser("watch", help="poll PRs and print one JSON line per new event")
    p.add_argument("--pr", type=int, action="append", required=True, help="repeat to watch several PRs")
    p.add_argument("--state", type=Path, required=True, help="file recording what was already reported")
    p.add_argument("--timeout", type=float, required=True, help="seconds before printing a timeout event")
    p.add_argument("--interval", type=float, default=60, help="seconds between polls (default 60)")
    p.add_argument("--appear-timeout", type=float, default=600,
                   help="seconds to wait for a head commit's first check before reporting no-checks (default 600)")
    p.add_argument("--until", choices=("event", "checks", "merged"), default="event",
                   help="event: exit on the first event; checks: exit when checks finish; "
                        "merged: stream events until every PR merges or closes (default event)")

    p = sub.add_parser("threads", help="print a PR's unresolved review threads")
    p.add_argument("--pr", type=int, required=True)

    p = sub.add_parser("failures", help="print a PR's failing checks, with run or build IDs for log lookup")
    p.add_argument("--pr", type=int, required=True)

    p = sub.add_parser("reply", help="reply to a review thread; the body gets the loop's marker")
    p.add_argument("--thread", required=True)
    p.add_argument("--body-file", type=Path, required=True)

    p = sub.add_parser("comment", help="post a conversation comment; the body gets the loop's marker")
    p.add_argument("--pr", type=int, required=True)
    p.add_argument("--body-file", type=Path, required=True)

    p = sub.add_parser("resolve", help="resolve a review thread")
    p.add_argument("--thread", required=True)

    p = sub.add_parser("wait-job", help="wait for an Actions job, or one step in it, to finish; optionally cancel the run")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--run", type=int, help="the run's ID")
    target.add_argument("--sha", help="find the run by its head commit, waiting for it to start")
    p.add_argument("--workflow", help="with --sha: the workflow's file name, as in ci.yml or ci, or its name; "
                        "needed when the commit runs several")
    p.add_argument("--job", required=True, help="the job's full name, as in 'build (ubuntu-latest)' for a matrix job")
    p.add_argument("--step", help="a step's name; without it, wait for the whole job")
    p.add_argument("--cancel", action="store_true", help="cancel the run once the target finishes, so the job's log is served")
    p.add_argument("--timeout", type=float, required=True, help="seconds before printing a timeout event")
    p.add_argument("--interval", type=float, default=30, help="seconds between polls (default 30)")

    args = parser.parse_args(argv[1:])
    if args.command == "wait-job" and args.workflow and not args.sha:
        parser.error("--workflow goes with --sha")

    def emit(obj: Any) -> None:
        print(json.dumps(obj), flush=True)

    try:
        if args.command == "preflight":
            emit(preflight(args.base, args.repo, args.branch_prefix, args.read_only))
        elif args.command in ("snapshot", "threads", "failures"):
            pr = fetch_pr(*repo_slug(args.repo), args.pr)
            if args.command == "snapshot":
                emit(summarize(pr))
            elif args.command == "threads":
                emit([thread_view(t) for t in pr["reviewThreads"]["nodes"] if not t["isResolved"]])
            else:
                emit(failures_of(pr))
        elif args.command == "watch":
            owner, name = repo_slug(args.repo)
            return watch(args.pr, args.state, args.timeout, args.interval, args.appear_timeout, args.until,
                         lambda n: fetch_pr(owner, name, n), emit)
        elif args.command == "reply":
            data = graphql(REPLY_MUTATION, thread=args.thread, body=marked(args.body_file.read_text()))
            emit(data["addPullRequestReviewThreadReply"]["comment"])
        elif args.command == "comment":
            target = ["-R", "/".join(repo_slug(args.repo))] if args.repo else []
            url = gh(["pr", "comment", str(args.pr), *target, "--body", marked(args.body_file.read_text())]).strip()
            emit({"url": url})
        elif args.command == "resolve":
            emit(graphql(RESOLVE_MUTATION, thread=args.thread)["resolveReviewThread"]["thread"])
        elif args.command == "wait-job":
            owner, name = repo_slug(args.repo)
            paths = None
            if args.workflow:
                workflows = gh_json(["api", f"repos/{owner}/{name}/actions/workflows?per_page=100"]).get("workflows") or []
                paths = workflow_paths(workflows, args.workflow)
                if not paths:
                    emit({"event": "not-found", "kind": "workflow", "name": args.workflow,
                          "available": sorted(w.get("name") or "" for w in workflows)})
                    return 1

            def poll() -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
                if args.run is not None:
                    run = gh_json(["api", f"repos/{owner}/{name}/actions/runs/{args.run}"])
                else:
                    runs = gh_json(["api", f"repos/{owner}/{name}/actions/runs?head_sha={args.sha}&per_page=100"])
                    run = pick_run(runs.get("workflow_runs") or [], paths)
                return (run, fetch_jobs(owner, name, run["id"])) if run else (None, [])

            return wait_job(poll, args.job, args.step, args.cancel, args.timeout, args.interval,
                            lambda run_id: cancel_run(owner, name, run_id), emit)
    except (GhError, OSError) as e:
        print(f"pr_watch: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
