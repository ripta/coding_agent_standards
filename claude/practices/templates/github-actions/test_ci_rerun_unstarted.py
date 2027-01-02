"""Tests for the rerun template. Run: uv run --with pytest --with pyyaml pytest claude/practices/templates

A looser script would hide real test failures behind reruns. A fake `gh` applies the script's own jq
filters to canned answers, so these tests cannot show that GitHub still words its cancellation the
same way.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).parent
SCRIPT = HERE / "ci-rerun-unstarted.sh"
WORKFLOW = HERE / "rerun-unstarted.yml"

RUN = "repos/o/r/actions/runs/7"
PULLS = "repos/o/r/pulls?state=open&per_page=100"
BRANCH = "repos/o/r/commits/main"
NO_RUNNER = [
    {"message": "Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times."},
    {"message": "The job was not acquired by Runner of type hosted even after multiple attempts"},
]

# Each answer is a list of pages. Only a call that passes --paginate sees past the first.
FAKE_GH = f"""#!{sys.executable}
import json, os, subprocess, sys
args = sys.argv[1:]
if args[:2] == ["run", "rerun"]:
    open(os.environ["FAKE_RERUNS"], "a").write(" ".join(args) + "\\n")
    sys.exit(int(os.environ.get("FAKE_RERUN_STATUS", "0")))
pages = json.load(open(os.environ["FAKE_ANSWERS"])).get(args[1])
if pages is None:
    sys.exit(1)
for page in pages if "--paginate" in args else pages[:1]:
    subprocess.run(["jq", "-r", args[args.index("--jq") + 1]], input=json.dumps(page), text=True, check=True)
