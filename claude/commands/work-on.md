---
description: Plan and implement a proposal milestone
argument-hint: <PROJ-NNN> [M<n>] [--review-loop]
model: opusplan
---

Start by calling the EnterPlanMode tool, before any other action. Skip this
step if the session is already in plan mode.

Once in plan mode, work on the proposal milestone in $ARGUMENTS by following
these steps.

The queue and the rules for working a milestone live in
`${CLAUDE_PLUGIN_ROOT}/project-management/plans.md`. The milestone format,
status values, and amendment rules live in
`${CLAUDE_PLUGIN_ROOT}/project-management/proposals.md`. Read both. Always
defer to a project-specific deviation when one exists.

`${CLAUDE_PLUGIN_ROOT}/scripts/proposals.py` reads the queue and the
proposals. Run it with `python3`. Pass `--proposals-dir` the proposals
directory from step 1 on every call, as the steps below write it. Without the
flag, the script looks for the nearest `spec/proposals/`, `docs/proposals/`,
or `proposals/` above the current directory. Use it rather than parsing the
files by hand. It resolves a dependency on another project's proposal through
the `## Other proposals` entries in `queue.md`. When the user gives a
`--proposals-for PREFIX=PATH` override, pass it to every call.

Whenever a choice comes up, in the plan or during implementation, build the
options by the "Choosing Options" section of
`${CLAUDE_PLUGIN_ROOT}/rules/decision-making.md`. Apply an override only from
a source its "Overriding the Default" names: the project's own instructions,
the proposal's `**Tradeoffs:**` field, or the user this session.

1. Locate the proposals directory with
   `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proposals.py locate`, per "Lookup
   Rule" in `${CLAUDE_PLUGIN_ROOT}/project-management/tracking.md`. Its
   `proposals_dir` holds `queue.md`. When it reports several candidates, ask
   which component, with AskUserQuestion, and run it again with `--start` set
   to a path in that component. When the directory sits in another repo, such
   as a symlinked specs repo, find that repo as "Submodules and Other Repos"
   in `${CLAUDE_PLUGIN_ROOT}/rules/git-workflow.md` says. Proposal edits are
   reviewed there. Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/detect_era.py
   --specs-dir <specs dir>`. If it reports an era other than 3, the project
   has not finished migrating to era 3. Stop and tell the user to migrate
   first, with `/migrate-era`.

2. Parse the argument. `PROJ-NNN M3` names one milestone. A bare `PROJ-NNN`
   means its next unfinished milestone in queue order. A `--review-loop` flag
   changes only step 12.

3. Run `proposals.py row --proposals-dir <dir> PROJ-NNN [M3]`. It finds the
   queue row that names the milestone and reports whether it is ready. Stop
   and tell the user when:
   - The milestone is in no queue row. It is not scheduled. Schedule it only
     when the user asks, per `plans.md` "Scheduling a Proposal"
   - The milestone is already `DONE` or `DROPPED`
   - The proposal is not `accepted`. Do this even when the user asked for the
     work directly. Flag the conflict and ask before going further
   - An earlier row of the proposal, or an earlier milestone in this row, is
     unfinished. Name it
   - A dependency, or the milestone's `live_after` entry, is not met and is
     not `awaiting deploy`. Name each one with its state and reason. A
     `blocked` one needs the user, and a `Replaced by` hint names what to wait
     on instead. An `unresolved` one is held, not blocked: another project's
     proposals cannot be found. Its reason names the prefix and the path it
     tried. Say how to fix it: add or correct the prefix's entry under
     `## Other proposals` in `queue.md`, or pass
     `--proposals-for PREFIX=PATH` when the checkout sits elsewhere on this
     machine. See `plans.md` "Other Projects' Proposals"

   When `ready_once_deployed` is true, the milestone waits only on
   deployments. Each is a `live_after` entry or a `(merge after deployed)`
   dependency in state `awaiting deploy`. A deployment never confirms itself,
   so ask the user whether each deploy is live. Ask in the same
   AskUserQuestion call as the plan's other questions in step 6. A yes lets
   the milestone run. A no holds only this milestone: stop, and tell the user
   it waits on that deploy. See `plans.md` "Awaiting Deploy".

