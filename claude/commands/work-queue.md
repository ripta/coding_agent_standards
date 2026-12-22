---
description: Plan a run of queue rows up front, then implement and commit their milestones one at a time
argument-hint: "[next [N] | all | <PROJ-NNN>[ M<n>[-M<m>]] ...] [--pins <path>] [notes]"
model: opus
---

Start by calling the EnterPlanMode tool, before any other action. Skip this
step if the session is already in plan mode.

Work through the queue rows named in $ARGUMENTS. Planning happens once, up
front. Implementation then takes one milestone of a row at a time, and lands
each one as its own commit before starting the next. Two independent rows may
run at once. `runs.md` "Parallel Rows" says when, and how a parallel row
differs.

This session is the coordinator. It plans, delegates, triages, commits, and
keeps the session reports. It does not write code. Each milestone goes to a
fresh `implementer` agent, and each review to a fresh `reviewer` and
`adr-impact` agent. Under a plugin they are named
`coding-standards:implementer`, `coding-standards:reviewer`, and
`coding-standards:adr-impact`. Keeping the code out of this session's context is
what lets it hold the whole run without drifting.

This command wraps `${CLAUDE_PLUGIN_ROOT}/commands/work-on.md`. Read it now.
Its checks, proposal updates, and review still apply to every milestone. Its
plan mode and plan approval happen once for the whole run, not per milestone,
and it commits instead of only summarizing. The queue lives in
`${CLAUDE_PLUGIN_ROOT}/project-management/plans.md`. Always defer to a
project-specific deviation when one exists.

The policy a run shares with `/work-on`, and the policy only a run follows, live
in `${CLAUDE_PLUGIN_ROOT}/project-management/runs.md`. Read it whole, and stop
if you cannot read it. Read it again after a context compaction.

Never leave a long wait on its completion notice alone. Follow
`${CLAUDE_PLUGIN_ROOT}/rules/long-waits.md` for every long wait this session
starts, such as a test suite, a CI run, or a background watcher. Arm a timer
before the wait, and check for progress each time it fires. This holds for
follow-up work after the run finishes too. Section 2, step 4 says how to check
on an agent.

`${CLAUDE_PLUGIN_ROOT}/scripts/proposals.py` reads the queue and the
proposals, as in `/work-on`. Pass `--proposals-dir <dir>` on every call, as
the steps below write it. Use it rather than parsing the files by hand. Pass
any `--proposals-for PREFIX=PATH` override the user gives to every call in the
run.

## What the user authorizes by approving the plan

Approving the plan is the user's explicit, durable authorization for the whole
run. It overrides these rules for this run only:

- The rule against committing on the user's behalf, in
  `${CLAUDE_PLUGIN_ROOT}/rules/git-workflow.md` and in `/work-on`. Commit each
  milestone, and each round of review fixes, in the code repo and in the specs
  repo. This covers the session reports when they live in either repo, as
  `runs.md` "Session Reports" describes.
- The limit, in `plans.md` and
  `${CLAUDE_PLUGIN_ROOT}/rules/work-discipline.md`, that a run builds only the
  milestones the user approved. Approving the plan approves every row's
  milestones. Do not pause between milestones or between rows.
- The rule to ask before deciding an ambiguity. Make the best guess the
  proposals and design documents support, and record it in the session
  report. This includes the rule in `/work-on` step 6 to ask the user to
  choose when a more complete approach exists. Plan the complete approach.
  Each ask this relaxes either blocks the row, on a condition in `runs.md`
  "When to Block a Row", or becomes a recorded best guess. It never covers a
  user's decision. Record the `**Pending override:**` line, and ask at the
  run's end, per "A User's Decision" in
  `${CLAUDE_PLUGIN_ROOT}/rules/decision-making.md`. Nor does it cover a
  disclosure approval. The run approves no topic. It generalizes or removes
  each substantive topic, per "Promotion" in
  `${CLAUDE_PLUGIN_ROOT}/rules/disclosure.md`, and lists them in its final
  report.
