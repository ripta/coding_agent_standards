---
name: merge-fix-loop
description: |
  Drive a branch to merged. Pushes an agent-owned branch, opens a PR, enables
  auto-merge, then loops: waits on CI, triages and fixes failures, triages and
  answers review comments, until the PR merges or the time budget runs out.
  Triggers: "merge-fix loop", "get this PR merged", "babysit this PR",
  "push this and keep fixing until it merges". DO NOT trigger on: a one-off CI
  diagnosis (use debug-ci), writing a PR description only (use pr-description),
  or splitting a long branch into several PRs (use land-branch, which calls
  this skill per batch).
argument-hint: "[PR number | branch] [budget, e.g. 3h]"
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, AskUserQuestion, Agent, Skill, mcp__cg__cg_run, mcp__cg__cg_wait, mcp__cg__cg_list, mcp__cg__cg_cancel, CronCreate, CronList, CronDelete
---

You take one pull request from a branch to merged, and stay with it until it merges. You fix what CI and reviewers
find. You do not wander: every change you push answers a failing check or a review comment on this PR.

`land-branch` runs this loop for each of its batches. When it does, it passes the PR, the worktree, the review policy,
and the budget, so skip any question below that it already answered.

## Branch ownership

You work only on a branch you own. That rule is what lets this loop push without asking each time.

- You own a branch this skill or `land-branch` created in this run, or one recorded in this loop's state file. Every
  other branch is the user's. See "Branches the Agent Owns" in
  `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md`.
- On a branch you own, you may commit, push, rebase onto the base, and delete the branch once its PR merged.
- Never push to, reset, rebase, or delete a branch you do not own. That includes the user's checked-out branch and
  the base branch.
- Never merge the base into the branch. Bring it up to date by rebasing onto the base. Then push it with
  `git push --force-with-lease=<branch>:<sha> <push-remote> refs/heads/<branch>:refs/heads/<branch>`, where `<sha>` is
  the remote head the rebase started from. Never use a bare `--force`. See
  `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md` for why the lease is pinned and the refspec is spelled out.
- `${CLAUDE_SKILL_DIR}/../../practices/agent-branches.md` holds the procedure for naming a branch, deleting it once
  merged, and dropping snips. See its "Naming a Branch", "Deleting a Merged Branch", and "Dropping Snips".

When the target is the user's branch, you do not push it. Create your own branch at the same commit, in its own
worktree, and run the loop there. See Step 3.

## Remotes

A checkout may fetch the base from one remote and push to another. In a fork checkout, `upstream` holds the repo the PR
lands in, and `origin` is the user's fork. `pr_watch.py preflight` names both in its `remotes` block:

- `<mainline-remote>` is `remotes.mainline`. Fetch the base from it, and rebase onto `<mainline-remote>/<base>`
- `<push-remote>` is `remotes.push`. Push your branch to it, read your branch's remote head from
  `<push-remote>/<branch>`, and delete the branch there
- `<head>` is `remotes.head_prefix` followed by the branch, such as `someone:agent/topic` from a fork. Pass it to
  `gh pr create --head`. A bare branch name there names a branch in the base repo, which a fork push never creates

In a checkout with one remote, both remotes are `origin`, and `<head>` is the bare branch.

A fork checkout can land PRs in the parent or in the fork. Preflight's `pr_target` block says which. It is null when no
fork is involved. Its `target` comes from the fork's saved PR target, or from `gh repo set-default`.

Preflight then makes the checkout agree, so `gh pr create` opens in the same repo. It adds and fetches `upstream` for a
parent no remote holds, and runs `gh repo set-default`. Tell the user what `pr_target.changed` lists. When `target` is
null, preflight leaves both remotes null. Ask about the PR target in Step 2.

When preflight leaves a remote null, its `needs` says why. Ask the user in Step 2, and never guess a remote.

## Scripts

`${CLAUDE_SKILL_DIR}/../../scripts/pr_watch.py` does the polling and the GitHub API calls. Use it rather than writing a
poll loop by hand. Its subcommands print JSON:

- `pr_watch.py preflight --base BRANCH` reports gh access, merge settings, required checks and reviews, the CI systems
  the checkout configures, the remotes to fetch from and push to, and a `needs` list of what is missing. It also reports
  the facts stacked PRs depend on: the merge methods the base allows, a merge queue, strict up-to-date branches, and
  whether CI builds PRs against other bases. Its `branches` block gives the prefix for agent-owned branches, and the
  rulesets in `blocked_by` that would reject a branch named with it