4. Read the proposal. Its Design Decisions carry the design. The milestone's
   bullets are its checks. Read the design documents and ADRs it cites.

5. Explore the codebase to understand the files and patterns relevant to the
   milestone. Use Explore agents for this.

6. Write a plan covering:
   - Context: what problem the milestone solves and why
   - Files to modify or create
   - Implementation approach, referencing existing code and patterns to reuse
   - Completeness: the root cause the milestone addresses, and whether the
     approach fixes it fully. Picking an approach is a choice, even when only
     one seems obvious. If a more complete approach exists, name what this one
     leaves undone. Then ask the user to choose before you call ExitPlanMode.
     Under `/work-queue`, plan the complete approach as a best guess instead.
     Count any investment the touched code needs, as defined in
     `decision-making.md`
   - A breakdown into smaller tasks, where that makes implementation easier and
     debugging simpler
   - Verification: how to test the changes (specific make targets, test
     files). Take each Makefile by the Lookup Rule in
     `${CLAUDE_PLUGIN_ROOT}/project-management/tracking.md`, for the paths the
     plan changes
   - Check scope: how much of the suite the milestone runs. Choose it by
     "Choosing the Check Scope" in `practices/check-scope.md` of the coding
     standards repo. Read the project's suite map and any check rule it
     states. A project's own stated rule, such as `make ci`, wins over the
     heuristic, per `${CLAUDE_PLUGIN_ROOT}/rules/precedence.md`. Otherwise
     show the expected list, derived from the files the plan expects to
     change, with a reason for each suite. Show the worst case too: the full
     suite, its recorded cost, and each suite that needs the screen left
     alone. Name those suites, so the approval covers them. Under
     `/work-queue`, the run plan's scope for this milestone stands here
   - Tests: the test that verifies each fix. A bug fix has a regression test
     that failed before the fix. Feature work has a test that verifies it
     whenever that is possible. A security change has tests by default
   - Proposal updates: the milestone status, the As built block, and any
     amendment the plan already expects

   Before any ExitPlanMode call, write the plan file and wait for that write to
   succeed. Send the exit in a later response. An exit sent in the same response
   runs even when the write fails. Write the plan as literal text, with no
   variables or string methods. Auto mode refuses any other write to that file.

7. Once the user approves the plan, set the milestone's status to
   `IN PROGRESS`.

8. Implement it. Write each fix's test as the plan says. Once the change
   exists, derive the list again from the actual changed files. Run the
   approved list plus whatever those files add. Never run less than the plan
   approved. Say what widened and why, and ask nothing new. A suite the
   approved list named is never left to CI, even when the actual files make it
   gated.

   When the project names path globs for security and persisted-data reach,
   match the changed files against them. Otherwise start a fresh
   `design-critic` agent (`coding-standards:design-critic` when installed as a
   plugin) for the reach check, per "The reach check" in
   `practices/check-scope.md`. Give it the changed files. A reach takes the full
   suite and requires tests, unless the project's own stated check rule says
   otherwise.

9. Update the proposal, per `plans.md` "Working a Milestone":
   - Set the milestone's status to `DONE`, and write its As built block by the
     rules in `proposals.md` "As Built"
   - Amend any decision or milestone text the work changed, narrowed, or
     corrected, per `proposals.md` "Amending a Proposal". Never leave the
     divergence only in the Decision Log. A decision whose `**Decided by:**`
     line says `user` changes only on the user's answer. Ask it first
   - Do not write `implemented` yet. Step 12 does that after the review passes

10. Run `proposals.py check --proposals-dir <dir>`. Fix every finding on
    this proposal.

11. Run `proposals.py freeze --proposals-dir <dir>`. Its hunks with origin
    `row` are edits this work made, and uncommitted edits count as this work's
    own. Undo each one the freeze does not allow. The exception is a
    correction of fact: when the proposal's `corrections_logged` is above
    zero, leave its text hunks for the reviewer to judge in step 12. Leave a
    hunk with origin `other` or `unknown` alone, and name it to the user in
    your response.

