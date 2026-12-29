---
name: bug-triage
description: |
  Verify the oldest open bug in the project's bugs directory. Reproduce it against
  the current build, then close it if fixed. Find what the feature is for, who
  can reach the bug, and who it harms before calling it one. If it reproduces
  but a contract says the behavior is intended, offer to close it as by design.
  If it is still a bug,
  estimate the fix's size and design decisions, then recommend fixing it now,
  opening a proposal, or closing it as won't fix. Reconciles the bug index when
  a bug file is already closed. Works one bug per run.
argument-hint: "[unattended [fix] <bug file> [build command]]"
allowed-tools: Read, Edit, Write, Bash, Grep, Glob, AskUserQuestion, Agent, mcp__cg__cg_run, mcp__cg__cg_run_many, mcp__cg__cg_stats
---

You verify and triage one bug per invocation, starting from the oldest open one. Work a single bug, take the matching
action, then report and stop.

## Modes

With no arguments, the run is interactive. It picks the bug and asks the user what to do with it.

With `unattended <bug file>`, the `bug-sweep` skill is the caller. That skill already picked the bug. A build command
may follow the path. `unattended fix` is the second run for a fix the caller approved. See "Unattended outcomes".
Unattended mode changes these steps, and nothing else:

- Step 1 asks nothing. When the caller passed no build command and you cannot find one, report `blocked` and stop.
- Step 2 checks only the named file. When the file reads as closed, report `already-closed` and stop.
- Step 4 asks nothing. It acts by "Unattended outcomes" below.
- Unattended mode never commits, stashes, or reverts. The caller does those.

Bug reports are files named `YYYYMMDD-short-name.md`, where the date is when the bug was first observed. Each carries a
status line, and the directory carries an index table with one row per bug. The default format is "Bugs" in
`${CLAUDE_SKILL_DIR}/../../project-management/tracking.md`. The project's own bug index or README may describe its own
format. Read that first and follow it over anything here.

## Step 1: Detect, without asking

Do all of this before any question.

1. **Bugs directory.** Run `python3 ${CLAUDE_SKILL_DIR}/../../scripts/proposals.py locate`, per "Lookup Rule" in
   `${CLAUDE_SKILL_DIR}/../../project-management/tracking.md`. Its `bugs_dir` is the directory. It finds `spec/bugs/`,
   `docs/bugs/`, or `bugs/` beside the proposals directory or at the repo root. It may be a symlink into a separate
   specs repo. Follow it. When `locate` reports several candidates, ask which component, with AskUserQuestion, and run
   it again with `--start` set to a path in that component. In unattended mode, set `--start` to the bug file's
   directory and ask nothing. If it reports no bugs directory, tell the user and stop.
2. **Bug index.** It is `index.md` or `README.md`, by the same rule as the "Index File Name" section of
   `${CLAUDE_SKILL_DIR}/../../project-management/tracking.md`. If both exist, stop and tell the user to consolidate
   them first. Read the index and any format notes it carries.
3. **Build and test commands.** Read the project's `CLAUDE.md`, `AGENTS.md`, and the component's `Makefile`. That is the
   one nearest at or above the component's root, the parent of its `spec/` or `docs/` directory, per the same rule. Find
   how to build the project, how to run one test or one suite, and how to regenerate golden files if the project has
   them. Also read the project's suite map and any check rule it states, per "Choosing the Check Scope" in
   `practices/check-scope.md` of the coding standards repo. Fix now, below, needs them.
4. **Test layout.** List the test directories and note how a regression test is shaped here, such as a test function
   in a `_test` file, or an input file with golden sidecars.
5. **Proposals.** Find the proposals directory, its index, and the project's proposal prefix, as the `new-proposal`
   skill does. You need these only if a bug turns out to need a proposal.
6. **Shell tools.** Note whether the `cg_run` and `cg_run_many` MCP tools are available.
7. **Commits.** Read whether the project's rules allow commits on the user's behalf. Run `git status` in the project
   repo, and in the specs repo when the bugs directory links there. A submodule shows in its superproject as one
   modified path, so run `git -C <submodule> status` too for each submodule a fix may touch. See "Submodules and Other
   Repos" in `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md`. Note every file that is already changed. This run never
   commits those. Read each repo's commit style, per `${CLAUDE_SKILL_DIR}/../../rules/commit-style.md`.

