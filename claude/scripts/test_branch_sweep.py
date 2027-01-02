"""Tests for branch_sweep.py.

Git runs for real against bare repos in a temporary directory. `url.<path>.insteadOf` maps the
GitHub URLs to them, so no test touches the network. GitHub's answers come from a fake `gh_json`.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import base_remote
import branch_sweep

BASE = "example-owner/example-repo"
FORK = "example-user/example-repo"
ME = "me@example.com"
OTHER = "other@example.com"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


class Checkout:
    """A clone whose mainline is on `origin`, and the GitHub answers about it."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.root = tmp / "repo"
        self.root.mkdir()
        self.prs: list[dict[str, Any]] = []
        self.protected: list[str] = []
        self.offline = False

        git(self.root, "init", "-q", "-b", "main")
        for key, value in {"user.email": ME, "user.name": "me", "commit.gpgsign": "false"}.items():
            git(self.root, "config", key, value)
        self.add_remote("origin", BASE)
        self.commit("f", "".join(f"{n}\n" for n in range(30)))
        self.push("main")

    def add_remote(self, name: str, slug: str) -> None:
        bare = self.tmp / f"{name}.git"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(bare))
        git(self.root, "config", f"url.{bare}.insteadOf", f"https://github.com/{slug}.git")
        git(self.root, "remote", "add", name, f"https://github.com/{slug}.git")

    def commit(self, path: str, text: str, author: str = ME) -> str:
        (self.root / path).write_text(text)
        git(self.root, "add", path)
        git(self.root, "commit", "-q", "-m", f"edit {path}", f"--author=someone <{author}>")
        return self.tip("HEAD")

    def edit(self, line: int, text: str) -> str:
        rows = (self.root / "f").read_text().splitlines()
        rows[line] = text
        return self.commit("f", "\n".join(rows) + "\n")

    def start(self, branch: str, at: str = "main") -> None:
        git(self.root, "checkout", "-q", "-b", branch, at)

    def main(self) -> None:
        git(self.root, "checkout", "-q", "main")

    def squash(self, branch: str) -> str:
        self.main()
        git(self.root, "merge", "-q", "--squash", branch)
        git(self.root, "commit", "-q", "-m", f"land {branch}")
        return self.tip("HEAD")

    def push(self, branch: str, remote: str = "origin") -> None:
        git(self.root, "push", "-q", remote, f"refs/heads/{branch}:refs/heads/{branch}")

    def tip(self, ref: str) -> str:
        return git(self.root, "rev-parse", ref)

    def exists(self, ref: str) -> bool:
        return subprocess.run(["git", "rev-parse", "-q", "--verify", ref], cwd=self.root,
                              capture_output=True).returncode == 0

    def on_remote(self, branch: str, remote: str = "origin") -> bool:
        return bool(git(self.root, "ls-remote", remote, f"refs/heads/{branch}"))

    def pr(self, number: int, head: str, **fields: Any) -> None:
        self.prs.append({"number": number, "headRefName": head, "state": "OPEN", "baseRefName": "main",
                         "headRefOid": self.tip(head), "author": {"login": "me"}, "mergeCommit": None,
                         "headRepositoryOwner": {"login": BASE.split("/")[0]}, **fields})

    def gh(self, args: list[str]) -> Any:
        if self.offline:
            return None
        if args == ["api", "user"]:
            return {"login": "me"}
        if args[:2] == ["pr", "list"]:
            if args[args.index("--repo") + 1] != BASE:
                return []
            if "--head" in args:
                return [pr for pr in self.prs if pr["headRefName"] == args[args.index("--head") + 1]]
            return [pr for pr in self.prs if pr["state"] == "OPEN"]
        if args[0] == "api" and "protected=true" in args[-1]:
            return [[{"name": name} for name in self.protected]]
        raise AssertionError(f"unexpected gh call: {args}")


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Checkout:
    # The user's own config can rewrite GitHub URLs, which would send a push to the network.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    checkout = Checkout(tmp_path)
    monkeypatch.chdir(checkout.root)
    monkeypatch.setattr(branch_sweep, "gh_json", checkout.gh)
    monkeypatch.setattr(base_remote, "gh_base_repo", lambda root: {"slug": BASE, "parent": None})
    return checkout


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict[str, Any]]:
    code = branch_sweep.main(list(args))
    captured = capsys.readouterr()
    return code, json.loads(captured.out) if captured.out else {"error": captured.err}


