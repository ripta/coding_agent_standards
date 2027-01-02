# Agent Branch Procedure

Procedure for a branch the agent owns, and for dropping snip commits. `rules/git-workflow.md` holds the rules for both.
Its "Branches the Agent Owns" says which branches are agent-owned, and how to create, rebase, and push one. Its "Snip
Commits" says what a snip is, and when to drop one.

## Naming a Branch

Name an agent-owned branch with the repo's branch prefix, then its parts, such as a topic and a batch. The prefix is
`agent/` unless `~/.config/coding_agent_standards/branches.json` saves another for the base repo. Set one when the
project names branches another way, or when the host rejects `agent/` names. One such host has a ruleset that forbids
any slash in a branch name. The prefix ends with its separator, and the same character joins the parts. `agent/`
names `agent/<topic>/<batch>`, and `me.agent.` names `me.agent.<topic>.<batch>`. `pr_watch.py preflight` reports the
prefix as `branches.prefix`, and the key it is saved under as `branches.key`. It also names each ruleset that would
reject a branch named with it.

## Parallel Row Branches

A `/work-queue` run may give a parallel row its own agent-owned branch in a worktree. It never pushes that branch. It
rebases the branch onto the checked-out branch, then fast-forwards the checked-out branch to it. The plan the user
approves authorizes that one fast-forward. It removes the worktree and the branch with the plain commands in
`rules/git-workflow.md` "Worktrees". See `project-management/runs.md` "Parallel Rows".

## Deleting a Merged Branch

Once an agent-owned branch's PR has merged, or its work is confirmed on the target, delete it with `git branch -D`. A
squash merge stops `git branch -d` from seeing the work, so the merge record is the evidence. Delete the remote branch
too.

## Dropping Snips

`scripts/snips.py` in the plugin lists the snips on a range, and drops them. Run it as
`python3 <root>/scripts/snips.py`, where `<root>` is the plugin root that the `coding-standards:` line at session start
names. Do not build the path from the `coding-standards-current` link.

`snips.py list --base <base>` reports the snips, the redundant ones, and any commit with the snip subject that is not
empty. `snips.py drop --base <base> --redundant` drops the redundant snips from the checked-out branch, and `--all`
drops every snip. `<base>` must be an ancestor of HEAD, such as the commit the rebase just moved onto. A drop leaves the
tip's tree unchanged. When it reports `tree_matches` false, stop and tell the user. `drop` refuses a range with merge
commits.
