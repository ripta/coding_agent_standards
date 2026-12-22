#!/usr/bin/env python3
"""Run a protocol's optional hooks for one event. Shared by the guardian and coordination protocols.

    python3 session_hooks.py run PROTOCOL EVENT < payload.json

PROTOCOL is `guardian` or `coordination`. EVENT is `start` or `stop`. No other protocol is accepted.

Hooks are executables in ~/.config/coding_agent_standards/<protocol>-hooks/<event>/. They run in
name order. Files that start with a dot, and files that are not executable, are skipped. A missing
directory means no hooks, which is the usual case. Each hook gets the payload as one JSON object
on stdin. Each protocol builds its own payload, so one protocol's hooks never see the other's.

A failing hook never stops the session. The result is JSON on stdout, one item per hook with its
exit status and output. The exit status is 1 only for a usage error or an unreadable payload.

`guardian_hooks.py` and `coordination.py` import this module. They are the entry points sessions
call. `detach` starts a command in a new session, so the host cannot kill it with SessionEnd's
process group when its budget runs out.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

PROTOCOLS = ("guardian", "coordination")
EVENTS = ("start", "stop")
HOOK_TIMEOUT = 30


def hooks_dir(protocol: str, event: str) -> Path:
    if protocol == "guardian":
        return Path.home() / ".config" / "coding_agent_standards" / "guardian-hooks" / event
    if protocol == "coordination":
        return Path.home() / ".config" / "coding_agent_standards" / "coordination-hooks" / event
    raise ValueError(f"unknown protocol {protocol!r}: expected one of {', '.join(PROTOCOLS)}")


def hooks(protocol: str, event: str) -> list[Path]:
    directory = hooks_dir(protocol, event)
    if not directory.is_dir():
        return []

    found = []
    for path in sorted(directory.iterdir()):
        if path.name.startswith("."):
            continue
        if path.is_file() and os.access(path, os.X_OK):
            found.append(path)
    return found


def run_hooks(protocol: str, event: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    text = json.dumps(payload)

    results = []
    for hook in hooks(protocol, event):
        try:
            proc = subprocess.run(
                [hook], input=text, capture_output=True, text=True, timeout=HOOK_TIMEOUT
            )
            results.append({
                "hook": str(hook),
                "status": proc.returncode,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
            })
        except subprocess.TimeoutExpired:
            results.append({"hook": str(hook), "status": None, "error": f"timed out after {HOOK_TIMEOUT}s"})
        except OSError as e:
            results.append({"hook": str(hook), "status": None, "error": str(e)})
    return results


def detach(argv: list[str], log: Path) -> None:
    """Start argv in a new session and return at once, with its output in log.

    The log is mode 0600. Raises OSError when the log cannot be opened or the command cannot start.
    """
    log.parent.mkdir(parents=True, exist_ok=True)

    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=out,
            start_new_session=True,
        )


def main(argv: list[str]) -> int:
    if argv[1:] in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0

    if len(argv) != 4 or argv[1] != "run" or argv[2] not in PROTOCOLS or argv[3] not in EVENTS:
        print(__doc__.strip(), file=sys.stderr)
        return 1

    try:
        payload = json.load(sys.stdin)
    except ValueError as e:
        print(f"session_hooks: unreadable payload: {e}", file=sys.stderr)
        return 1

    if not isinstance(payload, dict):
        print("session_hooks: the payload must be a JSON object", file=sys.stderr)
        return 1

    json.dump(run_hooks(argv[2], argv[3], payload), sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