def scan(capsys: pytest.CaptureFixture[str]) -> dict[str, dict[str, Any]]:
    code, report = run(capsys, "scan")
    assert code == 0, report
    return {entry["ref"]: entry for entry in report["branches"]}


def local(name: str) -> str:
    return f"refs/heads/{name}"


def remote(name: str, on: str = "origin") -> str:
    return f"refs/remotes/{on}/{name}"


# -- verdicts --------------------------------------------------------------------------------


def test_an_ancestor_of_the_remote_mainline_is_clear(repo, capsys):
    """Catches judging against the local main, which can hold work that no remote has."""
    repo.start("landed")
    repo.edit(3, "three")
    repo.main()
    git(repo.root, "merge", "-q", "--ff-only", "landed")
    repo.push("main")
    repo.start("local-only")
    repo.edit(5, "five")
    repo.main()
    git(repo.root, "merge", "-q", "--ff-only", "local-only")

    found = scan(capsys)
    assert (found[local("landed")]["verdict"], found[local("landed")]["action"]) == ("clear", "delete")
    assert found[local("local-only")]["verdict"] == "unsettled"


def test_a_merged_pr_is_clear_only_at_its_exact_tip(repo, capsys):
    """Catches trusting "PR merged" alone, which loses a commit added after the merge."""
    for name, line in (("exact", 3), ("extra", 20)):
        repo.start(name)
        repo.edit(line, name)
        repo.pr(line, name, state="MERGED", mergeCommit={"oid": repo.squash(name)})
        # A later edit to the same line, so only the PR can show that the branch landed.
        repo.edit(line, f"{name} again")
    repo.push("main")
    git(repo.root, "checkout", "-q", "extra")
    (repo.root / "late").write_text("late\n")
    repo.commit("late", "late\n")
    repo.main()

    found = scan(capsys)
    assert found[local("exact")]["verdict"] == "clear"
    assert found[local("extra")]["verdict"] == "unsettled"
    assert "1 commits came after it" in found[local("extra")]["evidence"]
    assert any("edit late" in line for line in found[local("extra")]["unlanded"])


@pytest.mark.parametrize("change", ["other-base", "lost-merge", "closed"])
def test_a_pr_that_did_not_reach_the_mainline_is_no_evidence(repo, capsys, change):
    """Catches a stacked PR, a merge since rewritten away, and a closed PR reading as landed."""
    repo.start("b")
    tip = repo.edit(3, "three")
    repo.main()
    merge = repo.tip("main")
    fields = {"other-base": {"state": "MERGED", "baseRefName": "parent", "mergeCommit": {"oid": merge}},
              "lost-merge": {"state": "MERGED", "mergeCommit": {"oid": tip}},
              "closed": {"state": "CLOSED"}}[change]
    repo.pr(1, "b", **fields)

    assert scan(capsys)[local("b")]["verdict"] == "unsettled"


def test_patch_equal_squashed_and_empty_commits_are_proven(repo, capsys):
    """Catches a `+` from git cherry reading as unlanded for a squash, moved context, or a snip."""
    repo.start("picked")
    repo.edit(3, "three")
    repo.start("squashed", "main")
    repo.edit(10, "ten")
    repo.edit(20, "twenty")
    repo.start("context", "main")
    repo.edit(28, "twenty-eight")

    repo.squash("squashed")
    git(repo.root, "cherry-pick", "picked")
    repo.edit(3, "three, edited after it landed")
    repo.edit(26, "twenty-six")
    repo.edit(28, "twenty-eight")
    repo.push("main")
    git(repo.root, "checkout", "-q", "picked")
    git(repo.root, "commit", "-q", "--allow-empty", "-m", "8< --- snip ---")
    repo.main()

    found = scan(capsys)
    assert {name: found[local(name)]["verdict"] for name in ("picked", "squashed", "context")} == dict.fromkeys(
        ("picked", "squashed", "context"), "proven")
    assert found[local("picked")]["action"] == "ask"