- `pr_watch.py snapshot --pr N` prints the PR's state, checks, merge state, and unresolved thread count
- `pr_watch.py watch --pr N --state FILE --timeout SECONDS` waits and prints one JSON line per new event
- `pr_watch.py failures --pr N` lists failing checks, with the Actions run and job, or the Cloud Build build and region.
  Its `never_started` field marks an Actions job that no runner took
- `pr_watch.py threads --pr N` lists unresolved review threads with every comment
- `pr_watch.py reply --thread ID --body-file FILE` replies in a review thread
- `pr_watch.py comment --pr N --body-file FILE` posts a conversation comment
- `pr_watch.py resolve --thread ID` resolves a review thread
- `pr_watch.py wait-job --run ID --job NAME --step NAME --timeout SECONDS` waits for one Actions job, or one step in
  it, to finish. Pass `--sha SHA --workflow NAME` in place of `--run` to wait for the commit's run to start. GitHub
  serves a job's log only once the job ends. To read an early step's log without waiting out a long job, add
  `--cancel`. It cancels the run once the step finishes, and the result carries the `gh run view` command for the log

`gh` reads its credentials from `~/.config/gh`, which the Bash sandbox blocks. Run every `gh` and `pr_watch.py` command
through `cg_run`, which runs outside the sandbox. Run them from the PR's worktree, so `gh` finds the repository. Without
a checkout, pass the global `--repo OWNER/NAME` before the subcommand, as in `pr_watch.py --repo OWNER/NAME snapshot`.
When cg is unavailable, run them through Bash with the sandbox disabled.

`reply` and `comment` add a marker to every body they post. `watch` skips comments that carry it, so the loop's own
replies never wake it. The replies come from the user's `gh` identity, so do not filter comments by author. Always post
through these subcommands, never through `gh pr comment` directly.

## Waiting

Never sit idle with no deadline. Waiting has three limits, nested:

1. **The budget.** A wall-clock deadline for the whole loop, set in Step 2. Record it in the state file as an absolute
   time, so a resumed loop keeps it.
2. **One wait.** Each `watch` call gets `--timeout` set to the smaller of 1500 seconds and the budget left.
   With the margin in item 3, one call stays under the 30-minute ceiling in
   `${CLAUDE_SKILL_DIR}/../../rules/long-waits.md`.
3. **The tool call.** Run `watch` through `cg_run` with `wait_timeout_ms` about 60 seconds above the script's timeout.
   If cg returns `timed_out`, resume it with `cg_wait`, and do not start a second watcher.

Those limits are all timeouts, and a timeout can fail to fire. So keep one heartbeat beside them:

- **Arm it** before the first `watch`, with a recurring timer such as `CronCreate`, about every 20 minutes. Keep one per
  session, however many PRs it watches. On a resume, look for one that is already armed before making another
- **At each beat, check the PR.** Run `pr_watch.py snapshot --pr N`, and compare it with the last beat. Handle anything
  the watcher missed as its event below. When no check changed state across two beats, open the pending job. Compare its
  current step and its elapsed time with earlier runs of that job. Treat one far past its usual time as hung, and handle
  it as "A check failed" says
- **At each beat, check the watcher.** While armed, `watch` rewrites its state file on every poll, 60 seconds apart by
  default. A state file untouched for 5 minutes then means the watcher is dead or hung. Look for its run with `cg_list`
  when cg is available. Stop a hung one, then arm one new `watch` with the same state file
- **At each beat, check the budget.** Stop as "Stopping" says when the deadline has passed
- **Delete it** when the PR merges or closes, or when the loop stops for any reason in "Stopping"

When no timer tool exists, take a snapshot each time a `watch` call returns, and make the same comparison.

`watch` defaults to `--until event`. It exits after the first poll that finds anything to act on, so one tool call is
one wake-up. Act on every event it printed, push once, then arm the next wait. Its events are:

- `check-failed`: a check failed on the current head. It arrives before slower checks finish, so a fix can start early
- `checks-done`: every check on the head finished, with the passed and failed lists
- `no-checks`: the head commit has had no check at all for `--appear-timeout` seconds
- `comment`, `review`: someone else commented, or submitted a review with a body or with changes requested
- `conflict`: the PR no longer merges cleanly into its base
- `behind`: the base has commits the head lacks. It fires once per head. Act on it only when the base requires
  up-to-date branches, or when the caller says to
