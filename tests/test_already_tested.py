"""Tests for ci/already_tested.py, which lets a main build skip files a PR build already tested."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "ci"))

import already_tested  # noqa: E402

REPO, CHECK, APP = "acme/widget", "widget-pr (project)", 7
MAIN, HEAD = "a" * 40, "b" * 40


def github(**changes: Any) -> dict[str, Any]:
    """The API's answers for a merged PR whose head passed, with the same tree as the main commit."""
    facts = {"main_tree": "t1", "head_tree": "t1", "merge_commit": MAIN, "merged_at": "2026-12-27T00:00:00Z",
             "check": CHECK, "app": APP, "status": "completed", "conclusion": "success", **changes}
    return {
        f"/repos/{REPO}/commits/{MAIN}": {"commit": {"tree": {"sha": facts["main_tree"]}}},
        f"/repos/{REPO}/commits/{HEAD}": {"commit": {"tree": {"sha": facts["head_tree"]}}},
        f"/repos/{REPO}/commits/{MAIN}/pulls": [
            {"number": 5, "merged_at": facts["merged_at"], "merge_commit_sha": facts["merge_commit"],
             "head": {"sha": HEAD}}],
        f"/repos/{REPO}/commits/{HEAD}/check-runs?per_page=100": {"check_runs": [
            {"name": facts["check"], "app": {"id": facts["app"]}, "status": facts["status"],
             "conclusion": facts["conclusion"]}]},
    }


def test_a_merge_whose_files_a_pr_build_passed_is_already_tested():
    assert already_tested.tested_by(github().__getitem__, REPO, MAIN, CHECK, APP) == 5


@pytest.mark.parametrize("changes", [
    {"head_tree": "t2"},
    {"conclusion": "failure"},
    {"status": "in_progress", "conclusion": None},
    {"check": "another check"},
    {"app": 8},
    {"merge_commit": "c" * 40},
    {"merged_at": None},
], ids=["combined-with-other-work", "failed", "still-running", "other-check", "other-app", "other-commit", "unmerged"])
def test_anything_short_of_a_passing_build_of_the_same_files_is_not(changes):
    """Catches a skipped build on main after a bypass, or after two PRs that only fail together."""
    assert already_tested.tested_by(github(**changes).__getitem__, REPO, MAIN, CHECK, APP) is None


def test_a_direct_push_has_no_pr_and_is_not():
    answers = {**github(), f"/repos/{REPO}/commits/{MAIN}/pulls": []}
    assert already_tested.tested_by(answers.__getitem__, REPO, MAIN, CHECK, APP) is None


def run_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, get: Any) -> Path:
    marker = tmp_path / "skip"
    monkeypatch.setattr(already_tested, "get", get)
    assert already_tested.main(["--repo", REPO, "--sha", MAIN, "--check", CHECK, "--app", str(APP),
                                "--marker", str(marker)]) == 0
    return marker


def test_the_marker_is_written_only_for_a_tested_commit(tmp_path, monkeypatch):
    assert run_main(tmp_path, monkeypatch, github().__getitem__).exists()


@pytest.mark.parametrize("error", [OSError("rate limited"), ValueError("not JSON"), KeyError("commit")])
def test_an_unreadable_api_runs_the_full_build(tmp_path, monkeypatch, error):
    """Catches an API outage or a changed response that skips the checks, or fails the build."""
    def broken(path: str) -> Any:
        raise error

    assert not run_main(tmp_path, monkeypatch, broken).exists()