- The rule to hand the user commands to run, in
  `${CLAUDE_PLUGIN_ROOT}/rules/shell-discipline.md` "Commands the User Runs".
  The run runs every command itself. That includes commands that need the
  user's credentials, such as a fixture re-record that reads a token. Run
  those with the sandbox disabled, through the permission prompt. The plan
  names each one, so approving it covers them. When a run fails, diagnose and
  fix the cause before running it again. Do not call a failure transient
  without evidence. When the permission check still denies a command, tell
  the user in one line what it needs, and keep working on what does not
  depend on it.
- The rule to leave unfinished work in the tree. Stash a blocked milestone's
  unfinished work by path, as `runs.md` "When to Block a Row" describes, and
  list every stash in the final report. A blocked parallel row keeps its worktree instead, and
  nothing is stashed.
- The rule to create a branch only when the user asks for work that needs one,
  in `${CLAUDE_PLUGIN_ROOT}/rules/git-workflow.md` "Branches the Agent Owns".
  A plan that pairs rows authorizes the row branches and worktrees that
  "Parallel rows" names. It also authorizes rebasing each row
  branch, fast-forwarding the checked-out branch to it, and removing the row's
  worktree and branch afterward.

The run may also delete build output in this checkout, through the project's
`make clean-oversized` target. Section 2, step 8 says when.

Nothing else is relaxed. Never push, never open a PR, and never run a
destructive git operation. Removing a row's own worktree and branch with the
plain commands in `runs.md` "Branch and Worktree" is not one.

Commit on the branch that is checked out. A parallel row commits on its own
row branch instead. `runs.md` "Integration" says when those commits reach the
checked-out branch. Create no branch and no worktree besides the row branches
and worktrees that "Parallel rows" names. Never switch the
checked-out branch. Never push a row branch.

Never act on an edit this run did not make.

## 1. Plan mode: build the run

1. Parse the arguments into queue rows. Take a `--pins <path>` flag out first,
   and read the file it names. Stop if it fails, as `runs.md` "Pins from a
   Guardian" says. Treat any trailing prose as notes for the run. A note like
   "hold PROJ-004" holds that proposal's rows. The arguments take one of three
   forms:
   - A count. `next N` means the next N rows the run can take, in queue order.
     N counts rows, not milestones. `next` alone, or no arguments at all,
     means `next 1`. Run `proposals.py next --proposals-dir <dir> --count N`,
     with a `--hold PROJ-NNN` for each proposal the notes hold. Its `run` list
     is the run. A row in it may wait on a row picked before it. Its `skipped`
     list holds each row it passed over, with the reasons. These rows are not
     in the run, so they raise no questions in item 7. The user names a
     skipped row by its ID to run it. When `run` is empty, or `next` reports
     there is no queue, see "When there is nothing to run" below.
   - `all` means every unfinished row in `queue.md`. With none, see "When
     there is nothing to run".
   - Rows by ID. `PROJ-NNN` means every unfinished row of that proposal.
     `PROJ-NNN M3` means the row that names M3, from M3 on. `PROJ-NNN M3-M5`
     means those milestones, which must sit in one row.

   Rows run in queue order, whatever order the arguments give. Milestones
   within a row run in number order.

2. For every row, run the checks `/work-on` makes before it explores the
   codebase: locate the proposals directory and the specs repo, run
   `proposals.py row --proposals-dir <dir>` on the row's first unfinished
   milestone, read the proposal, and check its status. Where `/work-on` says
   to stop on a finished milestone, drop it from the run and note that
   instead.

3. Classify each row's dependencies from the `row` output, and each
   milestone's `live_after` entry. The `next` output lists both kinds under a
   row's `awaiting_deploy`, and every `Live after` line under `live_after`.
   Run `proposals.py row --proposals-dir <dir>` on a later milestone to read
   its entry. Each is one of:
   - Awaiting deploy: its state is `awaiting deploy`. Its code is finished,
     and only the user can say the deploy is live. It is a question in item 7.
   - Blocked: its state is `blocked`. It needs the user, so it is a question in
     item 7. Never hold it silently.
   - Unresolved: its state is `unresolved`. It is not a question. The plan
     names the fix from its reason, per `plans.md` "Other Projects' Proposals".
   - Any other state: met, in-run, or unmet.

   `plans.md` "The Queue File" and `runs.md` "Dependencies and Holds in a Run"
   define these, and say which rows and milestones are held.