- `auto-merge-stalled`: the PR sat open and `CLEAN`, with its checks done and auto-merge on, for 5 minutes. GitHub
  sometimes never fires an auto-merge, as after a failed check is rerun to green. A PR in a merge queue never reports it
- `merged`, `closed`: the PR is done, one way or the other
- `timeout`: this wait ended with nothing new. Re-arm while budget remains
- `error`: `gh` failed three polls in a row. Read the message before deciding anything

Keep the state file at `~/.local/state/coding_agent_standards/merge-fix-loop/<owner>-<repo>-<number>.json`. Use the
session scratchpad when that directory cannot be written. The file records what was already reported, so a re-armed or
resumed watch never repeats an event. Record the deadline, the branch, the worktree path, and `merge_into` in a second
file beside it, named with a `.loop.json` suffix in place of `.json`.

`merge_into` is the branch this PR is meant to land in. `land-branch` passes the mainline. A standalone loop sets it to
the PR's base, after the check in Step 1.

## Step 1: Detect, without asking

No question belongs in this step.

1. Resolve the target from `$ARGUMENTS`:
   - A PR number: read it with `pr_watch.py snapshot --pr N`. Its head branch is the branch
   - A branch name, or nothing: use the named branch, or the checked-out branch. Look for an open PR with
     `gh pr list --head <branch> --state open --json number,url,headRepositoryOwner`. Several forks can hold a branch
     of one name. Keep only the PR whose `headRepositoryOwner.login` owns preflight's `remotes.push_repo`, once item 4
     ran preflight
   - A duration such as `3h` or `90m` is the budget
2. Look for this PR's `.loop.json` file. When it exists, this is a resume. Take the branch, worktree, policy, and
   deadline from it, report them in one line, and go to Step 6
3. Decide whether you own the branch, per "Branch ownership"
4. Set `merge_into`. When `land-branch` did not pass it, use the PR's base. Refuse and report when that base is the head
   of another open PR: `gh pr list --head <base> --state open --json number` is not empty. Merging would land this
   PR in that PR's branch, not in the mainline. Run `pr_watch.py preflight --base <merge_into>` and read every entry
   in `needs`. Take the remotes from its `remotes` block, per "Remotes"
5. Read the repository's own guidance on PRs: `CONTRIBUTING.md`, the PR template, and the project's `CLAUDE.md` or
   `AGENTS.md`. Note what it says about review, merge method, and checks
6. Find the local check command. Take the Makefile for the paths the branch changes by the Lookup Rule in
   `${CLAUDE_SKILL_DIR}/../../project-management/tracking.md`, and run each one from the directory that holds it. Prefer
   its `ci` target when it has one, since CI runs the same target. Otherwise use the project's documented test and lint
   commands for those paths
7. Learn who reviews here. Run `gh pr list --state merged --limit 10 --json number,reviews,comments` and note bot
   reviewers and how soon reviews landed. A repo whose PRs get a bot review within minutes is worth waiting for

## Step 2: Ask once, up front

Put every question this run needs into one AskUserQuestion call. Skip any that the arguments, a resume, or
`land-branch` already answered.

- **Review policy**, always, in this order:
  1. "Bots autonomous, humans gated" (recommended): fix, reply to, and resolve bot threads on your own. For a human's
     comment, draft the fix and the reply, and show both to the user before pushing, replying, or resolving
  2. "Everyone autonomous": triage, fix, reply to, and resolve every thread, human or bot
  3. "Fix only, never resolve": push fixes and reply with what changed, but leave every thread for its reviewer to
     resolve. When the base requires resolved threads, this leaves auto-merge waiting on a person
- **Budget**, unless given. Offer 2 hours, 4 hours (recommended), and 8 hours. A repo whose reviews usually take a day
  is a reason to suggest a shorter budget and a re-entry, not a longer wait
- **Credentials**, for each `needs` entry the user must fix. For example, Cloud Build logs need `gcloud auth login`,
  which the user runs as `! gcloud auth login`. Ask before the loop starts, not when the first failure needs the logs
- **Branch prefix**, when preflight's `branches.blocked_by` names a ruleset. Ask for a prefix it allows. Offer the
  project's own branch convention first, when its instructions document one. Save the answer with the Write or Edit
  tool in `~/.config/coding_agent_standards/branches.json`, as `{"repos": {"<branches.key>": {"prefix": "<prefix>"}}}`.
  Keep the file's other entries. Then run preflight again
