"""Tests for stored_version.py. Run: uv run --with pytest pytest claude/skills/release"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("stored_version.py")

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def _git(repo: Path, *args: str) -> str:
    env = {**os.environ, **GIT_ENV}
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _commit(repo: Path, files: dict[str, str]) -> None:
    for path, text in files.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        _git(repo, "add", path)
    _git(repo, "commit", "-q", "--allow-empty", "-m", "change")


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, **GIT_ENV}
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=repo, env=env, capture_output=True, text=True)


def _report(repo: Path, *args: str, target: str = "HEAD") -> dict:
    result = _run(repo, "--target", target, *args)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture
def repo(tmp_path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    return path


def _cargo(version: str) -> str:
    return f'[workspace]\nmembers = ["a"]\n\n[workspace.package]\nversion = "{version}"\n'


def test_a_missed_bump_blocks_the_tag_and_a_landed_bump_clears_it(repo):
    _commit(repo, {"Cargo.toml": _cargo("2026.12.1")})
    _git(repo, "tag", "v2026.12.1")
    _commit(repo, {"src.rs": "x"})

    report = _report(repo, "v2026.12.2")
    assert report["blocked"] == {"v2026.12.2": ["Cargo.toml"]}
    assert report["files"] == [
        {"path": "Cargo.toml", "version": "2026.12.1", "tracks": "v2026.12.1", "matches": []}
    ]

    _commit(repo, {"Cargo.toml": _cargo("2026.12.2")})
    report = _report(repo, "v2026.12.2")
    assert report["blocked"] == {}
    assert report["files"][0]["matches"] == ["v2026.12.2"]


def test_one_bad_tag_does_not_end_the_tracking(repo):
    """The release after a mismatched tag must still be checked, so the nearest tag alone cannot decide."""
    _commit(repo, {"Cargo.toml": _cargo("1.0.0")})
    _git(repo, "tag", "v1.0.0")
    _commit(repo, {"src.rs": "x"})
    _git(repo, "tag", "v1.0.1")
    _commit(repo, {"src.rs": "y"})

    assert _report(repo, "v1.0.2")["blocked"] == {"v1.0.2": ["Cargo.toml"]}


def test_a_file_that_never_matched_a_tag_is_reported_but_does_not_block(repo):
    _commit(repo, {"package.json": '{"version": "1.0.0"}'})
    _git(repo, "tag", "v2026.11.1")
    _commit(repo, {"a.js": "x"})

    report = _report(repo, "v2026.11.2")
    assert report["blocked"] == {}
    assert report["files"] == [{"path": "package.json", "version": "1.0.0", "tracks": None, "matches": []}]


def test_a_repo_with_no_tags_reports_the_file_for_the_user_to_judge(repo):
    _commit(repo, {"package.json": '{"version": "0.3.0"}'})

    report = _report(repo, "v0.1.0", "v0.3.0")
    assert report["has_tags"] is False
    assert report["blocked"] == {}
    assert report["files"][0]["matches"] == ["v0.3.0"]


def test_semver_candidates_show_which_one_the_file_was_bumped_to(repo):
    _commit(repo, {"package.json": '{"version": "1.2.3"}'})
    _git(repo, "tag", "v1.2.3")
    _commit(repo, {"package.json": '{"version": "1.3.0"}'})

    report = _report(repo, "v2.0.0", "v1.3.0", "v1.2.4")
    assert report["files"][0]["matches"] == ["v1.3.0"]
    assert sorted(report["blocked"]) == ["v1.2.4", "v2.0.0"]


def test_the_version_comes_from_the_target_not_the_working_tree(repo):
    _commit(repo, {"Cargo.toml": _cargo("1.0.0")})
    _git(repo, "tag", "v1.0.0")
    _commit(repo, {"src.rs": "x"})
    target = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"Cargo.toml": _cargo("1.0.1")})
    (repo / "Cargo.toml").write_text(_cargo("9.9.9"))

    assert _report(repo, "v1.0.1", target=target)["blocked"] == {"v1.0.1": ["Cargo.toml"]}


def test_a_component_reads_its_own_file_and_its_own_tags(repo):
    _commit(repo, {"package.json": '{"version": "5.0.0"}', "apps/api/package.json": '{"version": "1.0.0"}'})
    _git(repo, "tag", "v5.0.0")
    _git(repo, "tag", "apps/api/v1.0.0")
    _commit(repo, {"apps/api/a.js": "x"})

    report = _report(repo, "--component", "apps/api", "apps/api/v1.0.1")
    assert report["blocked"] == {"apps/api/v1.0.1": ["apps/api/package.json"]}
    assert report["files"][0]["tracks"] == "apps/api/v1.0.0"
    assert _report(repo, "v5.0.0")["blocked"] == {}


@pytest.mark.parametrize("inherit", ["version.workspace = true", "version = { workspace = true }"])
def test_a_crate_that_inherits_its_version_reads_the_workspace_file(repo, inherit):
    _commit(repo, {"Cargo.toml": _cargo("1.0.0"), "crates/a/Cargo.toml": f'[package]\nname = "a"\n{inherit}\n'})

    report = _report(repo, "--component", "crates/a", "crates/a/v1.0.0")
    assert [(entry["path"], entry["version"]) for entry in report["files"]] == [("Cargo.toml", "1.0.0")]


@pytest.mark.parametrize(
    ("path", "text", "version"),
    [
        ("Cargo.toml", '[dependencies.x]\nversion = "9.0"\n[package]\nversion = "1.2.3" # now\n', "1.2.3"),
        ("pyproject.toml", "[tool.x]\nversion = '9.0'\n[project]\nversion = '1.2.3'\n", "1.2.3"),
        ("pyproject.toml", '[tool.poetry]\nversion = "1.2.3"\n', "1.2.3"),
        ("package.json", '{"engines": {"version": "9.0"}, "version": "1.2.3"}', "1.2.3"),
        ("build.zig.zon", '.{\n  // .version = "8.0"\n  .x = .{ .version = "9.0" },\n  .version = "1.2.3",\n}\n', "1.2.3"),
    ],
)
def test_each_format_yields_the_project_version_not_a_nested_one(repo, path, text, version):
    _commit(repo, {path: text})
    assert [entry["version"] for entry in _report(repo, "v1.2.3")["files"]] == [version]


@pytest.mark.parametrize(
    "files",
    [
        {"go.mod": "module example.com/x\n"},
        {"pyproject.toml": '[project]\ndynamic = ["version"]\n'},
        {"package.json": '{"private": true}'},
    ],
)
def test_a_project_that_stores_no_version_reports_nothing(repo, files):
    _commit(repo, files)
    report = _report(repo, "v1.0.0")
    assert (report["files"], report["unreadable"], report["blocked"]) == ([], [], {})


def test_a_file_that_does_not_parse_is_named_rather_than_skipped(repo):
    _commit(repo, {"package.json": "{ not json"})
    assert _report(repo, "v1.0.0")["unreadable"] == ["package.json"]


def test_a_zero_padded_tag_matches_an_unpadded_version(repo):
    """Cargo and npm reject leading zeros, so a project with padded tags stores the unpadded form."""
    _commit(repo, {"Cargo.toml": _cargo("2026.6.5")})
    assert _report(repo, "v2026.06.05")["files"][0]["matches"] == ["v2026.06.05"]


def test_a_tag_outside_the_component_is_an_error(repo):
    _commit(repo, {"apps/api/package.json": '{"version": "1.0.0"}'})
    result = _run(repo, "--target", "HEAD", "--component", "apps/api", "v1.0.0")
    assert result.returncode == 2
    assert "apps/api/" in result.stderr


def test_an_unknown_target_is_an_error(repo):
    _commit(repo, {"a": "x"})
    result = _run(repo, "--target", "nope", "v1.0.0")
    assert result.returncode == 2
    assert "nope" in result.stderr
