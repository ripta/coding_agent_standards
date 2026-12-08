#!/usr/bin/env python3
"""PreToolUse hook: in plan mode, deny the shell calls that would stop for a permission prompt.

Plan mode has no classifier. It approves a Bash call only when it can show each subcommand is
read-only, and it cannot show that for a command that assigns a variable, expands one, substitutes
a command, or loops. Those calls prompt the user every time. Every cg tool prompts every time too,
not only cg_run, since plan mode ignores an allow rule for them.

A denial costs the agent one retry with literal paths. A prompt costs the user. So the check leans
toward denying: it is a regex scan with single-quoted text removed, not a shell parser.

Every other permission mode passes untouched. An error exits 0 with no output, which lets the call
through to the normal permission check. Failing open here costs at most the prompt this hook exists
to save.
"""

from __future__ import annotations

import json
import re
import sys

CG_PREFIX = "mcp__cg__"

# Command position: the start of the text, or after a separator, a subshell, or a brace group.
START = r"(?:^|[;&|(){}\n]|\b(?:then|do|else)\b)\s*"

PATTERNS = (
    ("assigns a variable", re.compile(START + r"(?:(?:export|local|declare|readonly)\s+)?[A-Za-z_][A-Za-z0-9_]*\+?=")),
    ("expands a variable or substitutes a command", re.compile(r"\$[A-Za-z_{(0-9@*#?!$-]|`")),
    ("loops or defines a function", re.compile(START + r"(?:(?:for|while|until|select|function)\s|[A-Za-z_][A-Za-z0-9_]*\s*\(\)\s*\{)")),
)

BASH_REASON = (
    "Plan mode cannot auto-approve this command because it {what}, so it would stop for a "
    "permission prompt. Rewrite it with every path written out in full, such as the plugin root "
    "the coding-standards session-start line names, and run one command per call instead of a "
    "loop. Prefer Read, Grep, or Glob where they fit. See rules/shell-discipline.md \"Plan Mode\"."
)

CG_REASON = (
    "Plan mode prompts for every cg call, and an allow rule does not change that. Use Read, Grep, "
    "or Glob, or one Bash command with literal paths and no variables, substitutions, or loops. "
    "See rules/shell-discipline.md \"Plan Mode\"."
)


def strip_single_quotes(command: str) -> str:
    """Drop single-quoted spans, whose text the shell never expands, such as an awk program."""
    return re.sub(r"'[^']*'", "''", command)


def reason_for(payload: dict) -> str | None:
    if payload.get("permission_mode") != "plan":
        return None

    tool = payload.get("tool_name")
    if isinstance(tool, str) and tool.startswith(CG_PREFIX):
        return CG_REASON
    if tool != "Bash":
        return None

    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str):
        return None

    text = strip_single_quotes(command)
    for what, pattern in PATTERNS:
        if pattern.search(text):
            return BASH_REASON.format(what=what)
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        reason = reason_for(payload) if isinstance(payload, dict) else None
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