- **PR target**, when preflight's `pr_target.target` is null. Ask whether PRs land in `pr_target.parent` or in
  `pr_target.fork`, naming both repos. When `needs` reports that the saved target and `gh repo set-default` disagree,
  name both choices. Save the answer with the Write or Edit tool in `~/.config/coding_agent_standards/pr-targets.json`,
  as `{"repos": {"<pr_target.key>": {"target": "parent"}}}` or `"fork"`. Keep the file's other entries. After a
  disagreement, run `gh repo set-default --unset` through `cg_run`. Then run preflight again
- **No CI**, only when preflight found no CI system and the base requires no checks. Offer: merge once local checks pass
  and any required review is in; wait for a review, then merge; or open the PR and stop

Report what detection settled in a line or two, beside the question.

## Step 3: Prepare the branch

1. When you do not own the branch, make one you do. Name it `<prefix><topic>`, where the prefix is preflight's
   `branches.prefix` and the topic is a short kebab-case name for the change. Create it in its own worktree at the
   target commit: `git worktree add --no-track -b <prefix><topic> <toplevel>/.claude/worktrees/<topic> <commit>`, where
   `<toplevel>` is `git rev-parse --show-toplevel` in the user's checkout. A path relative to a subdirectory would put
   the worktree inside it. The user's branch is left as it was. When the repo has submodules, run
   `git submodule update --init --recursive` in the worktree, per "Submodules and Other Repos" in
   `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md`
2. Work only in that worktree from here on. Never touch the user's checkout
3. Drop snip commits, as "Snip Commits" in `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md` defines them. They never go
   into a PR. The base for both commands is `git merge-base <mainline-remote>/<merge_into> HEAD`. In the worktree, run
   `${CLAUDE_SKILL_DIR}/../../scripts/snips.py list --base <base>`. When it finds snips, run
   `snips.py drop --base <base> --all`. Stop and tell the user when the drop fails, reports `tree_matches` false, or
   `list` reports a `not_empty` commit. Drop snips only from a branch that is not pushed yet. When the branch is already
   pushed, or a PR is already open from the user's branch, and it holds snips, stop and tell the user. Never rewrite a
   pushed branch to drop them
4. Run the local check command. When it fails, fix the cause and commit before pushing. Do not open a PR that fails
   locally. A failure that is already on the base is not this PR's. Handle it as "A failure the base already has" says
5. Push with `git push -u <push-remote> refs/heads/<branch>:refs/heads/<branch>`

## Step 4: Open the PR

When a PR is already open, skip to Step 5.

1. Write the title and body by following `${CLAUDE_SKILL_DIR}/../../commands/pr-description.md`, against the base. Write
   the body to a file in the scratchpad
2. Run `gh pr create --base <base> --head <head> --title <title> --body-file <file>`, with `<head>` from "Remotes"
3. Write the `.loop.json` file: PR number, branch, worktree, base, review policy, and deadline

## Step 5: Turn on merging, and confirm the checks

1. When the repo allows auto-merge and preflight reports required checks for `merge_into`, turn auto-merge on now, as
   item 4 says. GitHub holds the PR until they pass, so it can land while this session is away. Otherwise wait for item
   4. With no required checks, or protection preflight could not read, GitHub might merge before any check runs
2. Wait for the first checks: `pr_watch.py watch --pr N --state FILE --timeout T --until checks`. A head that reports no
   check within `--appear-timeout` prints `no-checks`
3. On `no-checks`, compare against the required checks of `merge_into`, as preflight reported them. When it requires
   checks that never appeared, the CI did not trigger. Report it to the user and stop. When nothing is required,
   follow the user's "No CI" answer. A stacked `land-branch` batch waits for its parent instead. See `land-branch`
4. When checks exist, turn on merging if it is not on. Before every merge command here and in Step 6, read the PR's live
   `baseRefName` with `pr_watch.py snapshot`. Act only when it equals `merge_into`. Otherwise do not merge, and do not
   enable auto-merge. `gh pr merge --auto` merges at once on a PR that is already `CLEAN`, so the gate covers it too:
   - When the repo allows auto-merge, run `gh pr merge N --auto --<method> --match-head-commit <sha>`, with the head you
     pushed. With no required checks, or unreadable protection, first wait for a `checks-done` with nothing failed. Use
     the method the repository's guidance names. Otherwise use preflight's `viewerDefaultMergeMethod`, provided the repo
     allows it
   - When the repo does not allow auto-merge, merge with `gh pr merge N --<method>` yourself, only once
     `pr_watch.py snapshot` shows no check pending and `merge_state` `CLEAN`. `UNSTABLE` is also fine when the base has
     required checks and only checks that are not required failed
