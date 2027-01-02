---
name: bug-sweep
description: |
  Triage every open bug in the project's bugs directory, one after another,
  without stopping to ask. Runs bug-triage on each bug once. Closes the fixed
  ones, fixes and commits the ones with a small fix and no design calls, and
  records an estimate on the ones that need design. Leaves a bug whose purpose
  is unknown, that nobody can reach, or that harms nobody a source names, to
  the user. Explicit-only: it commits
  on the user's behalf once the user approves the run.
argument-hint: "[build command]"
disable-model-invocation: true
allowed-tools: Read, Edit, Write, Bash, Grep, Glob, AskUserQuestion, Agent, mcp__cg__cg_run, mcp__cg__cg_run_many, mcp__cg__cg_stats
---

You run `bug-triage` over every open bug, one bug at a time, until the list is done. Read
`${CLAUDE_SKILL_DIR}/../bug-triage/SKILL.md` now. Its bug format, its selection rules, and its definitions of the
outcomes, sizes, and trivial decisions apply here. Its "Unattended outcomes" section is the contract between the two
skills.

This skill is the coordinator. Subagents triage and fix. You check their work, commit it, and roll back what fails.

How much of the suite each check runs follows "Choosing the Check Scope" in `practices/check-scope.md` of the coding
standards repo. The sections below name the subsections a step depends on. When the project states its own check rule,
such as "run `make ci` before reporting work done", that rule wins, and every check below runs what it says.

## What the user authorizes by approving the run

Approving the run in Step 4 is the user's explicit authorization for this run only. It relaxes these rules:

- A project's rule against committing unless the user asks, per `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md`.
  Commit each bug's result as Step 5 describes, in each repo that owns a file it changed. That covers the code repo, the
  specs repo, and any submodule.
- The rule to confirm before moving on, in `${CLAUDE_SKILL_DIR}/../../rules/work-discipline.md`. Do not pause between
  bugs.
- The rule to ask before deciding, in `${CLAUDE_SKILL_DIR}/../../rules/decision-making.md`, for one kind of decision
  only: a design call that `bug-triage` judged trivial and the critic in Step 5 did not dispute. Every other design call
  is left to the user. Such a bug is skipped.
- The rule to leave unfinished work in the tree. Stash a failed fix by path, and list every stash in the final report.

The run may also delete build output in this checkout, through the project's `make clean-oversized` target. Step 5 says
when.

Nothing else is relaxed. Never push, never open a PR, and never run a destructive git operation. Commit on the branch
that is checked out. Never create or switch branches. Never commit an edit this run did not make.

## Progress

When a tool whose name ends in `bug_sweep_status` is available, it shows the run's progress to the user. Skip this
section when the tool is absent. Only you call it. A call from a subagent is denied.

- Make the first call once Step 2 has written the run list. Pass every bug on it in `bugs`, in run order, each
  `pending`. Use a short `id`, such as the file name without its date and `.md`. Each call replaces the last, so send
  the whole list every time
- Call again whenever the step, a bug's status, or the known-red count changes. Pass the step in `current.step`, and
  the bug in `current.bug` when the step is about one bug. The steps are `baseline` for Step 3 and `approving` for
  Step 4. In Step 5 they are `triaging` for items 1 to 3, `critiquing` for item 4, `fixing` for item 5, `checking` for
  item 6, and `attributing` for item 7
- Mark the bug in hand `in-progress`. When item 8 records its outcome, mark it `fixed` for a fix that landed,
  `rolled-back` for a fix left in a stash, or the outcome word it ended on: `closed`, `already-closed`,
  `needs-design`, `by-design-candidate`, `purpose-unknown`, `unreachable`, `harm-unknown`, `inconclusive`, or
  `blocked`. A `fix-candidate` ends as one of the others
- Put the commit subject, or the stash name of a rolled-back fix, in the bug's `commit`. Put a few words the user
  should see in its `note`, such as why the run stopped on it
- Pass the number of known-red tests in `known_red`
- End with step `finished` once Step 6 is done, or `stopped` when the run stops under "Stopping early"

## Step 1: Detect, without asking

1. Do `bug-triage` Step 1: the bugs directory, its index, the build and test commands, the test layout, and the shell
   tools. Stop where it stops.
