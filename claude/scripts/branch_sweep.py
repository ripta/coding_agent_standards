#!/usr/bin/env python3
"""Say which branches have landed on the mainline, and delete the ones that may go.

    python3 branch_sweep.py scan
    python3 branch_sweep.py delete --clear
    python3 branch_sweep.py delete --approved REF@SHA [REF@SHA ...]

`scan` fetches and prunes every remote, then judges each local branch and each branch on a remote.
It prints JSON and deletes no branch. Each branch gets a `verdict`:

- `clear`: its tip is an ancestor of the mainline, or is the exact head of a PR that merged into it
- `proven`: every commit has an equal patch on the mainline or is empty, or merging the branch into
  the mainline would change nothing
- `unsettled`: neither holds. `unlanded` lists the commits with no equal patch on the mainline. They
  may be unlanded work, or work that landed with different lines around it

`keep` lists the reasons a branch must stay whatever its verdict, such as an open PR, a long-lived
name, or an owner other than the user. `action` combines the two: `delete`, `ask`, or `report`.

`delete --clear` deletes every branch whose action is `delete`. `delete --approved` deletes the named
refs at the named tips, once the user approved them. It takes `proven` and `unsettled` branches, and
never one with a reason to stay. Both judge the branches afresh, so a stale scan deletes nothing.

Every deletion is pinned to the tip that was judged. A branch that moved since then is left alone.
The output gives each deleted tip, which restores the branch.

Errors go to stderr with exit status 1. A deletion that failed or was refused exits 3.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import base_remote

LOCAL = "refs/heads/"
REMOTE = "refs/remotes/"

LONG_LIVED = ("main", "master", "trunk", "develop", "development", "dev", "next", "staging", "production", "prod",
              "stable", "stable/*", "stable-*", "release", "release/*", "release-*", "releases/*", "gh-pages")

# `gh pr list` stops at its limit without saying so. A full page reads as an incomplete answer.
OPEN_PR_LIMIT = 1000


class SweepError(Exception):
    pass


def git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise SweepError(result.stderr.strip() or f"git {' '.join(args)} exited {result.returncode}")
    return result


def lines(root: Path, *args: str) -> list[str]:
    return git(root, *args).stdout.splitlines()


def describe(root: Path, commits: list[str], form: str) -> list[str]:
    """Format each commit with `form`. The list goes over stdin, since a long one overflows argv."""
    result = subprocess.run(["git", "log", "--no-walk=unsorted", f"--format={form}", "--stdin"], cwd=root,
                            input="\n".join(commits), capture_output=True, text=True)
    if result.returncode != 0:
        raise SweepError(result.stderr.strip())
    return result.stdout.splitlines()


def gh_json(args: list[str]) -> Any:
    """Run gh and parse its JSON. None means the answer is unknown, never that it is empty."""
    try:
        result = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
        return json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


# -- what the remotes and GitHub say ---------------------------------------------------------


class Facts:
    """The checkout's remotes, mainline, and PRs, read once per run."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.email = git(root, "config", "user.email", check=False).stdout.strip().lower()
        self.urls, _, _ = base_remote.git_remotes(root)
        self.slugs = {name: base_remote.remote_slug(url) for name, url in self.urls.items()}

        try:
            self.base = base_remote.find_base_remote(root, base_remote.gh_base_repo)
        except base_remote.BaseRepoUnsettled as e:
            raise SweepError(str(e)) from e

        self.unreachable: dict[str, str] = {}
        self.pruned: list[dict[str, str]] = []
        self.fetch()

        try:
            self.mainline = base_remote.mainline_branch(root, self.base)
        except base_remote.NoMainline as e:
            raise SweepError(str(e)) from e
        self.mainline_ref = f"{REMOTE}{self.base}/{self.mainline}" if self.base else f"{LOCAL}{self.mainline}"

        self.login = (gh_json(["api", "user"]) or {}).get("login")
        self.heads = {name: self.default_branch(name) for name in self.urls if name not in self.unreachable}
        self.open_prs = {slug: self.read_open_prs(slug) for slug in set(self.slugs.values()) if slug}
        self.protected = {slug: self.read_protected(slug) for slug in set(self.slugs.values()) if slug}
        self.prs_by_head: dict[str, list[dict[str, Any]] | None] = {}

    def fetch(self) -> None:
        """Fetch and prune each remote, and keep the tip of every tracking ref the prune removes."""
        before = self.tracking_refs()
        for name in sorted(self.urls):
            result = git(self.root, "fetch", "--prune", "--quiet", name, check=False)
            if result.returncode == 0:
                continue
            if name == self.base:
                raise SweepError(f"cannot fetch {name}, which holds the mainline: {result.stderr.strip()}")
            self.unreachable[name] = result.stderr.strip()

        after = self.tracking_refs()
        self.pruned = [{"ref": ref, "sha": sha} for ref, sha in sorted(before.items()) if ref not in after]

    def tracking_refs(self) -> dict[str, str]:
        rows = lines(self.root, "for-each-ref", "--format=%(refname) %(objectname) %(symref)", REMOTE)
        return {ref: sha for ref, sha, symref in (row.split(" ", 2) for row in rows) if not symref}

    def default_branch(self, remote: str) -> str | None:
        for line in git(self.root, "ls-remote", "--symref", remote, "HEAD", check=False).stdout.splitlines():
            if line.startswith("ref: " + LOCAL):
                return line[len("ref: " + LOCAL):].split("\t")[0]
        return None

    def read_open_prs(self, slug: str) -> list[dict[str, Any]] | None:
        prs = gh_json(["pr", "list", "--repo", slug, "--state", "open", "--limit", str(OPEN_PR_LIMIT),
                       "--json", "number,headRefName,baseRefName,headRepositoryOwner"])
        return None if prs is None or len(prs) >= OPEN_PR_LIMIT else prs

    def read_protected(self, slug: str) -> set[str] | None:
        pages = gh_json(["api", "--paginate", "--slurp", f"repos/{slug}/branches?protected=true&per_page=100"])
        return None if pages is None else {branch["name"] for page in pages for branch in page}

    def prs_from(self, branch: str) -> list[dict[str, Any]] | None:
        """Return the base repo's PRs whose head branch has this name, in any fork and any state."""
        slug = self.slugs.get(self.base or "")
        if not slug:
            return None
        if branch not in self.prs_by_head:
            self.prs_by_head[branch] = gh_json([
                "pr", "list", "--repo", slug, "--state", "all", "--head", branch, "--limit", "100",
                "--json", "number,state,author,headRefOid,baseRefName,headRepositoryOwner,mergeCommit"])
        return self.prs_by_head[branch]