12. Review the change with the `reviewer` agent, named
    `coding-standards:reviewer` when installed as a plugin. Tell it the
    proposal milestone, the proposal file, and the specs repo when it differs
    from the code repo. Its proposal edits are the specs repo's working-tree
    diff. The agent reviews the working-tree diff and does not edit code. In a
    superproject, that diff shows a touched submodule as one dirty path. Tell
    it that its review diff includes each touched submodule's own diff, per
    "Submodules and Other Repos" in
    `${CLAUDE_PLUGIN_ROOT}/rules/git-workflow.md`. In
    the same message, spawn the `adr-impact` agent
    (`coding-standards:adr-impact`) on the working-tree diff, and tell the
    reviewer it runs beside it. When `adr-impact` is not available, skip it and
    do not tell the reviewer. This review is the end of the run, so ask the
    reviewer for an ADR review too. Address what they report:
    - Fix comment-craft, style, and plan-conformance findings directly. The
      exception is a shortcut the plan did not approve. Confirm it in the code
      first, then fix it the way the plan specified.
    - Apply `CONFIRMED` correctness and security findings.
    - Verify a `PLAUSIBLE` finding before acting on it. Trace the failure it
      describes. Fix it only if the trace confirms it.
    - Amend the proposal for every amendment finding, as in step 9.
    - Never act on a finding whose disposition is `user`. Report it to the
      user. It concerns an edit this work did not make.
    - Treat an ADR conflict like a correctness finding of the same verdict.
      When honoring the ADR would change the approved plan, stop and ask the
      user. The options include amending the ADR and documenting a deviation
      in the proposal, per "Deviating from an ADR" in
      `${CLAUDE_PLUGIN_ROOT}/project-management/design.md`. Mention an
      `ADVISORY` conflict in your response. It never blocks.
    - Check each uncovered decision `adr-impact` reports against the bar in
      the "What Earns an ADR" section of
      `${CLAUDE_PLUGIN_ROOT}/project-management/design.md`. Record each that
      passes as `Undecided` in the originating proposal's Decision Log, per
      its "Recording ADR Candidates" section. Skip one the log already holds.
      Mention them once, in your final response, per its "Listing ADR
      Candidates" section, and name the proposal file as changed. Do not write an ADR unless the user asks
    - Push back in your response on any finding you disagree with, and say
      why. Do not apply a finding blindly.

    Re-run the project's checks only when the fixes changed code. Run the
    approved scope, widened by the fixes' own changed files. Run the reach
    check on those files the same way as in step 8. A comment-only change may
    skip the tests, but still run the formatter.

    Review is a single pass by default. If `$ARGUMENTS` includes
    `--review-loop`, send the same reviewer a follow-up after applying fixes.
    When the fixes touched an ADR conflict, also run a fresh `adr-impact`.
    Repeat until neither reports actionable findings.

    Once the review passes, finish the proposal:
    - When `row` reported this as the proposal's last unfinished milestone, set
      the proposal to `implemented` and update the proposal index
    - When it was the last milestone in its row, move the row from `queue.md`
      to the end of `history.md`, creating it if needed
    - Run `proposals.py check --proposals-dir <dir>` once more

13. Name the check scope the run used, and why, in your final response and in
    the commit summary. `/work-on` writes no session report. Then summarize
    the work as a commit message, following
    `${CLAUDE_PLUGIN_ROOT}/rules/commit-style.md`. Emit raw markdown. Use only
    the conversation; do not run `git diff`. Before emitting it, check the
    message against `commit-style.md`, including Forbidden Openers. When the
    specs live in a separate repo, say that the proposal edits there need
    their own commit. Say the same for each submodule the work changed, and
    that its pointer bump is a further commit in the code repo. Do not commit
    unless the user asks, or the project's rules allow commits on the user's
    behalf. Never push.