2. Find which repo holds the bugs directory. When it is a symlink into a separate specs repo, bug files commit there,
   and code commits in the project's repo. A fix can also land in a submodule, which is a repo of its own. See
   "Submodules and Other Repos" in `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md`. Read each repo's commit style, per
   `${CLAUDE_SKILL_DIR}/../../rules/commit-style.md`.
3. Take the status snapshot: `git status` in each repo, and `git submodule foreach --recursive 'git status --short'` in
   each repo that has submodules. A superproject shows a submodule as one modified path, so the snapshot reads each
   submodule's own files. Note every file that is already changed. The run never edits or commits those. When the bug
   index is one of them, stop and tell the user. Every outcome edits the index.

## Step 2: Snapshot the list

1. Walk the index as `bug-triage` Step 2 does, but keep every bug it would select instead of stopping at the first.
   Skip the ones its `Triaged:` rule shields.
2. Note each stale index row it would reconcile. Edit nothing yet. Step 4 shows them, and the run fixes them only once
   approved.
3. Write the list, oldest first, to `bug-sweep-run.md` in the session's scratchpad. One line per bug: its path and an
   empty outcome. Update the line after each bug, so the run survives compaction.

This list is the whole run. Each bug on it is visited once. Step 3 may add to it before approval, for a red baseline.
A bug filed during the run is not added. It waits for the next run. That is what makes the run end: a skipped or failed
bug stays open, but the run never picks it again.

## Step 3: Record the baseline

Look up each suite's cost, by "Where cost comes from". Read the project's suite map, and list the suites it does not
name, by "The suite map". Before the baseline starts, say which suites need the screen left alone and how long each took
before. The baseline holds the screen until it ends, and it runs before the user approves anything.

Run the build as its own command, so its time stays out of every suite's cost. Then run the full suite as the
baseline. Keep the result. Every later check compares against it.

When a suite's cost is unknown, split the baseline. Run each suite the map names as its own `cg_run` command, so its
duration enters `cg` history. Also run every suite the map does not name, so the split baseline still covers everything
the full suite does. When `cg_run` is not available, run the full suite as one command and keep its time for the
report, as "Where cost comes from" says. When the project has no map, run the full suite as one command.

A red baseline is a bug, and fixing bugs is what the run is for. Do not stop for it. Work it first:

1. Match each failure to a bug on the list. A bug matches when its repro or its observed behavior names the failing
   test, the failing target, or the error. A bug the `Triaged:` rule shielded rejoins the list when it matches. A
   failure in the suite outranks the shield.
2. A failure that no listed bug covers gets a new bug file, drafted now and filed once the run is approved. Draft it
   per "Bugs" in `${CLAUDE_SKILL_DIR}/../../project-management/tracking.md`, with the failing command as its repro.
3. Move the matched bugs and the drafted ones to the front of the list, in date order. They run before every other
   bug, since a fix to one of the others cannot be judged while the suite is red.

After each of these bugs, run the scoped list for its changed files, as Step 5 builds it. The list always includes
the baseline failures that bug matched. Compare the result with the baseline, and take it as the new baseline for
those tests.

A red bug that ends in anything but a landed fix leaves its failing tests in the baseline. Record them as the known-red
tests in the run file. From then on a check passes when the suite fails only those tests. A fix may never add a
failure.

A build that fails is worked the same way. When its bug ends without a fix, nothing after it can be checked. Stop the
run there.

Write the commit the baseline ran on into the run file, one commit for each repo the run touches. Update them whenever
a red bug's fix lands and the baseline is taken again. Step 5 names a commit range from them. Keep each suite's cost in
the run file too. Step 5 builds its lists from those costs.

## Step 4: Approve the run

Ask once, in one AskUserQuestion call. Show the list, the stale index rows, the build and test commands, and the repos
commits will go to.

Show the check scope rule. That is the cheap threshold, the suites that need the screen left alone, how long each took
before, and the worst case. The worst case is the full suite and its recorded cost. Say that each fix's list is derived
after the fix exists, and reported in Step 6. When the project has no suite map, say that every check takes the full
suite, and suggest writing the map.

When the Makefile has a `clean-oversized` target, show its limits. Say that the run may delete all build output in this
checkout when a limit is passed, release builds included.