4. Read the design documents and ADRs the proposals cite. Explore the codebase
   enough to plan every milestone. Use Explore agents for this, so the
   coordinator keeps their conclusions and not the file dumps. Detailed
   exploration for a later milestone is the implementer's job, since earlier
   milestones change the code it will see.

5. Find the project's local checks: formatters, linters, type checkers, and
   tests. Take the Makefile for the paths each row changes by the Lookup Rule
   in `${CLAUDE_PLUGIN_ROOT}/project-management/tracking.md`. Look at the CI
   config, pre-commit config, and the project's `CLAUDE.md` too. Every
   milestone runs the scope that item 8 picks before it commits. Read the
   project's suite map and any check rule it states, and pick by "Choosing the
   Check Scope" in `practices/check-scope.md` of the coding standards repo. Its
   "Where cost comes from" says how to take a suite's cost. For a row the plan
   pairs with another, also find the dependency install, as `runs.md` "Setting
   Up a Worktree" says.

6. Resolve the session report directory now, so the run never blocks on it.
   Follow the "Resolve the target directory" section of
   `${CLAUDE_PLUGIN_ROOT}/skills/session-report/SKILL.md`. If the directory is
   not configured, ask for it with the questions in item 7.

7. Front-load every question. Ask them together, in one batch, before calling
   ExitPlanMode. `runs.md` "Front-Loaded Questions" lists what counts as one.

8. Write the plan, with what `runs.md` "The Run's Plan" lists.

Before any ExitPlanMode call, write the plan file and wait for that write to
succeed. Send the exit in a later response. An exit sent in the same response
runs even when the write fails. Write the plan as literal text, with no
variables or string methods. Auto mode refuses any other write to that file.

Call ExitPlanMode. That approval is the only gate in the run.

### When there is nothing to run

A `next` or `all` run may find no row to take. Then offer to schedule
proposals instead, and hand off. Do not schedule in plan mode. Plan mode
cannot write, and scheduling has its own approval in `/schedule-proposal`.

- No `queue.md`, or no unfinished row in it. Run
  `proposals.py candidates --proposals-dir <dir>`.
  Show its tiers, and ask which to schedule, the way
  `${CLAUDE_PLUGIN_ROOT}/skills/schedule-proposal/SKILL.md` Step 2, item 3,
  does. That includes its one multi-select AskUserQuestion call.
- Unfinished rows exist, but `next` skipped them all. Report the skipped rows
  with their reasons. A reason may name a proposal or milestone that no queue
  row names. When `candidates` lists that proposal, offer it the same way. A
  general list of candidates does not help here, so offer only those.

When the user picks nothing, or there is nothing to offer, stop. Otherwise
call ExitPlanMode with a plan that implements nothing. It names the picks, in
the order `candidates` gave. It says the run will schedule them and then plan
again. Approving it only leaves plan mode, so `/schedule-proposal` can write.
It authorizes nothing in "What the user authorizes by approving the plan".

Once approved, run the handoff yourself. Do not print it as commands for the
user to type.

1. Invoke `/schedule-proposal` with the Skill tool, passing the picks, as in
   `/schedule-proposal PROJ-012 PROJ-015`. Under a plugin it is named
   `coding-standards:schedule-proposal`. Follow it through its own approval.
2. When it added no queue row, stop. Nothing in sections 2 to 6 runs.
3. Otherwise call EnterPlanMode and start section 1 again with this run's
   arguments. Run "When there is nothing to run" at most once per run. If
   `next` still finds no row, report that and stop.

## 2. Implement each milestone

This section describes a serial row. `runs.md` "Parallel Rows" changes these
steps for a parallel row.

Record the run's base commits, keep its state file, and track each milestone's
run status, as `runs.md` "The State File" and "Run Status" say.