If the build command cannot be found, ask for it with AskUserQuestion before Step 3. Apart from the component in item 1,
that is the only question this step may raise.

## Step 2: Select the oldest genuinely-open bug

1. From the index table, collect every row whose Status is `open`. Sort them oldest first by the `YYYYMMDD` filename
   prefix.
2. Walk the candidates oldest first. Open each bug file and read its own status line. The format drifts across files,
   so handle all of these:
   - `Status:` and `**Status:**`, in any casing, such as `fixed`, `Fixed`, or `Resolved`.
   - Trailing annotations, such as `fixed 2026-05-25` or a reference to the work that fixed it.
   - Compound forms, such as `Resolved (for X), Open (for Y)`. Treat it as open if any part is open.
   - `accepted` means a fix was chosen but not yet implemented. It is still open.
3. **The index can be stale.** If a candidate's file already reads as closed (`fixed`, `resolved`, `not-reproducible`,
   `by-design`, or `wont-fix`) while the index says `open`, update the index row to match the file. Note the
   reconciliation and keep walking. This is bookkeeping, not the run's work.
4. **Skip recently-triaged bugs.** A `Triaged:` line in any formatting, such as `**Triaged:** 2026-07-16 (...)`, records
   an earlier run that ended inconclusive. If its date is within the last month, skip the bug, note the skip, and keep
   walking. An older date no longer shields the bug.
5. The first candidate that is open in its file and not shielded is the bug you work. If none remain, report that and
   stop.

## Step 3: Verify whether it still reproduces

1. Read the whole bug file: the observed behavior, the repro, the files involved, any workaround, and any chosen or
   possible fix. A `Validation:` line means the filer could not confirm the bug. Once this run classifies it as FIXED
   or STILL A BUG, remove that line. Every other outcome keeps it.
2. **Look for an existing regression test first.** Search the test directories for one that exercises this bug. Grep
   for the repro's distinctive input, the error string, or the bug's short name. If such a test exists, run just that
   test against the current build. A passing regression test is strong evidence the bug is fixed.
3. Build the project.
4. Reproduce the bug best-effort, using the exact snippet, commands, and flags from the report.
5. When it reproduces, do "Purpose, reach, and harm" below. A claim that is true, or a function that can be made to
   misbehave, is not yet a bug.
6. Shell discipline:
   - When `cg_run` is available, run commands through it. It captures stdout and stderr separately, so you never need
     redirection such as `>` or `2>&1`.
   - Run each command as its own call. Do not chain commands with `&&`, `||`, or `;`.
   - Follow any stricter rule the project's hooks enforce.
7. Classify the outcome. Take the first one that fits:
   - **FIXED.** It no longer reproduces, and the behavior is now correct.
   - **INCONCLUSIVE.** It is flaky, race-dependent, slow, or environment-specific, and did not reproduce
     deterministically. Never close an inconclusive bug as fixed.
   - **BY DESIGN.** It reproduces, and a contract says the behavior is intended. The contract is a doc, an ADR, a test
     that asserts the behavior, or a decision the user recorded. Name it by file and line. Your own reading of what the
     code does is not a contract. Code that disagrees with its own docs is not by design.
   - **PURPOSE UNKNOWN.** It reproduces, and no source says what the feature is for. Whether the behavior is wrong then
     rests on a guess.
   - **NOT REACHABLE.** It reproduces only from a state or an input that nobody produces in normal use, or that nobody
     can show anyone produces.
   - **NO HARM SHOWN.** It reproduces, and someone meets it, but no source shows that anyone is worse off. The harm
     rests on a threat model or a sensitivity that somebody assumed.
   - **STILL A BUG.** It reproduces deterministically, and it defeats the purpose you cited. You can name who meets it,
     and what they lose.

### Purpose, reach, and harm

Answer the three questions by "Purpose, Reach, and Harm" in
`${CLAUDE_SKILL_DIR}/../../project-management/tracking.md`. Read that section now. Record each answer in the bug file,
next to the status.

The lines may already be there, from the filer or an earlier run. Check what they cite before you rely on them. A harm
the filer stated is a claim like any other. Open its source.