5. Never merge past a failing required check, a missing required review, or a hold the repository's guidance names

## Step 6: Loop until merged

Arm `pr_watch.py watch --pr N --state FILE --timeout T`, act on what it reports, and arm it again. After every push,
check that auto-merge is still on with `pr_watch.py snapshot`, and turn it on again if a push or a conflict turned it
off. Turn it on only when the PR's `base` equals `merge_into`, per Step 5.

After every push of a fix or a rebase, also run `make clean-oversized` in the worktree, when the project has that
target. Follow "Calling It From a Long Run" in `practices/makefile.md` of the coding standards repo.

### A check failed

1. Run `pr_watch.py failures --pr N`. Handle each job whose `never_started` is `yes` by "A job never started". Its log
   is empty, and `gh run view` still exits 0. For `unknown`, read `never_started_error` and run the command again. Never
   treat an `unknown` job as one that never started. Read the logs of the rest:
   - GitHub Actions: `gh run view <run> --log-failed --job <job>`, through `cg_run`. The captured stdout is the log
   - Cloud Build: follow `${CLAUDE_SKILL_DIR}/../debug-ci/SKILL.md` from its Step 4 to download and analyze the log.
     Skip its plan-mode step. This loop fixes the failure directly
   - Anything else: read the check's details URL. When it needs a login you lack, tell the user and keep handling the
     other events
2. Classify the failure from the log, not from the check's name:
   - **Caused by this PR.** Reproduce it locally with the matching target. Fix the cause. When it is a bug, write the
     regression test first and watch it fail, per `${CLAUDE_SKILL_DIR}/../../rules/work-discipline.md`. Never suppress a
     lint, skip a test, or loosen an assertion to go green
   - **Already failing on the base.** Check the same check on the base's latest commit. When it fails there too, it is
     not this PR's. See "A failure the base already has"
   - **Flaky.** Only with evidence: the same test passes on a rerun with no change, or the log shows a known transient
     such as a registry timeout. Rerun once with `gh run rerun <run> --failed`. A second failure is not flaky.
     Re-arm `watch` with the same state file. A rerun starts its check over on the same head, so `watch` reports its
     `check-failed` and `checks-done` again
   - **Infrastructure or permissions.** A missing secret, quota, or credential. Report it to the user. Do not work
     around it
3. Commit each fix in the worktree with a message that follows the repository's commit style. Commit each path in the
   repo that owns it, per "Submodules and Other Repos" in `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md`. A fix
   inside a submodule is work in another repo. Report it and the repo to the user, and open no PR there. Run the local
   check command, then push

### A job never started

GitHub cancels a hosted-runner job when no runner takes it in time, and never retries it. macOS runners are the usual
case. The failure says nothing about the PR, so it is not flaky and has no one-rerun limit. It can happen many times in
a row.

1. Handle any other failure in the same run first. A fix you push starts every job over, so these need no rerun. A job
   that only gathers the other jobs' results fails because of them, and is not another failure
2. Wait until the whole run has finished. GitHub refuses to rerun a run that is still going
3. Look in `.github/workflows/` on the default branch for a workflow that runs on `workflow_run` and reruns such jobs.
   When there is one, let it act. Rerun the jobs yourself only when no new attempt has appeared 5 minutes after the run
   finished
4. Otherwise run `gh run rerun <run> --failed`
5. Re-arm `watch` with the same state file, as for a flaky rerun

Repeat until the jobs start or the budget runs out. GitHub allows 50 reruns of one run, and none more than 30 days after
its first attempt. When it refuses, report that and keep handling the other events.

### A failure the base already has

Landing the PR is the task, so a failure that blocks it is part of the task. Handle it by
`${CLAUDE_SKILL_DIR}/../../rules/found-bugs.md`:

- **It blocks the merge and needs no design call.** A required check fails, and the fix has one plausible behavior. Fix
  it without asking. Make a new agent-owned branch from `<mainline-remote>/<merge_into>`, in its own worktree, and fix
  the root cause there. A bug fix writes its regression test first. Land that branch through this loop as its own PR.
  Once it merges, rebase this PR onto the base and push it, as "The PR conflicts with its base" says. Never put the fix
  in this PR, which would mix unrelated work into it
- **The fix needs a design call.** Ask the user, with the options and what each leaves broken. Keep handling the other
  events while you wait
- **It does not block the merge.** The check is not required. Note it for the PR description, and file it as a bug
  when found-bugs.md says to

