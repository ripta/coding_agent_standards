#!/usr/bin/env python3
"""Write a marker file when a PR build already passed on exactly the files a main commit holds.

    python3 ci/already_tested.py --repo OWNER/NAME --sha SHA --check NAME --app ID --marker FILE

A PR build tests the PR's own head. A merge can still hold files that no build saw, when another PR
merged first or when someone bypassed the PR. So the marker is written only when the commit merged a
PR, the PR's head has the same tree, and the named check from the named app passed on that head.

Anything else leaves no marker, and the build runs in full. That covers an API that cannot be read.
The API is read without a login, which works only while the repository is public.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any, Callable


def get(path: str) -> Any:
    request = urllib.request.Request("https://api.github.com" + path,
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "ci"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def tested_by(get: Callable[[str], Any], repo: str, sha: str, check: str, app: int) -> int | None:
    """Return the number of the PR whose passing build covers `sha`, or None."""
    commits = f"/repos/{repo}/commits"
    tree = get(f"{commits}/{sha}")["commit"]["tree"]["sha"]

    for pr in get(f"{commits}/{sha}/pulls"):
        if not pr["merged_at"] or pr["merge_commit_sha"] != sha:
            continue
        head = pr["head"]["sha"]
        if get(f"{commits}/{head}")["commit"]["tree"]["sha"] != tree:
            continue

        # The API returns only the latest run of each check by default, so a rerun replaces the run before it.
        runs = [r for r in get(f"{commits}/{head}/check-runs?per_page=100")["check_runs"]
                if r["name"] == check and r["app"]["id"] == app]
        if runs and all(r["status"] == "completed" and r["conclusion"] == "success" for r in runs):
            return pr["number"]
    return None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for flag in ("--repo", "--sha", "--check", "--marker"):
        parser.add_argument(flag, required=True)
    parser.add_argument("--app", required=True, type=int)
    args = parser.parse_args(argv)

    try:
        number = tested_by(get, args.repo, args.sha, args.check, args.app)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"Running every check: cannot tell whether a PR tested this commit ({type(e).__name__}: {e})")
        return 0

    if number is None:
        print("Running every check: no PR build passed on exactly these files")
        return 0
    print(f"Skipping the checks: PR #{number} passed on exactly these files")
    Path(args.marker).touch()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