def test_a_change_made_in_a_merge_commit_is_not_proven(repo, capsys):
    """Catches git cherry skipping merges, which would hide work that only a merge commit holds."""
    repo.start("side")
    repo.edit(3, "three")
    repo.start("merged", "main")
    repo.edit(20, "twenty")
    git(repo.root, "merge", "-q", "--no-commit", "side")
    (repo.root / "hidden").write_text("only in the merge\n")
    git(repo.root, "add", "hidden")
    git(repo.root, "commit", "-q", "-m", "merge side")
    repo.main()
    git(repo.root, "cherry-pick", "side", "merged^1")
    repo.push("main")

    found = scan(capsys)[local("merged")]
    assert found["verdict"] == "unsettled"
    assert any("merge side" in line for line in found["unlanded"])


def test_a_merge_driver_cannot_hide_unlanded_work(repo, capsys):
    """Catches a driver that keeps the mainline's side, so a trial merge looks like a no-op."""
    git(repo.root, "config", "merge.ours.driver", "true")
    repo.commit(".gitattributes", "f merge=ours\n")
    repo.start("b")
    repo.edit(3, "three")
    repo.main()
    repo.edit(20, "twenty")
    repo.push("main")

    assert scan(capsys)[local("b")]["verdict"] == "unsettled"


# -- reasons to keep -------------------------------------------------------------------------


def test_protective_reasons_keep_a_landed_branch(repo, capsys):
    """Catches deleting a branch that is landed and still in use."""
    for name in ("develop", "release/1", "guarded", "pr-head", "pr-base", "in-worktree", "plain"):
        repo.start(name)
        repo.commit(name.replace("/", "-"), "x\n")
        repo.main()
        git(repo.root, "merge", "-q", "--no-ff", "-m", "land", name)
        repo.push(name)
    repo.push("main")
    repo.protected = ["guarded"]
    repo.pr(7, "pr-head", baseRefName="pr-base")
    git(repo.root, "worktree", "add", "-q", str(repo.tmp / "wt"), "in-worktree")

    found = scan(capsys)
    actions = {ref: entry["action"] for ref, entry in found.items()}
    assert {entry["verdict"] for entry in found.values()} == {"clear"}
    assert {ref for ref, action in actions.items() if action == "delete"} == {
        local("plain"), remote("plain"), local("guarded"), remote("in-worktree")}
    assert "checked out" in found[local("in-worktree")]["keep"][0]


def test_a_remote_branch_goes_only_when_it_is_the_users(repo, capsys):
    """Catches deleting a teammate's branch, or one whose owner nothing shows."""
    def land(name: str, author: str) -> None:
        repo.start(name)
        repo.commit(name, "x\n", author)
        repo.main()
        git(repo.root, "merge", "-q", "--no-ff", "-m", "land", name)
        repo.push(name)

    land("mine", ME)
    land("theirs", OTHER)
    land("bot-wrote-my-pr", OTHER)
    repo.start("no-commits")
    repo.push("no-commits")
    repo.main()
    repo.push("main")
    repo.pr(1, "bot-wrote-my-pr", state="MERGED", mergeCommit={"oid": repo.tip("main")})

    found = scan(capsys)
    actions = {name: found[remote(name)]["action"] for name in ("mine", "theirs", "bot-wrote-my-pr", "no-commits")}
    assert actions == {"mine": "delete", "theirs": "report", "bot-wrote-my-pr": "delete", "no-commits": "report"}
    assert found[local("theirs")]["action"] == "delete"


def test_silence_from_github_keeps_every_remote_branch(repo, capsys):
    """Catches a failed gh call reading as "not protected" or "no open PRs"."""
    repo.start("b")
    repo.edit(3, "three")
    repo.main()
    git(repo.root, "merge", "-q", "--ff-only", "b")
    repo.push("b")
    repo.push("main")
    repo.offline = True

    found = scan(capsys)
    assert found[remote("b")]["action"] == "report"
    assert found[local("b")]["action"] == "delete"