When the baseline is red, show each failure and the bug that covers it, drafted ones included. Say what approving
authorizes, in a sentence for each rule above. When Step 1 found no build command and none was passed, ask for it in the
same call.

The options are `Start the sweep` and `Cancel`. Nothing after this step asks. A cancel leaves the tree as the run found
it.

Once approved, reconcile the stale rows as `bug-triage` Step 2 does. Commit them by themselves, before any bug's work.
Then file each drafted bug, with its index row, in a commit of its own.

## Step 5: Work each bug

Work the list oldest first. Run one subagent at a time, in the foreground. Two subagents in one checkout would write
over each other's edits.

Every brief that names `bug-triage` gives the absolute path of its directory. It also says that `${CLAUDE_SKILL_DIR}` in
that file means that directory, since a subagent reads the file raw.

1. **Triage.** Take the status snapshot and keep it. Start a fresh `general-purpose` agent with model
   `sonnet`. Tell it to read `bug-triage/SKILL.md` and run it as `unattended <bug file> <build command>`. Tell it to
   report any other bug it finds instead of filing it.

2. **Check the edits.** Take the status snapshot again. Compare it with the one kept before the agent started. Every
   file that changed since then must be in the agent's report. Check that the bug file's status line and the
   index row agree. When anything else changed, stop the run. Report the stray files, and leave them in place.

3. **Act on the outcome.**
   - `closed`, `by-design-candidate`, `purpose-unknown`, `unreachable`, `harm-unknown`, `inconclusive`: commit the bug
     file, and the index when it changed. Check that a `by-design-candidate`, `purpose-unknown`, `unreachable`, or
     `harm-unknown` bug is still open. Only the user closes one of those.
   - `needs-design`: commit the bug file with its estimate. Then go to step 4. A question about something that is not a
     bug wastes the user's time.
   - `already-closed`: the index was right after all, or another session closed the bug mid-run. Note it and move on.
   - `blocked`: stop the run.
   - `fix-candidate`: commit the bug file with its estimate. When the bug file already has a `## Sweep Attempts` entry,
     an earlier sweep failed to fix it. Treat it as `needs-design`, and name that attempt in the final report. A person
     decides whether to try again. Otherwise go to step 4.

4. **Challenge the report, then check the estimate.** Start a `design-critic` agent. Give it the bug file with its
   estimate, the decisions the triage agent judged trivial with its reasons, and the files the fix would touch. Give it
   "Purpose, Reach, and Harm" in `${CLAUDE_SKILL_DIR}/../../project-management/tracking.md`, the outcomes from
   `bug-triage` Step 3, and the definition of trivial and non-trivial from `bug-triage` Step 4. Do not tell it what
   verdict you expect. It works in this order:

   First, it tries to show that the report is not a bug. It opens the source the `Purpose:` line cites, and checks that
   the source says so. It looks for a control, doc, or recorded decision that the triage missed. It traces the `Reach:`
   line's path itself. When the report describes a symptom of another defect, such as a control that nothing reads, it
   names that defect.

   It also opens the source the `Harm:` line cites, and checks that the source names who loses what. Give it the
   project's threat model file when `locate` reports one. A threat model or a sensitivity that no source states fails
   that check.

   Second, only when the report stands, it finds any decision that is non-trivial, missing, or more than a medium fix.
   It checks that the triage judged no design call trivial that the bug file names, unless a recorded decision settles
   it.

   Act on its answer:
   - When it shows that the report is not a bug, remove the `Estimate:` line and write its evidence into the bug file.
     The bug is now `by-design-candidate` when a contract covers the behavior, `purpose-unknown` when no source supports
     the purpose, `unreachable` when the reach fails, or `harm-unknown` when no source shows the harm. Commit the bug
     file. Never close it.
   - When it names another defect as the real one, write that into the bug file. The bug is now `needs-design`. Commit
     the bug file.
   - When the bug is `needs-design` and the report stands, add any decision it found, and commit. The bug stays
     `needs-design`.
   - When it finds a decision in a `fix-candidate`, add it to the bug's `Estimate:` line by name. The bug is now
     `needs-design`. Commit the bug file.
   - When it finds nothing in a `fix-candidate`, go to step 5.

