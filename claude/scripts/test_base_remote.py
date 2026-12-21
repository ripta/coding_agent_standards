"""Tests for base_remote.mainline_branch, which names the branch the release skill tags."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import base_remote

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


@pytest.fixture(autouse=True)
def git_env(monkeypatch):
    for key, value in GIT_ENV.items():
        monkeypatch.setenv(key, value)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _repo(path: Path, branch: str) -> Path:
    path.mkdir()
    _git(path, "init", "-q", "-b", branch)
    _git(path, "commit", "-q", "--allow-empty", "-m", "init")
    return path


def _clone_with_remote_branches(tmp_path: Path, *branches: str) -> Path:
    remote = _repo(tmp_path / "remote", branches[0])
    for name in branches[1:]:
        _git(remote, "branch", name)
    work = _repo(tmp_path / "work", "scratch")
    _git(work, "remote", "add", "origin", str(remote))
    _git(work, "fetch", "-q", "origin")

    # Newer git records the remote's HEAD on fetch. Older git, and a clone of an empty remote, do not.
    _git(work, "remote", "set-head", "origin", "--delete")
    return work


def test_the_remotes_head_names_the_mainline(tmp_path):
    """Catches a repo whose default branch is neither main nor master falling back to a guess."""
    work = _clone_with_remote_branches(tmp_path, "trunk", "main")
    _git(work, "remote", "set-head", "origin", "trunk")

    assert base_remote.mainline_branch(work, "origin") == "trunk"


def test_without_a_remote_head_a_lone_main_or_master_is_the_mainline(tmp_path):
    """Catches a clone of an empty remote, which records no remote HEAD, failing to find its mainline."""
    work = _clone_with_remote_branches(tmp_path, "master", "develop")

    assert base_remote.mainline_branch(work, "origin") == "master"


def test_a_local_branch_never_stands_in_for_the_remotes(tmp_path):
    """Catches a local main, which can hold unpushed commits, taken as the remote's mainline."""
    work = _clone_with_remote_branches(tmp_path, "develop")
    _git(work, "branch", "main")

    with pytest.raises(base_remote.NoMainline, match="set-head origin"):
        base_remote.mainline_branch(work, "origin")


def test_both_main_and_master_without_a_remote_head_is_an_error(tmp_path):
    """Catches a coin flip between two plausible mainlines."""
    work = _clone_with_remote_branches(tmp_path, "main", "master")

    with pytest.raises(base_remote.NoMainline, match="both main and master"):
        base_remote.mainline_branch(work, "origin")


def test_a_repo_with_no_remote_uses_its_local_mainline(tmp_path):
    """Pins the no-remote case: the local main is all there is."""
    work = _repo(tmp_path / "work", "main")

    assert base_remote.mainline_branch(work, None) == "main"