def test_every_remote_is_swept_against_the_base_mainline(repo, capsys):
    """Catches sweeping only origin, and a fork's stale main serving as the mainline."""
    repo.add_remote("fork", FORK)
    repo.push("main", "fork")
    repo.start("b")
    repo.edit(3, "three")
    repo.push("b", "fork")
    repo.main()
    git(repo.root, "merge", "-q", "--no-ff", "-m", "land", "b")
    repo.push("main")

    found = scan(capsys)
    assert found[remote("b", "fork")]["action"] == "delete"
    assert found[remote("main", "fork")]["keep"][0] == "it is the default branch"


def test_scan_reports_what_the_prune_dropped(repo, capsys):
    """Catches losing the last name for a commit when someone else deletes the remote branch."""
    repo.start("gone")
    tip = repo.edit(3, "three")
    repo.push("gone")
    repo.main()
    git(repo.tmp / "origin.git", "update-ref", "-d", "refs/heads/gone")

    _, report = run(capsys, "scan")
    assert report["pruned"] == [{"ref": remote("gone"), "sha": tip}]


# -- deleting --------------------------------------------------------------------------------


def landed_and_proven(repo: Checkout) -> None:
    repo.start("clear")
    repo.edit(3, "three")
    repo.main()
    git(repo.root, "merge", "-q", "--no-ff", "-m", "land", "clear")
    repo.start("proven")
    repo.edit(20, "twenty")
    repo.squash("proven")
    repo.start("open")
    repo.edit(10, "ten")
    repo.main()
    for name in ("clear", "proven", "open", "main"):
        repo.push(name)
    git(repo.root, "branch", "-q", "--set-upstream-to=origin/clear", "clear")


def test_clear_deletes_only_clear_branches_and_reports_their_tips(repo, capsys):
    """Catches a proven branch going without approval, and branch config left behind."""
    landed_and_proven(repo)
    tip = repo.tip("clear")

    code, result = run(capsys, "delete", "--clear")
    assert code == 0
    assert {(entry["ref"], entry["sha"]) for entry in result["deleted"]} == {(local("clear"), tip),
                                                                            (remote("clear"), tip)}
    assert not repo.exists(local("clear")) and not repo.on_remote("clear")
    assert repo.exists(local("proven")) and repo.on_remote("proven") and repo.exists(local("open"))
    assert "branch.clear" not in git(repo.root, "config", "--local", "--list")


def test_approved_deletes_the_named_tips_and_refuses_the_rest(repo, capsys):
    """Catches an approval carrying to a moved branch, or overriding a reason to stay."""
    landed_and_proven(repo)
    old = repo.tip("open")
    git(repo.root, "checkout", "-q", "open")
    repo.edit(11, "eleven")
    repo.main()

    code, result = run(capsys, "delete", "--approved", f"{local('proven')}@{repo.tip('proven')}",
                       f"{local('open')}@{old}", f"{local('main')}@{repo.tip('main')}", "nonsense")
    assert code == 3
    assert [entry["ref"] for entry in result["deleted"]] == [local("proven")]
    assert {entry["ref"] for entry in result["refused"]} == {local("open"), local("main"), "nonsense"}
    assert repo.exists(local("open")) and repo.on_remote("proven")


@pytest.mark.parametrize("where", ["local", "remote"])
def test_a_branch_that_moves_after_it_is_judged_survives(repo, capsys, monkeypatch, where):
    """Catches an unpinned deletion, which would take a commit pushed between judging and deleting."""
    landed_and_proven(repo)
    moved = repo.tip("open")
    judge_all = branch_sweep.judge_all

    def then_move(facts: branch_sweep.Facts) -> list[dict[str, Any]]:
        entries = judge_all(facts)
        target = repo.root if where == "local" else repo.tmp / "origin.git"
        git(target, "update-ref", "refs/heads/clear", moved)
        return entries

    monkeypatch.setattr(branch_sweep, "judge_all", then_move)
    code, result = run(capsys, "delete", "--clear")

    survivor = local("clear") if where == "local" else remote("clear")
    assert code == 3
    assert [entry["ref"] for entry in result["refused"]] == [survivor]
    assert repo.exists(local("clear")) if where == "local" else repo.on_remote("clear")