Read the project's threat model file before you judge the harm. It is the `threat_model` path that Step 1's `locate`
printed. See "Threat Model" in the same `tracking.md`. A line under its `## Stated` list is a source. No file, or no
line that covers the case, means the harm has no source there.

Judge the bug against the purpose you cited. A case the feature was never meant to handle is BY DESIGN when a source
says so. When no source does, it is PURPOSE UNKNOWN. A reach of `none` or `unproven` is NOT REACHABLE. A harm of
`unknown` is NO HARM SHOWN.

## Step 4: Act on the outcome

The questions here come after verification, because they depend on its outcome. Each outcome asks at most once, in a
single AskUserQuestion call. An answer that moves the bug to another outcome lets that outcome ask its own question.

### FIXED: close it

1. Set the file's status to `fixed` with today's date, such as `**Status:** fixed 2026-05-25`. Add or fill a `Fixed:`
   line with the date.
2. Identify what fixed it, best-effort. Scan `git log`, `history.md`, `queue.md`, and the proposal index for the
   responsible change. Record a commit hash and subject only if you can identify it confidently. Do not guess.
3. Set the index row's Status to `fixed`.

### BY DESIGN: confirm, then close

Closing a bug as by design says callers may rely on the behavior. Only the user makes that call. Quote the contract in
the question text, with its file and line, so the user can check it. Offer three options in one AskUserQuestion call:

- **Close as by design (Recommended).** Set the file's status to `by-design` with today's date, such as
  `**Status:** by-design 2026-11-27`. Add a `**Resolution:**` line under it that cites the contract. Set the index row
  to `by-design`.
- **Treat it as a bug.** The user says the behavior is wrong, so the contract is wrong too. Go to "STILL A BUG", and
  name the contract among the files the fix touches.
- **Amend the bug report.** Append the contract you found and the confirmed repro. Add a `Triaged:` line with today's
  date, such as `**Triaged:** 2026-11-27 (reproduces; may be by design)`. The bug stays open.

### PURPOSE UNKNOWN: ask what it is for

Never pick a purpose yourself, and never estimate a fix.

Ask the user in one AskUserQuestion call. The question text says what the behavior is, and where you looked for its
purpose. Give one option per purpose the evidence allows. Each option says whether the bug would then be real. Mark the
one the evidence supports best, and name that evidence. Add an option that amends the report and leaves the bug open.

Record the answer on the `Purpose:` line as the user's, with today's date. Then classify the bug again. That line is a
decision the user recorded, so it can serve as the contract for BY DESIGN.

When the user leaves it open, add a `Triaged:` line with today's date, such as
`**Triaged:** 2026-11-27 (reproduces; purpose unknown)`.

### NOT REACHABLE: offer to close

Put the paths you traced in the question text. Offer three options in one AskUserQuestion call. Recommend the first when
the trace shows that nobody reaches the bug. Recommend the second when reach is only unproven, and list it first.

- **Close as won't fix.** Act as "Won't fix" below says. The resolution names the trace.
- **Amend the bug report.** Act as "Amend the bug report" below says, without an estimate. Name the check that would
  settle the reach.
- **Fix it anyway.** The user accepts a fix for a case nobody meets today. Go to "STILL A BUG".

### NO HARM SHOWN: ask whether it matters

Never pick a threat model yourself. Never estimate a fix, and never offer one. The user has not yet said that anything
is wrong.

Ask the user in one AskUserQuestion call. The question text says what the behavior is, and that you confirmed it. It
says that no source shows a harm, and where you looked. Offer these options:

- **It harms nobody.** Close the bug, as "Won't fix" below says, without an estimate. The resolution records the
  user's answer, and the conditions that would reopen it.
- **One option per condition that would make it a harm**, two at most. Each states the condition as a fact about the
  project, such as who can read a log. Picking one says that it holds.
- **Amend the bug report.** Append the confirmed repro and the conditions. Add a `Triaged:` line with today's date,
  such as `**Triaged:** 2026-11-27 (reproduces; harm unknown)`. The bug stays open.

Mark the option the evidence supports best, and name that evidence. With no evidence either way, mark the first.

When the user says a condition holds, record it on the `Harm:` line as the user's, with today's date. Then classify
the bug again.

