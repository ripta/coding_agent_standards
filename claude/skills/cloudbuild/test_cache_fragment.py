"""Tests for the dependency cache steps in templates/fragments.yaml.

Each test runs a step's own script against a fake gsutil. The fake prints messages recorded from real
gsutil runs, so these tests cannot show that a future gsutil keeps the same wording.
"""

from __future__ import annotations

import os
import re
import subprocess
import tarfile
from pathlib import Path

import pytest
import yaml

FRAGMENTS = Path(__file__).parent / "templates" / "fragments.yaml"

MISSING_OBJECT = "CommandException: No URLs matched: gs://bucket/app/cache-key.tar.gz"
MISSING_BUCKET = "BucketNotFoundException: 404 gs://bucket bucket does not exist."
DENIED = "ServiceException: 401 Anonymous caller does not have storage.objects.get access"

FAKE_GSUTIL = """\
#!/bin/bash
echo "$*" >> "$FAKE_LOG"

if [[ "$*" == *stat* ]]; then
  exit 1
fi

if [[ -n "$FAKE_ERROR" ]]; then
  echo "$FAKE_ERROR" >&2
  exit 1
fi

if [[ "$2" == gs://* ]]; then
  cp "$FAKE_ARCHIVE" "$3"
fi
"""


def step_script(step_id: str) -> str:
    text = FRAGMENTS.read_text()
    start = text.index("  - id: Restore-Cache")
    steps = yaml.safe_load(text[start : text.index("# Requires", start)])

    return next(step["args"][1] for step in steps if step["id"] == step_id)


def substitute(script: str, values: dict[str, str]) -> str:
    """Resolve substitutions the way Cloud Build does. An unset one becomes empty, and $$ becomes $."""

    def resolve(match: re.Match[str]) -> str:
        if match.group(0) == "$$":
            return "$"
        return values.get(match.group(1) or match.group(2), "")

    return re.sub(r"\$\$|\$\{(_?[A-Z][A-Z0-9_]*)\}|\$(_?[A-Z][A-Z0-9_]*)", resolve, script)


@pytest.fixture
def run_step(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "Cargo.lock").write_text("lock\n")
    (workspace / "rust-toolchain.toml").write_text("toolchain\n")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gsutil").write_text(FAKE_GSUTIL)
    (bin_dir / "gsutil").chmod(0o755)

    cached = tmp_path / "cached-file"
    cached.write_text("cached\n")
    archive = tmp_path / "archive.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(cached, arcname=".cargo-home/cached-file")

    log = tmp_path / "gsutil.log"
    log.touch()

    def run(step_id: str, error: str = "", **values: str):
        script = substitute(step_script(step_id), {"_CACHE_BUCKET": "gs://bucket/app", **values})
        result = subprocess.run(
            ["bash", "-c", script.replace("/workspace", str(workspace))],
            cwd=workspace,
            env={
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "FAKE_LOG": str(log),
                "FAKE_ERROR": error,
                "FAKE_ARCHIVE": str(archive),
            },
            capture_output=True,
            text=True,
        )
        return result, workspace, log.read_text()

    return run


def test_restore_unpacks_a_cache_it_can_read(run_step):
    result, workspace, _ = run_step("Restore-Cache")

    assert result.returncode == 0
    assert (workspace / ".cargo-home" / "cached-file").read_text() == "cached\n"
    assert "WARNING" not in result.stdout


def test_restore_treats_a_missing_object_as_a_first_build(run_step):
    result, _, _ = run_step("Restore-Cache", error=MISSING_OBJECT)

    assert result.returncode == 0
    assert "No cache for key" in result.stdout
    assert "WARNING" not in result.stdout


@pytest.mark.parametrize("error", [DENIED, MISSING_BUCKET])
def test_restore_warns_and_builds_cold_when_it_cannot_read_the_bucket(run_step, error):
    result, _, _ = run_step("Restore-Cache", error=error)

    assert result.returncode == 0
    assert "WARNING" in result.stdout
    assert error in result.stdout
    assert "No cache for key" not in result.stdout


@pytest.mark.parametrize(
    ("values", "saves"),
    [
        ({"BRANCH_NAME": "main"}, True),
        ({"BRANCH_NAME": "main", "_PR_NUMBER": "12"}, False),
        ({"BRANCH_NAME": "topic", "_PR_NUMBER": "12"}, False),
        ({"TAG_NAME": "v1.2.0"}, False),
    ],
    ids=["default-branch", "pr-from-a-fork-main", "pr", "tag"],
)
def test_only_a_default_branch_build_saves(run_step, tmp_path, values, saves):
    (tmp_path / "workspace" / ".cargo-home").mkdir()

    result, _, log = run_step("Save-Cache", **values)

    assert result.returncode == 0, result.stderr
    assert ("gs://bucket/app/cache-" in log) == saves