A rerun is not a fix. Treat a base failure as flaky only with the evidence "Flaky" asks for. A base job that never
started is not a failure the base has.

### A review comment or review arrived

Triage each comment before changing anything:

- **Valid, and in this PR's scope.** Fix it, commit, and push. Reply with what changed and the commit hash, then resolve
  the thread when the policy allows
- **Valid, but outside this PR's scope.** Do not widen the PR. Reply that it is out of scope and say where it belongs,
  such as a follow-up issue. Leave the thread for its reviewer
- **Incorrect.** Reply with the reason and the evidence, such as the line that already handles the case. Resolve it only
  when the policy lets you resolve that author's threads
- **A question.** Answer it. When the answer shows the code is unclear, clarify the code too
- **Outdated.** The thread points at code a later push changed. Check whether the concern still holds, then treat it as
  above

Under "Bots autonomous, humans gated", a human's comment waits for the user. Show the comment, your triage, the drafted
fix, and the drafted reply in one message, then wait. Keep handling bot comments and CI while you wait. Under "Fix only,
never resolve", never resolve a thread.

Handle every comment from one wake-up together. Push once, then post the replies, so each reply can name the commit.
Write each reply to a file in the scratchpad and post it with `pr_watch.py reply`. Answer a conversation comment or a
review body with `pr_watch.py comment`.

### The PR conflicts with its base

In the worktree, note the branch's remote head with `git rev-parse <push-remote>/<branch>`. Run
`git fetch <mainline-remote>`, then `git rebase <mainline-remote>/<base>`. Resolve the conflicts commit by commit. When
a resolution needs a judgement about what either side meant, show the user both sides before continuing the rebase. Run
the local checks. Push with
`git push --force-with-lease=<branch>:<sha> <push-remote> refs/heads/<branch>:refs/heads/<branch>`, using the head you
noted.

### The PR was behind its base

On `behind`, when the base requires up-to-date branches, rebase onto the base and push as in the conflict case above.
Otherwise leave it.

### Auto-merge stalled

On `auto-merge-stalled`, merge the PR directly. The merge this loop was asked for already covers it. Run
`pr_watch.py snapshot` first, and merge only when it still shows the PR open, `merge_state` `CLEAN`, its `base`
equal to `merge_into`, no failed required check, and `in_merge_queue` false. Then run `gh pr merge N --<method>`
with the method the event names, and arm the watch again for `merged`. When a gate fails, keep waiting, since the
next stall or event will say more.

### The PR merged

1. Remove the worktree with `git worktree remove <path>`. A worktree that holds submodules needs the check in
   "Submodules and Other Repos" in `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md` first
2. Delete the local branch. GitHub reports the PR merged, so the work is on the base even when a squash merge stops
   `git branch -d` from seeing it. Use `git branch -D <branch>` for a branch you own
3. When open PRs are stacked on this branch, retarget them first. See `land-branch`. Then check for the remote branch
   with `git ls-remote --heads <push-remote> refs/heads/<branch>`. The repository may have deleted it already. When it
   is still there, delete it with `git push <push-remote> --delete <branch>`
4. Delete the `.loop.json` file and the state file

### The PR closed without merging

Stop. Report who closed it, and any comment that says why. Leave the branch and the worktree in place.

## Stopping

Stop and report when any of these happens:

- The budget runs out
- The same check fails on three heads in a row after your fixes. Your fixes are not converging
- A failure needs a credential, a permission, or a decision you do not have
- Every remaining blocker is a person: a required review not given, or a human thread waiting under the policy

Leave the worktree, the branch, and both state files in place. The report names the PR URL and its merge state. It
lists the pending checks, the unresolved threads with their authors, and every fix pushed. It ends with the re-entry
command, `/merge-fix-loop <number>`, which resumes from the state files.

## Rules

- Every push is to a branch you own. A push that does not fast-forward follows a rebase onto the base, and carries a
  pinned lease
- Every change you push answers a failing check or a review comment on this PR. Note anything else you notice for the
  report instead
- Do the fix work yourself, or delegate it to a subagent that returns before you arm the next wait. Never hand a
  background subagent its own watcher or Monitor. Claude Code can drop the second report of a background subagent that
  still has background work running, and the loop then stalls with nothing left to wake it
- Run `gh`, `gcloud`, and `pr_watch.py` through `cg_run`. Run every other command one at a time, per
  `${CLAUDE_SKILL_DIR}/../../rules/shell-discipline.md`