A parallel row's milestone is finished at integration, as `runs.md`
"Integration" says. It shows `DONE` in the status payload then, and not before.

When a tool whose name ends in `work_queue_status` is available, it shows the
run's progress to the user. Call it with the whole run right after
ExitPlanMode. Call it again whenever a milestone's run status or the current
step changes, and with step `finished` when the run is done. Skip it when the
tool is absent.

Pass each row in its `rows` array, with the row's range as `id`. Pass each
milestone with its `PROJ-NNN MN` ID, and a `DROPPED` milestone with run status
`DROPPED`. Use step `row-review` for a row review.

When rows run in parallel, set `current` on each row in flight, with the
milestone and step that row is on. A row's `current` wins over the run's own.
Use step `integrating` while the coordinator rebases, checks, and
fast-forwards that row. Mark a row's `current` `finished`, or leave it out,
once that row is done. With one row in flight, `current` on the run or on the
row reads the same. Send step `finished` on the run's own `current` only when
the whole run is done.

A rewritten history that the run recovers, per `runs.md` "The State File",
changes its SHAs. Pass the new short SHAs at the next `work_queue_status` call.

Pick the next milestone this way:

- While a row in flight has a QUEUED milestone and none of its milestones is
  in progress, take its next one. Rows run whole, so each row's commits form
  one contiguous range for its review. A lookahead leaves its milestone
  QUEUED, in the run and in the proposal.
- Otherwise, start the first ready row in queue order. `runs.md` "Pairing
  Rows" says which rows may start while another is in flight.
- When no row is ready and none is in flight, the run is done.

For each milestone picked:

1. Set the milestone's status to `IN PROGRESS` in the proposal.

2. Spawn a fresh `implementer` agent. Brief it with the milestone, its row,
   the proposal file, the specs repo when it differs from the code repo, any
   submodule the milestone changes, the plan's section for this milestone, the
   local checks, the session report path, the run's notes, and the pin list.
   Name the check scope the plan picked for this milestone, and the paths it
   assumed. Tell it to run that scope and not to choose one. Tell it to write
   a test that verifies each fix. When "Lookahead" below planned this
   milestone, add that plan and the reviewed milestone's commit subjects to the
   brief, as that section says. Tell it to deliver a pinned choice it did
   not foresee as a patch, as its "A pinned choice" section says. Do not
   re-enter plan mode, and do not present a plan for approval.

3. Read its report. If it reports a blocker, check it against `runs.md`
   "When to Block a Row". A blocker that section does not cover becomes a best
   guess. A pinned choice it stopped on is not a blocker. Take its best guess,
   and route it to the patch flow. The report names each patch file, the repo
   it applies to, and any patch it depends on.

