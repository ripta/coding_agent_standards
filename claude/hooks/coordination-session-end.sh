#!/bin/bash
# SessionEnd hook: write a coordination session's `leave` and run its stop hooks when the session
# ends. coordination.py records every claim under the session's ID, in coordination/_by-session/,
# apart from the guardian's records. Every other session has no record, so this exits before it
# starts Python.
#
# SessionEnd gets a 1.5s budget, and a plugin hook's timeout cannot raise it. `end --detach` returns
# at once and does the work in a new session. A held lock then delays only that process, never
# this hook. The detached process writes its output to stop-<claim>.log in the effort's generation
# directory. A crash or kill may skip SessionEnd. The coordinator's `gone` event covers that case.

INPUT=$(cat)
SESSION_ID=$(echo "$INPUT" | jq -r '.session_id // empty')
if [[ ! "$SESSION_ID" =~ ^[A-Za-z0-9-]+$ ]]; then
  exit 0
fi

RECORD="$HOME/.local/state/coding_agent_standards/coordination/_by-session/$SESSION_ID"
if [[ ! -f "$RECORD" ]]; then
  exit 0
fi

SCRIPT="$(cd "$(dirname "$0")/.." && pwd)/scripts/coordination.py"
python3 "$SCRIPT" end --session-id "$SESSION_ID" --detach >/dev/null 2>&1
exit 0