Whatever the user picks, write what they stated to the threat model file, per "Recording an Answer" in `tracking.md`.
A condition they neither confirmed nor denied goes under its `## Not Stated` list. Do not ask whether to record it.

When the user asks why it would matter, answer with what you checked and what nobody has shown. See "When a Bug Is
Challenged" in `${CLAUDE_SKILL_DIR}/../../rules/found-bugs.md`.

### STILL A BUG: estimate, then offer

Estimate the fix before choosing what to offer. Read the code the fix would touch. Do not estimate from the bug report
alone.

1. **Size.** Pick one:
   - **Small.** One or two files in one place. One regression test validates it.
   - **Medium.** Several files in one subsystem, or a shared helper with a few callers. It still lands as one change
     and one test run validates it.
   - **Large.** It crosses subsystems, changes a public interface, file format, or wire format, needs a migration, or
     is hard to validate.

2. **Design decisions.** List each choice the fix forces, such as where the check lives or which of two behaviors wins.
   Judge each one:
   - **Trivial.** The bug already records a chosen fix. Or one option is clearly better on correctness, robustness, or
     performance, and you can say why in one sentence. Or the choice follows an existing pattern in the codebase.
   - **Non-trivial.** Two or more options are equally correct, equally robust, and equally performant, so picking one is
     a judgment call. Or an option changes behavior a user or caller can observe beyond the bug itself.

   A design call the bug file names is non-trivial, wherever the file names it. You may not judge it trivial, even when
   one option looks complete. Only a recorded decision settles it: the user's answer, an accepted ADR, or a proposal's
   Decision Log entry. Cite that decision by file and line. An As built note and a pattern elsewhere in the code are not
   decisions. Give your ranking as the recommendation instead.

   Judge every other decision yourself. The size on an `Estimate:` line already in the bug file is an earlier guess, not
   a verdict. When you can name one option as the complete fix, a decision the file does not name is trivial. Options
   are not equal when one fixes the behavior and another only rewrites the docs to match it.

   A constraint in the bug file, such as "do not edit the vendored file", is an earlier note, not a decision. When it
   rules out an option, list the option that drops it, and say what dropping it costs. A patch to carry, a new
   vendoring step, and a cheaper fix already built are costs. They never make an otherwise less robust option the
   complete one. See "A downside counts only at its own rank" in `${CLAUDE_SKILL_DIR}/../../rules/decision-making.md`.

3. **Record the estimate.** Add an `Estimate:` line next to the status, such as
   `**Estimate:** small; no open design decisions`. Name each non-trivial decision when there is one.

Then offer options in one AskUserQuestion call. Put the estimate and each decision's resolution in the question text,
so the user can check your reasoning. For Fix now, also put in the expected check list and its worst case, per
"Output" in "Choosing the Check Scope" in `practices/check-scope.md` of the coding standards repo. Derive the list from
the files the estimate says the fix touches. Give each suite its reason. The worst case is the full suite, its recorded
cost, and each suite that needs the screen left alone. The estimate picks which option comes first:

| Estimate                                     | First option (Recommended)                                   | Other options                        |
|----------------------------------------------|--------------------------------------------------------------|--------------------------------------|
| Small or medium, all decisions trivial       | Fix now                                                      | Amend the report, won't fix          |
| Small or medium, a non-trivial decision      | Fix now, with one option per approach for that decision      | Open a proposal, amend the report    |
| Large, or several non-trivial decisions      | Open a proposal                                              | Fix now, amend the report, won't fix |

A proposal exists to settle design questions. Do not recommend one when every question is already settled.

The user may always close a real bug as won't fix. The middle row has no room for it under the tool's limit of four
options. There, say in the question text that answering "won't fix" through Other closes the bug.

When Fix now carries one option per approach, rank the approaches by "Choosing Options" in
`${CLAUDE_SKILL_DIR}/../../rules/decision-making.md`. The recommended approach comes first. Before you mark it, answer
the user's question for them: which approach is most correct and most robust? Mark that one. When your answer names an
approach as the complete one, the decision was trivial. Go back to step 2 and resolve it there.

A design call the bug file names is the exception. Ask about it, with that approach first.