# -- judging one branch ----------------------------------------------------------------------


def is_ancestor(root: Path, commit: str, of: str) -> bool:
    return git(root, "merge-base", "--is-ancestor", commit, of, check=False).returncode == 0


def is_empty(root: Path, commit: str) -> bool:
    """A commit is empty when its tree equals its only parent's, as a snip commit's does."""
    parents = git(root, "rev-list", "--parents", "-n1", commit).stdout.split()[1:]
    if len(parents) != 1:
        return False
    trees = lines(root, "rev-parse", f"{commit}^{{tree}}", f"{parents[0]}^{{tree}}")
    return trees[0] == trees[1]


def merge_changes_nothing(root: Path, mainline: str, tip: str) -> bool:
    """Say whether merging the tip into the mainline would leave the mainline's tree as it is.

    The merge runs in memory. It reads attributes from an empty tree, because a custom merge driver
    can keep the mainline's side and make unlanded work look landed.
    """
    empty = git(root, "hash-object", "-t", "tree", "/dev/null").stdout.strip()
    merged = git(root, f"--attr-source={empty}", "merge-tree", "--write-tree", mainline, tip, check=False)
    return merged.returncode == 0 and merged.stdout.strip() == git(
        root, "rev-parse", f"{mainline}^{{tree}}").stdout.strip()