4. Run `proposals.py check --proposals-dir <dir>`, and
   `proposals.py freeze --proposals-dir <dir>` with a `--row-commit` for each
   specs commit this row has made. Then spawn a fresh `reviewer` agent. Tell
   it the milestone, the proposal file, the specs repo, the row's specs
   commits, each patch path, and that an `adr-impact` agent runs beside it. The
   review covers the tree plus the patches, as one change. In a superproject,
   the working-tree diff shows a touched submodule as one dirty path. Say that
   its review diff includes each touched submodule's own diff, per
   "Submodules and Other Repos" in `${CLAUDE_PLUGIN_ROOT}/rules/git-workflow.md`.
   When the session reports live in the code repo, name their paths and say
   they are out of review scope. In the same message, spawn a fresh
   `adr-impact` agent
   (`coding-standards:adr-impact`) on the working-tree diff, and name each
   patch path to it too. When the row has a next QUEUED milestone, spawn a
   `Plan` agent for it in the same message, as "Lookahead" below says. Triage
   what the reviewer and `adr-impact` report, along with the two script
   results, by `runs.md` "Review Triage":
   - Mark each finding it fixes as fix, and each one it traces first as trace.
   - A finding whose fix is to amend the proposal is still fix. This holds when
     the proposal contradicts itself, or when its check text cannot be met as
     written. The implementer amends the proposal per "Amending a Proposal" in
     `proposals.md`. It writes the plan's best guess into the amended text, and
     marks the Decision Log entry as a run best guess. It never escalates to a
     block.
   - The run never amends a decision whose `**Decided by:**` line says `user`.
     The `**Pending override:**` line carries the best guess. Block the row per
     `runs.md` "When to Block a Row" when the work cannot honor the decision.
   - The session report lists each correctness fix.
   - Never send a freeze hunk with origin `other` or `unknown`, or a finding
     with disposition `user`, to the implementer. Record it in the session
     report for the user.
   - When honoring the ADR would change the approved plan, it is a blocker.
     Follow `runs.md` "When to Block a Row".
   - Record an `ADVISORY` conflict in the session report.
   - Check each uncovered decision `adr-impact` reports, and each ADR
     candidate the implementer names, against the bar in the "What Earns an
     ADR" section of `${CLAUDE_PLUGIN_ROOT}/project-management/design.md`.
     Record each that passes in the session report. Step 6 below adds it to the
     proposal's Decision Log. Do not write ADRs. `runs.md` "The Final Report"
     reports them once
   - Dismiss a finding that is wrong, and record why. Read the cited code to
     decide this, but no further.

   Send the fix and trace findings to the same implementer with SendMessage,
   so it keeps its context. It re-runs the local checks, rebuilds its patches,
   and reports again.

   While waiting on any agent, keep a fallback timer armed, such as a
   background `sleep 600`. A lost report or notification otherwise stalls the
   run with nothing to wake it. An agent that hangs or dies does the same.
   When the timer fires and the agent has not reported, check its liveness
   before re-sending anything. Never kill a command the agent started. A
   restarted test suite costs more than waiting for it.

   The agent's transcript is the notification's `<output-file>`. It is JSONL,
   and too large to read whole. Query it instead with
   `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/agent_liveness.py <output-file>`.
   Its `last` is the time of the latest entry. Its `pending` lists the tool
   calls that have no result yet. Act on the first case that applies:
   - The transcript ends with the agent's report. It finished, and its
     notification was lost. Read the report.
   - `last` moved since the previous check. The agent is alive. Re-arm the
     timer.
   - A pending call is to a tool whose name ends in `cg_run` or `cg_wait`. Find
     its run with `cg_list`, `state: running`, and this session's `session_id`
     from `cg_info`. Subagents share it. Match the run by its command. Two
     parallel rows run the same command, so match by the directory it ran in
     too. `agent_liveness.py` reports a pending call's `cwd` when the call
     names one. Read the run's output with `cg_stdout`, `from: tail`, and
     compare its elapsed time with `cg_stats` for the same command. Output that grew since the previous
     check, or an elapsed time within the usual range, means wait. Neither
     means the run is stuck. A `running` run with no `started_at` carries no
     liveness signal. Treat it as unknown.
   - A Bash call is pending. Wait. Without cg, the agent runs its checks
     through Bash, and a slow check looks the same as a stuck one. The Bash
     tool's timeout does not kill the command. It moves it to the background.
   - The agent's latest notification says it is waiting on its own background
     work, and `last` has not moved since. Wait. The agent resumes when that
     work finishes. Its output is the `<task-id>.output` file beside the
     transcript, where `<task-id>` is the ID the agent's last tool result
     names. Output that grows means it is still working.
   - Some other call is pending and `last` has not moved. Compare
     `git diff --stat` with the previous check, not `git status`. New edits to
     files that were already modified do not show in `git status`. When the
     milestone touches a submodule, compare
     `git submodule foreach --recursive 'git diff --stat'` too, since the
     superproject shows the submodule as one path. No change means it is
     stuck.
   - Nothing is pending and `last` has not moved. The agent is dead.

   Nudge a stuck or dead agent once with SendMessage. Ask it what it is
   waiting on. If the next check shows no progress, stop it with TaskStop.
   Stopping an agent also kills every background command it started. Never
   stop one that is waiting on its own background work.

   Spawn a fresh agent with the same brief. Tell it the working tree holds the
   stopped agent's partial work, and to continue from it. Record the restart
   in the session report.

   <!-- Workaround for bugs/20261005-subagent-second-report-dropped.md. Remove once that bug is fixed. -->
   A "finished" notification may say the agent's report was delivered
   earlier while a follow-up is still unanswered. That report is the old one.
   Read the end of the agent's transcript, the notification's `<output-file>`,
   for its answer to the follow-up.