- **Fix now.** If the user accepts:
  1. Write the regression test first, in the suite and shape the project uses. Run it and confirm it fails for the
     reason the bug describes. A test that passes before the fix does not cover the bug.
  2. Implement the fix, following the approach the bug records, the one you resolved as trivial, or the one the user
     picked.
  3. Run the formatter, then the regression test. Regenerate golden files only through the project's update target.
  4. Derive the check scope, per "Choosing the Check Scope" in `practices/check-scope.md` of the coding standards repo.
     Take the actual changed files. Run the reach check, per "The reach check". When the project names globs, match the
     changed files against them. Otherwise start a fresh `design-critic` agent for the reach check. Give it the
     changed files, and do not tell it what verdict you expect. Build the list by "Building the list". Run at least
     the list the user approved in the question. Run what the changed files add as well. Say what widened and why. Run
     each suite as its own command through `cg_run` when it is available. Ask nothing new. A widening stays inside
     the worst case the user saw. The run never takes the full suite on its own, unless the project's stated check rule
     says so, or the list builds to it.
  5. Close the bug: status `fixed` with today's date, and a short fix note naming the files changed and the observable
     behavior change. Set the index row to `fixed`.
- **Open a proposal.** If the user accepts:
  1. Create a `draft` proposal following `${CLAUDE_SKILL_DIR}/../../project-management/proposals.md`. Use the next
     sequential number and the project's prefix. Carry the bug's research into its Motivation. Carry each non-trivial
     decision into Design Decisions as an open question.
  2. Add the proposal to the proposal index.
  3. Set the bug's status to `proposed` and link the proposal, so later runs skip it. Set the index row to `proposed`.
- **Amend the bug report.** Append what this run learned to the bug file: the confirmed repro, the files involved, and
  the estimate. Add or update a `Triaged:` line with today's date, such as
  `**Triaged:** 2026-07-16 (still reproduces; small fix, deferred)`. The bug stays open.
- **Won't fix.** If the user chooses it, append the confirmed repro and the estimate to the bug file. Set the file's
  status to `wont-fix` with today's date. Add a `**Resolution:**` line under it with the user's reason, in their words.
  When they gave none, write `declined by the user` and the date. Set the index row to `wont-fix`.

### INCONCLUSIVE: do not close

Report what you tried and why reproduction was inconclusive. Treat the difficulty as added complexity. Offer two
options in one AskUserQuestion call: open a proposal (then mark the bug `proposed`), or append Investigation Notes to
the bug file recording what was tried. Do not leave the bug silently untouched, and do not close it.

With either choice, add or update a `Triaged:` line next to the status with today's date, such as
`**Triaged:** 2026-07-16 (not reproducible; see investigation notes)`. The bug stays open, but the next month of
runs skips it.

### Unattended outcomes

In unattended mode, Step 4 acts by this table instead of asking. Every outcome skips Step 5 and ends the run with the
report in Step 6.

| Outcome                                              | Action                                                                   | Report                |
|------------------------------------------------------|--------------------------------------------------------------------------|-----------------------|
| FIXED                                                | Close it, as "FIXED: close it" says                                      | `closed`              |
| BY DESIGN                                            | Append the contract and the repro. Leave it open. Add no `Triaged:` line | `by-design-candidate` |
| PURPOSE UNKNOWN                                      | Record the `Purpose:` line. No estimate. Add no `Triaged:` line          | `purpose-unknown`     |
| NOT REACHABLE                                        | Record the `Reach:` line. No estimate. Add no `Triaged:` line            | `unreachable`         |
| NO HARM SHOWN                                        | Record the `Harm:` line. No estimate. Add no `Triaged:` line             | `harm-unknown`        |
| STILL A BUG, small or medium, every decision trivial | Record the estimate. Write no fix yet                                    | `fix-candidate`       |
| STILL A BUG, large, or any non-trivial decision      | Record the estimate. Add no `Triaged:` line                              | `needs-design`        |
| INCONCLUSIVE                                         | Append Investigation Notes and a `Triaged:` line, as above               | `inconclusive`        |

Unattended mode never sets `by-design` or `wont-fix`. Only the user closes a bug either way. A `by-design-candidate`
report names the contract by file and line. Like `needs-design`, it gets no `Triaged:` line, so the user's next
interactive run finds it.

A `purpose-unknown`, `unreachable`, or `harm-unknown` bug is never fixed unattended, however small the fix looks. It
gets no `Triaged:` line either, for the same reason. The report says where you looked for the purpose, which paths you
traced, or what would have to be true for the behavior to harm someone.

