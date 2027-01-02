---
name: branch-sweep
description: |
  Sweep a repo's landed branches, local and on every remote. Deletes the ones clearly merged, checks the rest until each
  has a verdict backed by evidence, and reports what has not landed. Triggers: "clean up merged branches", "which
  branches have landed", "delete old branches", "prune stale branches". DO NOT trigger on: landing a branch (use
  land-branch), or listing the next chunk to merge (use next-pr).
argument-hint: "[report]"
allowed-tools: Bash, Read, Glob, Grep, AskUserQuestion, mcp__cg__cg_run, mcp__cg__cg_wait
---

You find the branches whose work has landed on the mainline, delete those that may go, and say what the others still
hold. A branch has landed or it has not. Never report one as "probably landed" or "not checked".

The user's request to run this skill authorizes deleting the `clear` branches below. It authorizes no other deletion.
When the request says `report`, or asks only which branches have landed, delete nothing.

## Script

`${CLAUDE_SKILL_DIR}/../../scripts/branch_sweep.py` does the deterministic parts and prints JSON:

- `branch_sweep.py scan` fetches and prunes every remote, then judges every branch. It deletes none
- `branch_sweep.py delete --clear` deletes every branch whose action is `delete`
- `branch_sweep.py delete --approved REF@SHA ...` deletes the branches the user approved, at the tips they approved

The script needs the network, `gh`, and writes to `.git/config`. The Bash sandbox blocks all three. Run it through
`cg_run`, which runs outside the sandbox. When cg is unavailable, run it through Bash with the sandbox disabled. Run
every other command one at a time, per `${CLAUDE_SKILL_DIR}/../../rules/shell-discipline.md`.

Never delete a branch with `git branch -D` or `git push --delete` here. The script pins each deletion to the tip it
judged, so a commit pushed in between survives. "Deleting a Merged Branch" in
`${CLAUDE_SKILL_DIR}/../../practices/agent-branches.md` covers a single merged branch.

## Step 1: Scan

Run `branch_sweep.py scan`. An error that says the base repo is not settled names what to ask the user. Each branch has
a `verdict`, and its `evidence`:

- `clear`: the tip is an ancestor of the mainline, or is the exact head of a PR that merged into it
- `proven`: every commit has an equal patch on the mainline or is empty, or merging the branch would change nothing
- `unsettled`: neither holds. `unlanded` lists the commits to explain

A branch with any `keep` reason is never deleted, whatever its verdict. The reasons are a default, protected, or
long-lived branch, an open PR, a worktree that holds it, a remote branch that nothing shows is the user's, and a
question GitHub did not answer. Never work around one. `git-workflow.md` "Branches the Agent Owns" still covers every
branch this skill does not delete.

## Step 2: Delete the clear ones

Run `branch_sweep.py delete --clear`. It judges every branch again first. Exit status 3 means that some deletions were
refused. Each one is in `refused` with its reason. Do not retry a refused deletion another way.

## Step 3: Settle the unsettled ones

Work through every `unsettled` branch, the kept ones included. Stop at the first check that settles all of its
`unlanded` commits:

1. **Nothing like it on the mainline.** Look for each commit's subject and its changed lines on the mainline, such as
   with `git log -S`. Work that appears nowhere has not landed
2. **A PR that closed.** A closed PR can have landed through another one, as dependency bumps often do. Compare the
   change itself with the mainline, not the PR's state
3. **Landed with other lines around it.** Run `git range-diff <old-base>..<branch> <landed-base>..<landed-tip>`. Bound
   both ranges to the work. `git range-diff main...branch` buries the answer in unrelated commits. A `!` pair that
   differs only in context lines landed
4. **Reshaped before it landed.** For a backup branch or one with `fixup!` commits, diff its tree against the tree of
   the commit that landed the work: `git diff <landed-tip> <branch>`. Explain every line that remains

Read each difference that remains. A difference in behavior means that part has not landed. Then give a verdict:

- **landed**: every commit is accounted for, with the commit on the mainline that holds it
- **not landed**: nothing of it is on the mainline
- **partly landed**: name the commits or lines that are missing
- **unresolved**: only when a check cannot run or cannot decide. Name the check, and the exact lines in question

Many branches can share one answer. Judge a branch once, and apply the verdict to every ref with the same tip.

## Step 4: Ask once

Show the report first. Then put every branch that could go into one AskUserQuestion call: those whose action is `ask`,
and the unsettled ones you found `landed` that have no `keep` reason. Skip the question when there are none.

- Ask whether to delete them, naming each branch and where it is. Recommend deleting when all are proven
- Offer deleting all of them, deleting only the `proven` ones, and keeping them all
- Never offer a branch that is not landed, partly landed, or unresolved

Run `branch_sweep.py delete --approved` with the approved refs, each at the SHA the scan gave. A branch that moved since
the scan is refused. Judge it again before asking about it again.

## Report

Two tables, then the loose ends:

- **Deleted**: branch, where it was, the evidence, and the old tip. `git branch <name> <old tip>` restores one while the
  commit is still in the clone
- **Kept**: branch, where it is, the verdict, what has not landed, and the `keep` reasons
- Each remote in `unreachable`. Its branches were not swept
- Each ref in `pruned`, with its tip. Someone else deleted that branch on the remote
- Each `leftover_config`, with the command that removes it