5. Check the implementer's last report. Every check of the scope must have
   run and passed, and the report must say what ran. When it delivered
   patches, the checks must have passed on every prefix in
   commit order: the tree alone, the tree plus the first patch, the tree plus
   the first two, and so on through all of them. Step 6 commits each of these
   trees, so each must pass on its own. The exception is a test
   failure the work did not cause. Its record must
   follow "Test Failures" in `${CLAUDE_PLUGIN_ROOT}/rules/work-discipline.md`,
   and it goes in the session report. Its file list must match `git status`
   in the code repo, and the specs repo's status for the proposal. With
   patches, it must match the tree plus the files the patches change. A
   submodule shows in `git status` as one path, so match its files against
   `git -C <submodule> status`. Leave the run's session reports out of this
   comparison. Ask the implementer about any mismatch before committing.

   Then compare the scope with the files. The actual changed files are the
   working tree plus every patch. Derive the list again from them, by
   "Choosing the Check Scope". Add what it holds to the planned list, as
   `practices/check-scope.md` "Output" and "Building the list" say.

   Run the reach check on those files. When the project names globs,
   match the files against them. Otherwise start a fresh `design-critic` agent
   (`coding-standards:design-critic`) for the reach check, per "The reach
   check" in `practices/check-scope.md`, and give it the changed files.

   When the scope widens, send the widened scope to the same implementer, the
   way step 4 sends findings. It runs every patch prefix again, and reports
   again. Each prefix runs one scope, derived from the union of the changed
   files of the tree and every patch. The coordinator makes no checks of its
   own, and commits nothing until the widened run passes.

   Then backstop the pins. `runs.md` "Pins from a Guardian" says how.

6. Handle the implementer's Bugs found, per `${CLAUDE_PLUGIN_ROOT}/rules/found-bugs.md`. Commit each fixed bug's files
   by path, in its own commit before the milestone's, when the fix is separable. File each open bug in the project's
   bugs directory, and commit the bug files by path in their own commit. A bug that blocks the milestone and needs a
   design call the documents do not cover falls under `runs.md` "When to
   Block a Row".

   Add the milestone's ADR candidates to the proposal's Decision Log as `Undecided`, per "Recording ADR Candidates" in
   `design.md`. Skip one the log already holds.

   Commit the milestone. The review fixes land in the same commit. `runs.md`
   "Commits" says how.

   Record each commit and its subject in the state file, as `runs.md` "The
   State File" says.

   Then commit each patch, one at a time, in the order the implementer gave.
   `runs.md` "Patches" says how.

7. Amend the row's session report (see `runs.md` "Session Reports"). Record
   the scope the milestone ran, why, and what widened. Copy in the implementer's
   best guesses and deviations, so the next implementer sees them. Copy in its
   unowned failures and test cost too. The test cost tracks a trend across
   rows, per "Per-File Budgets" in `practices/check-scope.md` in the coding
   standards repo. When the
   report lives in a repo step 6 commits to, amend it before that commit, and
   commit it by path with the milestone.

8. Run `make clean-oversized` where the milestone built, when the project has
   that target. Follow "Calling It From a Long Run" in
   `practices/makefile.md` of the coding standards repo. Record a clean in the
   session report.

9. Move on to the next milestone without waiting for the user.

### Lookahead

`runs.md` "Lookahead" says when a lookahead runs, when it settles, and when
its plan is dropped.

Spawn the built-in `Plan` agent once per milestone, in the same message as the
step 4 review. Do not spawn it again for a fix round. Brief it with the next
milestone, its row, the proposal file, the specs repo when it differs from the
code repo, the plan's section for that milestone, the session report path, the
pin list, and the row's worktree when the row runs in one. Tell it the working tree holds the reviewed milestone's
uncommitted change, and that review fixes may still change it. Tell it to write
nothing. It edits no file. It runs no check, build, or install. It runs no git
command that changes state. It returns an implementation plan: the steps, and
the files each one touches.

