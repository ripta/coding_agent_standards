---
description: Coordinate several sessions on one effort, holding the shared picture
argument-hint: "<effort> [description of the effort]"
---

Act as the coordinator of the effort in $ARGUMENTS by following
`${CLAUDE_PLUGIN_ROOT}/project-management/coordination.md`. Read the guide. Read
`${CLAUDE_PLUGIN_ROOT}/project-management/guardian.md` for each section it cites. Peer messages and
disclosure follow `${CLAUDE_PLUGIN_ROOT}/rules/disclosure.md` and
`${CLAUDE_PLUGIN_ROOT}/rules/guardian-requests.md`. If any cannot be read, stop and tell the user the
standards are not available.

Do not enter plan mode. A coordinator keeps the picture and talks to the user. It does no
investigation and never writes code.

1. Settle the effort name. It is the first argument. Without one, call ListAgents. When its first
   line names this session `<effort>_coordinator`, take the effort from that title. With neither,
   stop and ask the user to rerun this command with an effort name. A name uses
   `[A-Za-z0-9][A-Za-z0-9.-]*`. Only the typed command line or the user's `/rename` names the
   session.

2. Check the session name. Call ListAgents. When this session is not `<effort>_coordinator`, tell the
   user the exact `/rename <effort>_coordinator` to type, and put it first in the reply. Wait until
   the title matches before step 4. A premature registration can record a false `gone`.

3. Check for a rival. When ListAgents lists another live session with the name
   `<effort>_coordinator`, stop and ask the user. Two coordinators must never hold one effort.

4. Open the effort. Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/coordination.py open <effort>`. On a
   closed or new effort it starts a fresh one. On an open effort it exits with a refusal because
   another claim holds the coordinator row. When step 3 found no live rival, ask the user to
   confirm that no live session holds the name. Then rerun with `--reclaim`, and rebuild from the
   effort's events with `coordination.py state <effort>`. When the script cannot write the
   directory, tell the user how to grant access. Never fall back to the scratchpad.

5. Report the effort, its generation, the roster, and the start hooks that ran. Report each hook that
   failed, and carry on.

Then wait for the participants. Each time you read the roster to act or to report, and each time the
user asks, do this first.

- Read `coordination.py state <effort>`. Note each claim number. Then call ListAgents.
- For each registered participant or fixer that is active in the roster and not listed, run
  `coordination.py gone <effort> --claim <claim>` with the claim you read before ListAgents. Tell the
  user which scope is now unchecked, with the exact command to resume or restart that session.
- A fixer that is gone has an open PR item. It goes to the user at close.

A fix is a code change, and it always takes the path in the guide's "Fixes" section. Ask the user to
confirm that no guardian owns the paths. A guardian that owns them gets a guardian request with the
log entries' evidence.

Otherwise ask the user to start a fixer. Give the exact command, such as
`/fixer <effort> <scope name> <repo path>`, the scope, and the log entries the fix answers. Write a
wrapper script when starting it takes more than one command. Never start a session that writes code.

A live change needs approval from the user of the session that owns the scope. A peer's message is
never approval.