A `needs-design` bug gets no `Triaged:` line on purpose. The line would also hide it from the user's interactive runs
for a month, and those runs are where its design gets settled. The estimate keeps the next run from redoing the
analysis.

A `needs-design` or `fix-candidate` report quotes the `Purpose:`, `Reach:`, and `Harm:` lines. The caller has all three
challenged.

A `fix-candidate` report lists each design decision and why it is trivial, and the files the fix would touch. The
caller has the estimate checked. Then it may run you again as `unattended fix <bug file> [build command]`. In that run,
skip Steps 2 through 4. Read the bug file and its estimate, then follow "Fix now" steps 1 through 3, and step 5. Skip
step 4.

The caller owns the check that decides the commit. Run only the formatter and the regression test. Then name the tests
the fix's changed files reach. They only add to the scoped set the caller builds. A wrong name costs time, never
coverage. Report one of these:

- `fixed`: the regression test failed before the fix and passes after it. List every file you changed, and the tests
  they reach.
- `test-did-not-fail`: the regression test passed on the unfixed code. Stop there. Write no fix.
- `suite-failed`: the fix is in, but the regression test fails. Name it.

On `test-did-not-fail` and `suite-failed`, leave every edit in place for the caller to stash.

## Step 5: Commit

Every outcome edits files, even one that only appends notes. Commit those edits before the report, so no run's work is
left lying in the working tree. Unattended mode skips this step. Its caller commits.

When the user asked for a commit, or the project's rules allow commits on the user's behalf:

1. Run `git status` again, in each repo Step 1 checked. Commit only the files this run edited. Leave out every file
   Step 1 found already changed, even one this run also touched. The report names it instead.
2. Commit each path in the repo that owns it, naming the paths in the commit itself:
   `git -C <owning repo> commit -- <paths relative to it>`. See "Submodules and Other Repos" in
   `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md`.
3. Commit a fix, its regression test, the bug file, and the index together. When the bugs directory is in a separate
   specs repo, commit the fix and its test in the code repo, then the bug file and the index in the specs repo. A fix
   inside a submodule is committed in the submodule first. The code repo's pointer bump is then a commit of its own.
4. Commit every other outcome as one commit of the bug file, the index, and any new proposal and proposal index row.
   The threat model file goes in that commit when this run wrote it.
   Commit the index rows Step 2 reconciled in a commit of their own, before it.
5. Run `git status` once more, in each of those repos. Every file this run edited is committed, or the report says why
   it is not.

Otherwise, do not commit. The report lists every file this run edited and says they are uncommitted.

## Step 6: Report

Summarize concisely:

- Which bug was selected, and any index rows reconciled or bugs skipped along the way.
- The verification outcome, and how you reached it: what you built and ran.
- The purpose, the reach, and the harm you recorded, with their sources.
- The action taken: closed as fixed, closed as by design with its contract, closed as won't fix, purpose or harm asked
  and the answer, fix offered and its result, proposal opened, or inconclusive.
- Each line this run wrote to the threat model file.
- Each commit subject. Or the files left uncommitted, and why.

In unattended mode, the first line of the report is the outcome word from "Unattended outcomes", alone. Follow it with
the bug file's path and every file this run edited.

## Rules

- One bug per run. After acting on the selected bug, stop.
- Step 4 asks after verification on purpose, because what to offer depends on the outcome. This is an exception to
  the ask-once flow in `skills/README.md`. Step 1 asks only for a component when `locate` finds several, and for a
  build command it cannot find. Unattended mode asks nothing.
- Never push. Commit by Step 5. A run that may commit and ends with its edits uncommitted is not done.
- Never fix or estimate a bug whose purpose you cannot cite, whose reach you cannot show, or whose harm no source
  shows, unless the user says to.
- Resolve a trivial design decision yourself and state why in the question. Ask about every non-trivial one. Never
  break a tie between equally good options on your own.
- A fix always lands with a regression test that failed before it.
- Keep bug, milestone, and proposal IDs out of source code, comments, and diagnostic strings, per
  `${CLAUDE_SKILL_DIR}/../../rules/work-discipline.md`. They belong in bug files, proposals, and commit messages.