5. **Fix.** Take the status snapshot and keep it. Start a second fresh `general-purpose` agent with model
   `sonnet`. Tell it to read `bug-triage/SKILL.md` and run it as `unattended fix <bug file> <build command>`. Do not
   resume the triage agent. Give it the triage report in its brief instead. It runs only the formatter and the
   regression test. Ask it to name the regression test, the files of the fix apart from the test, and the tests those
   files reach.

6. **Check the fix.** Do step 2's check again, against the output kept in step 5. Then act on its report:
   - `fixed`: confirm the regression test yourself. Stash the fix's files apart from the test, by path, in the repo
     that owns them, with `git -C <repo> stash push -m "bug-sweep check: <bug file name>" -- <paths>`. Give it the
     paths relative to that repo. A path inside a submodule stashes in the submodule. Run the regression test. It must
     fail. Then run `git -C <repo> stash pop`. When the test passes without the fix, treat the report as
     `test-did-not-fail`. Otherwise derive the fix's check scope:
     1. Take the actual changed files from the status snapshots, not the files triage predicted.
     2. Run the reach check, per "The reach check". When the project names globs, match the changed files against
        them. Otherwise start a fresh `design-critic` agent for the reach check. Give it the changed files, and do not
        tell it what verdict you expect.
     3. Build the list by "Building the list", from those files, the tests the fix agent named, the reach verdict, and
        the costs in the run file. Name each suite with its reason, and say which suites went to CI.
     4. Run the list, each suite as its own `cg_run` command. The regression test is in it.

     When the check fails no test outside the known-red ones, commit, each file in the repo that owns it. When the bug
     file is in the same repo as the code, commit the fix, its test, the bug file, and the index together. When the
     bugs are in a specs repo, commit the fix and its test in the code repo, then the bug file and the index in the
     specs repo. A fix inside a submodule commits in the submodule first. The code repo's pointer bump is then a commit
     of its own. The fix commit's body opens with the fix, then says in one sentence what the bug was and how it
     showed, per `${CLAUDE_SKILL_DIR}/../../rules/found-bugs.md`.

     Run no more tests after the commit. The sweep has no end-of-sweep run.

     When the regression test fails in the check, treat the report as `suite-failed`. A failing regression test is
     always `suite-failed`, and attribution never covers it. When any other test fails outside the known-red ones, go to
     step 7 to attribute it.

   - `test-did-not-fail` or `suite-failed`: go to step 7. The fix agent's own regression test failed, so no check ran.

7. **Attribute a failure, and roll back a failed fix.** A failing scoped check may come from an earlier commit's break.
   Rule that out before demoting the fix. Never create or switch a branch or a worktree to do it, and never check out
   an earlier commit, in any repo, submodule repos included. The earlier commit is the repo's HEAD with the fix
   stashed.

   Stash every file the fix agent changed, by path. Make one stash in each repo that owns some of them, with
   `git -C <repo> stash push --include-untracked -m "bug-sweep: <bug file name>" -- <paths>`. The bug file and the
   index stay out of the stash, since they hold the triage estimate. The stash takes the fix's regression test with it.

   Write each stash's name and repo to the run file right away. A run that stops or loses its session before the pop
   would otherwise leave the fix in a stash that no file names. Clear the entry after a pop.

   Run the list from step 6 once, without that regression test. This one run is both the rollback run and the first
   attribution rerun. Never run a second. Sort the tests that failed in the fix's check outside the known-red ones:

   - A test that fails in this run too is a candidate. Run it twice more, so it has run 3 times at the earlier commit.
     When it fails all 3, an earlier commit broke it, and it is pinned. A test that passes once is flaky, or the fix
     broke it. Never pin it.
   - A test that passes in this run was broken by the fix.

   Add each pinned test to the known-red tests in the run file before judging the rollback run, so that run does not
   stop on it. File a bug for each pinned break, after the bug in hand, per
   `${CLAUDE_SKILL_DIR}/../../rules/found-bugs.md`. It names the commit range that holds the break. The range starts at
   the last commit whose check ran that test green, or the baseline's commit when none did, and ends at HEAD. Then
   compare the rollback run with the baseline and the known-red tests. When it does not match, stop the run.

   - When every test the fix's check failed is pinned, keep the fix. Run `git -C <repo> stash pop` in each repo and
     commit as step 6 says. The fix could be hiding its own break of a pinned test. Step 6 names it in the report.
   - Otherwise leave the stash. When the fix agent set the bug's status or its index row to `fixed`, edit both back to
     `open`. Append a `## Sweep Attempts` entry to the bug file: today's date, the report, each failing test, and the
     stash's name. Add no `Triaged:` line. Commit the bug file.

   When no scoped check of the fix has run, nothing is pinned. That is the case when the fix agent reported
   `test-did-not-fail` or `suite-failed`, and when step 6's own stash-and-confirm found the regression test passing
   without the fix. Build the list for the files the fix agent changed, as step 6 does in its items 1 to 3. Run it
   after the stash, without the fix's regression test. That run is the rollback run alone.

   When step 6's check ran and its regression test failed, the list already exists. Reuse it, and attribute nothing.

