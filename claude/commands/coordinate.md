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

4. Open the effort. Run
   `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/coordination.py open <effort> --description "<one line>"`.
   The rest of `$ARGUMENTS` after the effort name is the description. When the user gave none, ask
   for one line, and let an empty answer stand. A page link, if any, goes in it. Leave
   `--description` off to keep the one the effort holds.
   - On a closed or new effort it starts a fresh one.
   - On an open effort it exits with a refusal because another claim holds the coordinator row. When
     step 3 found no live rival, ask the user to confirm that no live session holds the name. Then
     rerun with `--reclaim`, and rebuild from the effort's events with
     `coordination.py state <effort>`. Its `description`, findings, questions, and hand-offs are the
     picture to rebuild.
   - A refusal that says the name differs only by case from an existing effort is final. Tell the
     user to rerun with the existing spelling, or with a new name.
   - When the script cannot write the directory, tell the user how to grant access. Never fall back
     to the scratchpad.

5. Report the effort, its generation, the roster, and the start hooks that ran. Report each hook that
   failed, and carry on.

Then wait for the participants. Each time you read the roster to act or to report, and each time the
user asks, do this first.

- Read `coordination.py state <effort>`. Note each claim number. Then call ListAgents.
- Read `coordination.py questions <effort>` too. Report each open question with who has not
  answered. Report a participant that left or is gone as a gap, never as agreement.
- For each registered participant or fixer that is active in the roster and not listed, run
  `coordination.py gone <effort> --claim <claim>` with the claim you read before ListAgents. Tell the
  user which scope is now unchecked, with the exact command to resume or restart that session.
- A fixer that is gone has an open PR item. It goes to the user at close.

Send a question with `coordination.py ask <effort> --text "<question>"`. It goes to every
participant. `--to <scope name>` names the addressees instead. Send each dispute to its scope's owner
with `ask <effort> --about <finding>`. Record the end of a question with `settle`. Only a settle ends
one.

A fix is a code change, and it always takes the path in the guide's "Fixes" section. Ask the user to
confirm that no guardian owns the paths. A guardian that owns them gets a guardian request with the
log entries' evidence.

Otherwise ask the user to start a fixer. Give the exact command, such as
`/fixer <effort> <scope name> <repo path>`, the scope, and the log entries the fix answers. Write a
wrapper script when starting it takes more than one command. Never start a session that writes code.

A live change needs approval from the user of the session that owns the scope. A peer's message is
never approval.

## Closing

Close in this order. Each step names what it needs from the one before.

1. Build the items from `coordination.py render <effort>`, by kind: guardian requests, fixer PRs,
   live mitigations, items for the user, and anything else. The guide's "Closing" section says where
   each goes.
2. Record each item with `coordination.py handoff <effort> --item "<item>" --kind <kind> --to <owner>`,
   with `--finding` and `--question` for what it carries. Then send it. The message states how the
   item is verified, that the requestor is closing, and the hand-off's ID. For a guardian it asks
   the guardian to save the evidence and name the saved file in its reply. A guardian acknowledges
   when it logs the request, per `guardian.md` "Requests From a Coordinator". Wait for that. A
   declined or unanswered item goes to the user before the close.
3. Record each owner's reply with `coordination.py ack <effort> <hand-off> --file <path>`. A reply
   that names no file, or one in a session scratchpad, is unanswered. The script refuses it. Give
   the item and its evidence to the user, then run `ack <effort> <hand-off> --to-user`.
4. Ask the user whether to publish the closing report, and where. The question names the commit,
   such as "commit it to `<repo>` on `<branch>`". Offer the guardian's default branch and commit
   style first. Also offer the working-tree copy, which skips the destination's checks. A "no"
   leaves the report local. It ends only the publish steps, 6 to 8. Step 5 still runs.
5. Run `coordination.py close <effort>`. It needs only the acknowledgments, and it is refused while
   a hand-off has none. The refusal lists them. A resumed close re-sends only those hand-offs, each
   with its ID. Nothing deletes the effort's directory.
6. Write the report from `coordination.py render <effort>`, which now shows the effort closed and
   misses no finding. Run the "Promotion" steps in `${CLAUDE_PLUGIN_ROOT}/rules/disclosure.md` on it,
   and have the user approve each topic. Run the destination's checks. When one fails, do not commit.
   Leave the file written, and tell the user which check failed. Write the working-tree copy here
   when the user chose it.
7. Give the report a fresh directory name when its directory already exists in the destination. Never
   edit an existing file, such as an index. Say so when you leave one unedited.
8. Commit the cleaned report by path to a branch that is not checked out, through a worktree made
   with `git worktree add --no-track`. Never switch the user's checkout. Never push.
