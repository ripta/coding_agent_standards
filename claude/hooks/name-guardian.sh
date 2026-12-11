#!/bin/bash
# UserPromptSubmit hook for guardian sessions. It does one of two jobs per prompt.
#
# When the prompt invokes /guardian with a domain name as its first argument, it names the session
# `<domain name>_guardian`. Invoking the command is the intent to rename, so this replaces any
# custom title the session already has. The hook sees the line as typed, before the command
# expands. A first argument that looks like a path is a checkout, not a domain name, so the session
# is left alone. The guardian then stops and asks the user to rerun /guardian with a domain name.
#
# Otherwise, when the session's title is `<domain name>_guardian` and Starting has not run in it,
# it tells the session to run Starting before it handles the prompt. A user's /rename names a
# guardian without starting one, and requestors route by that name at once. `guardian_hooks.py
# start` records the domain under the session's ID in guardians/by-session/, so a missing record,
# or one for another domain, means Starting has not run. The prompt is never blocked, since it may
# be a peer's request.
#
# This hook and the user's /rename are the only ways to name a session. The session cannot.

INPUT=$(cat)
PROMPT=$(echo "$INPUT" | jq -r '.prompt // empty')
CURRENT=$(echo "$INPUT" | jq -r '.session_title // empty')
SESSION_ID=$(echo "$INPUT" | jq -r '.session_id // empty')

INVOKE='^[[:space:]]*/(coding-standards:)?guardian([[:space:]]+([A-Za-z0-9][A-Za-z0-9._-]*))?([[:space:]]|$)'
if [[ "$PROMPT" =~ $INVOKE && -n "${BASH_REMATCH[3]}" ]]; then
  TITLE="${BASH_REMATCH[3]}_guardian"
  if [[ "$CURRENT" == "$TITLE" ]]; then
    exit 0
  fi

  jq -cn --arg title "$TITLE" '{hookSpecificOutput: {hookEventName: "UserPromptSubmit", sessionTitle: $title}}'
  exit 0
fi

if [[ ! "$CURRENT" =~ ^([A-Za-z0-9][A-Za-z0-9._-]*)_guardian$ ]]; then
  exit 0
fi
NAME="${BASH_REMATCH[1]}"

if [[ ! "$SESSION_ID" =~ ^[A-Za-z0-9-]+$ ]]; then
  exit 0
fi

RECORD="$HOME/.local/state/coding_agent_standards/guardians/by-session/$SESSION_ID"
if [[ -f "$RECORD" && "$(head -n 1 "$RECORD")" == "$NAME" ]]; then
  exit 0
fi

CONTEXT="This session is ${CURRENT}, but its guardian Starting steps have not run in it."
CONTEXT+=" Other sessions send requests to it by that name."
CONTEXT+=" Before handling this prompt, act on /coding-standards:guardian ${NAME}."
CONTEXT+=" Run every Starting step, including the rival check and the start hooks, then handle the prompt."

jq -cn --arg context "$CONTEXT" '{hookSpecificOutput: {hookEventName: "UserPromptSubmit", additionalContext: $context}}'
exit 0