`Plan` has no Edit or Write tools. Bash can still write, so the brief is the
guard.

Wait for the lookahead as step 4 says for any agent. A lookahead that is stuck
or dead is stopped, not restarted. The next implementer then plans on its own.

When the reviewed milestone commits, spawn the next implementer as step 2
says. Add the plan to its brief. Add the subject of the milestone's commit, and
of each patch commit step 6 made after it. Say the plan was written before
those commits, while review fixes could still land. Tell the implementer to
read each commit's diff before it writes.

## 3. Row and final reviews

When the last milestone of a row in the run is committed:

For a parallel row, `runs.md` "Row and Final Reviews" says where the code
range runs and when the row finishes.

1. Spawn a fresh `reviewer` agent for a holistic review of the row. Give it
   the code commit range from the row's base commit to `HEAD`, the row's specs
   commits, and every milestone the range covers. Ask it to weigh how the
   milestones fit together, on top of its usual axes. Run a fresh `adr-impact`
   agent on the same range beside it, and tell the reviewer so. Run
   `proposals.py freeze --proposals-dir <dir>` with the row's specs commits,
   as in section 2.

2. Triage the findings as in section 2. Send them to a fresh `implementer`,
   with the commit range and the milestones it covers in place of a single
   milestone. Commit the fixes as their own commit, in each repo they touch.
   Record any specs commit. Check its message as `runs.md` "Commits" says.
   Amend the session report. A fix that decides a pinned topic follows the patch
   flow in section 2. The implementer delivers it as a patch, the review
   covers the tree plus the patches, and the fixes commit first. Then each
   patch commits alone, and its file is deleted. The final review's fixes
   follow the same flow.

   The fixes' checks follow the scope rule in section 2, step 5, on the fixes'
   own diff. The list comes from their changed files, and the reach check runs
   on those files. A project's stated check rule still wins.

3. Only now finish the row, per `plans.md` "Working a Milestone".
   `runs.md` "Row and Final Reviews" says what finishing a row does.

4. Continue with the next ready row.

When the run is done, run one more review the same way, over the range
from the run's base commit to `HEAD`, with every specs commit the run made.
`runs.md` "Row and Final Reviews" says what the range leaves out and what else
the final review covers. Commit
its fixes, check the message as `runs.md` "Commits" says, and amend the
last session report.

## 4. Session reports

Write one report per row, using the `session-report` skill. Keep it as
`runs.md` "Session Reports" says.

## 5. When to block a row

`runs.md` "When to Block a Row" says when a run blocks a row, and what happens
to the row's unfinished work.

## 6. Finish

Report to the user everything `runs.md` "The Final Report" lists.

## 7. Parallel rows

`runs.md` "Parallel Rows" says when a run keeps two rows in flight, how a
parallel row differs, and how a leftover row branch is handled.

Create a parallel row's branch and worktree with the command below. `<prefix>`,
`<sep>`, and `<row slug>` are as `runs.md` "Branch and Worktree" says.

`<toplevel>` is
`git rev-parse --show-toplevel` in the main checkout.

`git worktree add --no-track -b <prefix>work-queue<sep><row slug> <toplevel>/.claude/worktrees/work-queue-<row slug> HEAD`

When `git check-ignore` says the main checkout
does not ignore `.claude/worktrees/`, add that directory to the `info/exclude`
that `git rev-parse --git-path info/exclude` names. Never edit `.gitignore` for
it.

At `runs.md` "Setting Up a Worktree", step 2, and again at `runs.md`
"Integration", step 2, run the plan's install through `cg_run`, in the
worktree. It runs in the sandbox, with its package caches pointed into the
worktree, such as `npm_config_cache` or `UV_CACHE_DIR`.

A row integrates as `runs.md` "Integration" says. Set that row's `current` to
step `integrating` while it integrates, and call the status tool for that row as
section 2 says.