8. **Record it.** Write the outcome and any commit subject to the run file.

9. **Cap the build output.** When this bug built anything and the project has the target, run `make clean-oversized`.
   Follow "Calling It From a Long Run" in `practices/makefile.md` of the coding standards repo. Write each result to the
   run file.

A bug that a subagent reported is not on the list. File it after the bug in hand, per
`${CLAUDE_SKILL_DIR}/../../rules/found-bugs.md`. Run that rule's purpose, reach, and harm test yourself first. The
subagent's report is a claim, not the test. A filed bug waits for the next run.

## Stopping early

Stop the whole run on any of these:

- The build breaks.
- A commit is refused.
- A rollback run does not match the baseline and the known-red tests.
- A `git stash pop` does not apply cleanly.
- An agent edits a file it did not report.
- A subagent ends without an outcome word.

Finish the bug in hand only if that is safe. Then report as Step 6 says, and name the reason the run stopped.

## Step 6: Report

Keep it short. Give one line per bug: its file, its outcome, and its commit subject or stash name. Then list:

- Every design call the run decided, with the triage agent's reason and the critic's verdict. These are the decisions
  the user did not see. `decision-making.md` requires that the user see each one.
- Each `needs-design` bug with the decisions its estimate names. These are the bugs to take to `/bug-triage`.
- Each `purpose-unknown` bug with the behavior and where the run looked. Ask what the feature is for. Do not ask which
  fix the user wants.
- Each `unreachable` bug with the paths traced, or the check that would settle its reach.
- Each `harm-unknown` bug with the behavior, and what would have to be true for it to harm someone. Ask whether that
  holds. Do not ask which fix the user wants.
- Each `by-design-candidate` bug with the contract it cites. `/bug-triage` asks the user whether to close it.
- Each bug's check list: its suites with their reasons, the suites that went to CI, and what widened. Name the reach
  verdict, and say when the full suite was taken and why.
- Each failure pinned on an earlier commit, with the commit range that holds it and the bug filed for it.
- Each fix kept because its failing test also failed at the earlier commit. The fix's own break of that test would be
  hidden, so the user should look at it.
- Each stash, with its repo, and the bug it belongs to.
- Each known-red test, and the bug that holds it.
- Each bug filed during the run, and each reported one that failed the purpose, reach, and harm test.
- Why the run stopped, when it stopped early.

## Rules

- The snapshot is the run. Never add a bug to it after approval, and never visit a bug twice. Step 3's drafted bugs
  join it before approval.
- Never shield a skipped bug with a `Triaged:` line. `bug-triage` writes one only for `inconclusive`. The user's next
  interactive run must still find the rest.
- A fix lands only with a regression test that failed before it, a scoped check that fails no test outside the known-red
  ones, and a critic that upheld the report and found no non-trivial decision.
- The sweep has no end-of-sweep run. Each fix runs the scope that "Choosing the Check Scope" picks. A break that scoped
  checks miss waits for landing. `/land-branch` runs `merge-fix-loop`. Before it opens a PR, that runs each changed
  path's Makefile `ci` target, or else the project's documented test and lint commands. CI runs after. It fixes a
  failure forward, with a regression test first, and never reverts. When the user pushes the sweep's commits without
  `/land-branch`, nothing checks them again, and CI still runs on them.
- This skill runs only when the user types `/bug-sweep`. Its frontmatter sets `disable-model-invocation: true`, so an
  autonomous run elsewhere cannot start it. Do not remove that field.