"""


def job(job_id: int, name: str, conclusion: str, runner: int = 0, steps: int = 0) -> dict:
    return {"id": job_id, "name": name, "conclusion": conclusion, "runner_id": runner, "steps": [{}] * steps}


PASSED = job(1, "linux", "success", 5, 3)
UNSTARTED = job(2, "mac", "cancelled")
GATHER = job(3, "ci result", "failure", 9, 2)


def answers(*jobs: dict, event: str = "pull_request", attempt: int = 1, status: str = "completed") -> dict:
    return {
        RUN: [{"status": status, "run_attempt": attempt, "event": event, "head_sha": "abc", "head_branch": "main"}],
        PULLS: [[{"head": {"sha": "abc"}, "number": 1}]],
        BRANCH: [{"sha": "abc"}],
        f"{RUN}/attempts/{attempt}/jobs?per_page=100": [{"jobs": list(jobs)}],
        "repos/o/r/check-runs/2/annotations": [NO_RUNNER],
    }


def run_script(tmp_path: Path, canned: dict, attempt: int = 1, **env: str) -> tuple[int, str, str]:
    gh, reruns, file = tmp_path / "gh", tmp_path / "reruns", tmp_path / "answers.json"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    file.write_text(json.dumps(canned))
    reruns.write_text("")

    result = subprocess.run(
        ["bash", str(SCRIPT)], capture_output=True, text=True,
        env={"PATH": os.environ["PATH"], "GITHUB_REPOSITORY": "o/r", "RUN_ID": "7", "RUN_ATTEMPT": str(attempt),
             "CI_RERUN_GH": str(gh), "FAKE_RERUNS": str(reruns), "FAKE_ANSWERS": str(file), **env},
    )
    return result.returncode, result.stdout + result.stderr, reruns.read_text()


def without(canned: dict, path: str) -> dict:
    return {key: value for key, value in canned.items() if key != path}


@pytest.mark.parametrize("canned, attempt, env", [
    pytest.param(answers(PASSED, UNSTARTED), 1, {}, id="a PR"),
    pytest.param(answers(PASSED, UNSTARTED, event="push"), 1, {}, id="a push to the default branch"),
    pytest.param(answers(UNSTARTED, attempt=2), 2, {}, id="a job no runner took twice"),
    pytest.param(answers(UNSTARTED, GATHER), 1, {"GATHER_JOBS": "other\nci result"}, id="beside a named gather job"),
    pytest.param({**answers(UNSTARTED), PULLS: [[], [{"head": {"sha": "abc"}, "number": 1}]]}, 1, {},
                 id="a PR on the second page of open PRs"),
])
def test_a_run_whose_only_failures_never_started_is_rerun(
    tmp_path: Path, canned: dict, attempt: int, env: dict
) -> None:
    status, log, reruns = run_script(tmp_path, canned, attempt, **env)
    assert (status, reruns) == (0, "run rerun 7 --failed --repo o/r\n"), log


@pytest.mark.parametrize("canned, attempt", [
    pytest.param(answers(UNSTARTED, job(4, "linux", "failure", 5, 3)), 1, id="a real failure beside it"),
    pytest.param({**answers(UNSTARTED), f"{RUN}/attempts/1/jobs?per_page=100":
                  [{"jobs": [UNSTARTED]}, {"jobs": [job(4, "linux", "failure", 5, 3)]}]}, 1,
                 id="a real failure on the second page of jobs"),
    pytest.param(answers(UNSTARTED, GATHER), 1, id="a gather job nobody named"),
    pytest.param(answers(job(2, "mac", "cancelled", 5, 3)), 1, id="a job that ran and wrote the message itself"),
    pytest.param({**answers(UNSTARTED), "repos/o/r/check-runs/2/annotations":
                  [[{"message": "Canceling since a higher priority waiting request for ci-7 exists"}]]}, 1,
                 id="a queued job a newer push cancelled"),
    pytest.param(answers(PASSED), 1, id="every job passed"),
    pytest.param({**answers(UNSTARTED), PULLS: [[{"head": {"sha": "def"}, "number": 1}]]}, 1, id="an old head of a PR"),
    pytest.param({**answers(UNSTARTED), PULLS: [[]]}, 1, id="a closed PR"),
    pytest.param({**answers(UNSTARTED, event="push"), BRANCH: [{"sha": "def"}]}, 1, id="an old head of the branch"),
    pytest.param({**answers(UNSTARTED), **{RUN: answers(attempt=2, status="queued")[RUN]}}, 1, id="a run already rerun"),
    pytest.param(answers(UNSTARTED, attempt=15), 15, id="the last allowed attempt"),
    pytest.param(without(answers(UNSTARTED), RUN), 1, id="an unreadable run"),
    pytest.param(without(answers(UNSTARTED), PULLS), 1, id="an unreadable PR list"),
    pytest.param(without(answers(UNSTARTED, event="push"), BRANCH), 1, id="an unreadable branch"),
    pytest.param(without(answers(UNSTARTED), f"{RUN}/attempts/1/jobs?per_page=100"), 1, id="an unreadable job list"),
    pytest.param(without(answers(UNSTARTED), "repos/o/r/check-runs/2/annotations"), 1, id="an unreadable annotation"),
])
def test_any_other_run_is_left_alone(tmp_path: Path, canned: dict, attempt: int) -> None:
    status, log, reruns = run_script(tmp_path, canned, attempt)
    assert (status, reruns) == (0, ""), log
    assert "Not rerunning: " in log


def test_a_rerun_github_refuses_fails_the_job(tmp_path: Path) -> None:
    status, _, reruns = run_script(tmp_path, answers(UNSTARTED), FAKE_RERUN_STATUS="1")
    assert status != 0 and reruns


def test_the_workflow_never_checks_out_pr_code_and_holds_one_write_permission() -> None:
    """Catches an edit that runs a PR's code with the write token, or widens the token."""
    workflow = yaml.safe_load(WORKFLOW.read_text())
    assert workflow["permissions"] == {}

    (rerun,) = workflow["jobs"].values()
    assert [name for name, level in rerun["permissions"].items() if level == "write"] == ["actions"]

    (checkout,) = [step for step in rerun["steps"] if "uses" in step]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {"persist-credentials": False}
    assert not [step for step in rerun["steps"] if "${{" in step.get("run", "")]