def merged_pr(facts: Facts, tip: str, prs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Find a PR that merged this exact tip into the mainline, and whose merge the mainline still has."""
    for pr in prs:
        merge = (pr.get("mergeCommit") or {}).get("oid")
        if (pr["state"] == "MERGED" and pr["headRefOid"] == tip and pr["baseRefName"] == facts.mainline
                and merge and is_ancestor(facts.root, merge, facts.mainline_ref)):
            return pr
    return None


def judge(facts: Facts, branch: str, tip: str) -> dict[str, Any]:
    root, mainline = facts.root, facts.mainline_ref
    if is_ancestor(root, tip, mainline):
        return {"verdict": "clear", "evidence": "the tip is an ancestor of the mainline", "unlanded": []}

    prs = facts.prs_from(branch) or []
    pr = merged_pr(facts, tip, prs)
    if pr:
        return {"verdict": "clear", "evidence": f"PR #{pr['number']} merged this exact tip", "unlanded": []}

    # `git cherry` skips merge commits, and a merge can carry changes of its own. So equal patches
    # settle a branch only when it has no merges.
    merges = lines(root, "rev-list", "--merges", f"{mainline}..{tip}")
    missing = [row[2:] for row in lines(root, "cherry", mainline, tip) if row.startswith("+ ")]
    missing = [commit for commit in missing if not is_empty(root, commit)]
    if not missing and not merges:
        return {"verdict": "proven", "evidence": "every commit has an equal patch on the mainline, or is empty",
                "unlanded": []}
    if merge_changes_nothing(root, mainline, tip):
        return {"verdict": "proven", "evidence": "merging it into the mainline would change nothing", "unlanded": []}

    unlanded = describe(root, missing + merges, "%h %s")
    evidence = f"{len(unlanded)} commits have no equal patch on the mainline"
    for pr in prs:
        if pr["state"] == "MERGED" and pr["headRefOid"] != tip and is_ancestor(root, pr["headRefOid"], tip):
            later = lines(root, "rev-list", f"{pr['headRefOid']}..{tip}")
            evidence += f"; PR #{pr['number']} merged into {pr['baseRefName']}, and {len(later)} commits came after it"
    return {"verdict": "unsettled", "evidence": evidence, "unlanded": unlanded}


def own_commits(facts: Facts, tip: str) -> list[str]:
    """List the commits a branch brought, including one whose merge commit already landed.

    A landed tip has no commits outside the mainline. Its own are those its merge brought in, so
    they are read against that merge's first parent. A tip on the mainline itself brought none.
    """
    root, mainline = facts.root, facts.mainline_ref
    if not is_ancestor(root, tip, mainline):
        return lines(root, "rev-list", f"{mainline}..{tip}")

    descendants = set(lines(root, "rev-list", "--ancestry-path", f"{tip}..{mainline}"))
    chain = [c for c in lines(root, "rev-list", "--first-parent", f"{tip}..{mainline}") if c in descendants]
    return lines(root, "rev-list", tip, "--not", f"{chain[-1]}^1") if chain else []


def is_users(facts: Facts, remote: str, branch: str, tip: str) -> bool:
    """Say whether a remote's branch is the user's: its PR is theirs, or every commit it brought is."""
    owner = (facts.slugs.get(remote) or "/").split("/")[0].lower()
    for pr in facts.prs_from(branch) or []:
        head_owner = ((pr.get("headRepositoryOwner") or {}).get("login") or "").lower()
        if (facts.login and pr["headRefOid"] == tip and head_owner == owner
                and (pr.get("author") or {}).get("login") == facts.login):
            return True

    commits = own_commits(facts, tip)
    if not commits or not facts.email:
        return False
    authors = describe(facts.root, commits, "%ae")
    return {author.lower() for author in authors} == {facts.email}


def reasons_to_keep(facts: Facts, remote: str | None, branch: str, tip: str, checked_out: dict[str, str]) -> list[str]:
    keep = []
    if branch == facts.mainline or (remote and branch == facts.heads.get(remote)):
        keep.append("it is the default branch")
    elif any(fnmatch.fnmatchcase(branch.lower(), pattern) for pattern in LONG_LIVED):
        keep.append("its name marks a long-lived branch")

    if remote is None and branch in checked_out:
        keep.append(f"it is checked out in {checked_out[branch]}")

    # A local branch may be the source of a PR from any remote, so every repo's PRs count for it.
    slugs = [facts.slugs.get(remote)] if remote else [s for s in facts.slugs.values() if s]
    owners = {s.split("/")[0].lower() for s in slugs if s}
    for slug, prs in sorted(facts.open_prs.items()):
        for pr in prs or []:
            head_owner = ((pr.get("headRepositoryOwner") or {}).get("login") or "").lower()
            if pr["headRefName"] == branch and head_owner in owners:
                keep.append(f"open PR {slug}#{pr['number']} comes from it")
            if pr["baseRefName"] == branch and slug in slugs:
                keep.append(f"open PR {slug}#{pr['number']} targets it")

    if remote:
        slug = facts.slugs.get(remote)
        protected = facts.protected.get(slug or "")
        if protected is None:
            keep.append("GitHub did not say whether it is protected")
        elif branch in protected:
            keep.append("it is protected")
        if any(facts.open_prs.get(s or "") is None for s in (slug, facts.slugs.get(facts.base or ""))):
            keep.append("GitHub did not say which PRs are open")
        if facts.heads.get(remote) is None:
            keep.append("the remote did not name its default branch")
        if not is_users(facts, remote, branch, tip):
            keep.append("nothing shows that it is the user's")
    return keep


def worktree_branches(root: Path) -> dict[str, str]:
    """Map each branch a worktree holds to its path, a branch being rebased or bisected included."""
    rows = lines(root, "for-each-ref", "--format=%(refname)%09%(worktreepath)", LOCAL)
    held = {ref[len(LOCAL):]: path for ref, _, path in (row.partition("\t") for row in rows) if path}

    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())
    for git_dir in [common, *sorted((common / "worktrees").glob("*"))]:
        for name in ("rebase-merge/head-name", "rebase-apply/head-name", "BISECT_START"):
            try:
                branch = (git_dir / name).read_text().strip()
            except OSError:
                continue
            branch = branch[len(LOCAL):] if branch.startswith(LOCAL) else branch
            held.setdefault(branch, f"{git_dir}, mid-operation")
    return held


def judge_all(facts: Facts) -> list[dict[str, Any]]:
    targets = []
    for row in lines(facts.root, "for-each-ref", "--format=%(refname) %(objectname)", LOCAL):
        ref, sha = row.split(" ")
        targets.append((ref, None, ref[len(LOCAL):], sha))

    remotes = sorted((name for name in facts.urls if name not in facts.unreachable), key=len, reverse=True)
    for ref, sha in sorted(facts.tracking_refs().items()):
        remote = next((name for name in remotes if ref.startswith(f"{REMOTE}{name}/")), None)
        if remote:
            targets.append((ref, remote, ref[len(f"{REMOTE}{remote}/"):], sha))

    checked_out = worktree_branches(facts.root)
    report = []
    for ref, remote, branch, sha in targets:
        keep = reasons_to_keep(facts, remote, branch, sha, checked_out)
        found = judge(facts, branch, sha)
        action = "report" if keep or found["verdict"] == "unsettled" else {"clear": "delete", "proven": "ask"}[
            found["verdict"]]
        report.append({"ref": ref, "remote": remote, "branch": branch, "sha": sha, **found,
                       "keep": keep, "action": action})
    return report


# -- deleting --------------------------------------------------------------------------------


def delete_branch(facts: Facts, entry: dict[str, Any]) -> str | None:
    """Delete one branch at the tip that was judged. Return why it failed, or None."""
    root, branch, sha = facts.root, entry["branch"], entry["sha"]
    if entry["remote"]:
        ref = LOCAL + branch
        result = git(root, "push", f"--force-with-lease={ref}:{sha}", entry["remote"], f":{ref}", check=False)
        return None if result.returncode == 0 else result.stderr.strip()

    # `git branch -D` deletes whatever the branch points at by now. `update-ref` takes the expected
    # tip, but it checks no worktree and leaves the branch's config behind.
    if branch in worktree_branches(root):
        return "a worktree checked it out after the scan"
    result = git(root, "update-ref", "-d", entry["ref"], sha, check=False)
    if result.returncode != 0:
        return result.stderr.strip()

    section = f"branch.{branch}"
    names = lines(root, "config", "--local", "--name-only", "--list")
    if any(name.startswith(section + ".") and "." not in name[len(section) + 1:] for name in names):
        result = git(root, "config", "--local", "--remove-section", section, check=False)
        if result.returncode != 0:
            entry["leftover_config"] = f"run `git config --remove-section {section}`: {result.stderr.strip()}"
    return None


def delete(facts: Facts, approved: list[str] | None) -> dict[str, Any]:
    """Delete the branches whose action is `delete`, or the approved refs when a list is given."""
    entries = judge_all(facts)
    refused = []
    if approved is None:
        chosen = [entry for entry in entries if entry["action"] == "delete"]
    else:
        by_ref = {entry["ref"]: entry for entry in entries}
        chosen = []
        for item in approved:
            ref, _, sha = item.rpartition("@")
            entry = by_ref.get(ref)
            if entry is None:
                refused.append({"ref": ref or item, "why": "no such branch. Name it as REF@SHA, as scan prints it"})
            elif entry["sha"] != sha:
                refused.append({"ref": ref, "why": f"its tip is now {entry['sha']}, not the approved {sha}"})
            elif entry["keep"]:
                refused.append({"ref": ref, "why": "; ".join(entry["keep"])})
            else:
                chosen.append(entry)

    deleted = []
    for entry in chosen:
        why = delete_branch(facts, entry)
        if why:
            refused.append({"ref": entry["ref"], "why": why})
        else:
            deleted.append({key: entry[key] for key in ("ref", "sha", "evidence", "leftover_config") if key in entry})
    return {"deleted": deleted, "refused": refused}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="branch_sweep.py", description="Find and delete landed branches.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scan", help="judge every branch, and delete none")
    remover = commands.add_parser("delete", help="delete landed branches at the tips that were judged")
    which = remover.add_mutually_exclusive_group(required=True)
    which.add_argument("--clear", action="store_true", help="every branch whose action is `delete`")
    which.add_argument("--approved", nargs="+", metavar="REF@SHA", help="the branches the user approved")
    args = parser.parse_args(argv)

    try:
        root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").stdout.strip())
        facts = Facts(root)
        if args.command == "scan":
            result = {"mainline": facts.mainline_ref, "unreachable": facts.unreachable, "pruned": facts.pruned,
                      "branches": judge_all(facts)}
        else:
            result = delete(facts, None if args.clear else args.approved)
    except SweepError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2))
    return 3 if result.get("refused") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
