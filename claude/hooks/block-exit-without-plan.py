#!/usr/bin/env python3
"""PreToolUse hook: deny ExitPlanMode while the session's plan file is missing or blank.

Claude Code accepts ExitPlanMode with no plan file and asks the user to approve an empty plan. That
happens when a session sends the plan write and the exit in one response. A refused write does not
cancel the exit. See bugs/20261219-exit-plan-mode-accepts-missing-plan.md in the standards repo.

Claude Code copies the plan into tool_input when the file exists, and sends an empty tool_input when it
does not. An empty tool_input alone is no proof, since another version may never copy the plan. So the
hook takes the path from the transcript and checks the file before it denies.

A wrong denial would trap the session in plan mode. When the path is unknown, or anything fails, the
call goes through. The hook cannot see a failed rewrite that leaves an older plan on disk.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REASON = (
    "The plan file {path} is missing or empty, so the user would be asked to approve nothing. An "
    "earlier write to it probably failed. Write the full plan there as literal text, with no "
    "variables or string methods. Confirm that the write succeeded, then call ExitPlanMode in a "
    "later response."
)


def plan_path_from_transcript(transcript: str) -> str | None:
    """Return the plan path the session was last given, from its plan mode attachments."""
    found = None
    with open(transcript, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if "planFilePath" not in line:
                continue

            try:
                row = json.loads(line)
            except ValueError:
                continue

            attachment = row.get("attachment") if isinstance(row, dict) else None
            path = attachment.get("planFilePath") if isinstance(attachment, dict) else None
            if isinstance(path, str) and path:
                found = path
    return found


def reason_for(payload: dict) -> str | None:
    if payload.get("tool_name") != "ExitPlanMode" or payload.get("permission_mode") != "plan":
        return None

    tool_input = payload.get("tool_input") or {}
    plan = tool_input.get("plan")
    if isinstance(plan, str) and plan.strip():
        return None

    path = tool_input.get("planFilePath") or plan_path_from_transcript(payload["transcript_path"])
    if not path:
        return None

    file = Path(path)
    if file.exists() and file.read_text(encoding="utf-8", errors="replace").strip():
        return None
    return REASON.format(path=path)


def main() -> int:
    try:
        reason = reason_for(json.load(sys.stdin))
    except Exception:
        return 0

    if reason:
        json.dump(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            },
            sys.stdout,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
