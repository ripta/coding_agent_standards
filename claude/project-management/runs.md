# Runs

The policy `/work-on` and `/work-queue` follow while they plan and build milestones. It holds what no other doc owns.
Each command keeps its own steps, and says who does what here.

## Shared by Both Commands

### Review Triage

A review brings findings from the `reviewer` and `adr-impact` agents, beside the results of `proposals.py check` and
`proposals.py freeze`. The `reviewer` agent's "Output" contract says what each disposition means. This section says what
happens to each item.

- A `fix-directly` finding is fixed. That covers comment-craft, style, and plan-conformance findings.
- A `verify-first` finding is traced before it is acted on. A `PLAUSIBLE` correctness or security finding is one. Trace
  the failure it describes. Fix it only if the trace confirms it.
- A shortcut the plan did not approve is traced too. Confirm it in the code first, then fix it the way the plan
  specified.
- A `CONFIRMED` correctness or security finding is fixed.
- An amendment finding, a `check` finding, and a freeze hunk with origin `row` are fixed. Fixing a hunk undoes what the
  freeze does not allow.
- The exception is a text hunk in a proposal whose `corrections_logged` is above zero. It may be a correction of fact,
  so follow the reviewer's judgment on it.
- A decision whose `**Decided by:**` line says `user` changes only on the user's answer. Record the
  `**Pending override:**` line, then ask, at once or at the run's end. See "A User's Decision" in
  `rules/decision-making.md`.
- A finding that meets "Correctness Fixes" in `project-management/proposals.md` is not an amendment. Apply it as a
  `**Correctness fix:**` line, per that section, and report it.
- A freeze hunk with origin `other` or `unknown`, and a finding with disposition `user`, are never acted on. Another
  session may have made that edit. Report it to the user.
- An ADR conflict is triaged like a correctness finding of the same verdict. When honoring the ADR would change the
  approved plan, the options include amending the ADR and documenting a deviation in the proposal, per "Deviating from
  an ADR" in `project-management/design.md`.
- An `ADVISORY` conflict is mentioned. It never blocks.
- Check each uncovered decision `adr-impact` reports against the bar in the "What Earns an ADR" section of
  `project-management/design.md`. Record each that passes as `Undecided` in the originating proposal's Decision Log, per
  "Recording ADR Candidates" in `project-management/design.md`. Skip one the log already holds. Do not write an ADR
  unless the user asks.
- A wrong finding is not applied, and the reason is recorded.

### Plan Contents

The plan of each milestone holds these, among whatever else its command asks for:

- Files to modify or create
- Implementation approach, referencing existing code and patterns to reuse
- Completeness: the root cause the milestone addresses, and whether the approach fixes it fully. Picking an approach is
  a choice, even when only one seems obvious. If a more complete approach exists, name what this one leaves undone.
  Count any investment the touched code needs, as defined in `decision-making.md`
- Tests: the test that verifies each fix. A bug fix has a regression test that failed before the fix. Feature work has a
  test that verifies it whenever that is possible. A security change has tests by default

## Approved Runs Only

Only an approved `/work-queue` run follows the rest of this document.

### Dependencies and Holds in a Run

`project-management/plans.md` "The Queue File", "Other Projects' Proposals", and "Awaiting Deploy" define a met,
blocked, unresolved, and awaiting deploy dependency. A run sorts the others into two classes:

- In-run: its state is `unmet`, and every milestone it waits on is in this run. The row waits for the run to finish
  them. A deploy dependency is never in-run, since the run cannot deploy.
- Unmet: anything else.

A row is held when the notes hold it, or when it has an unmet, blocked, or unresolved dependency. It is also held when
an earlier row of its proposal is held, or when it depends on a held row. A row gate the user says is not live holds its
row too. A leftover row branch holds its row. See `/work-queue` "Leftover branches".

A held row stays in the plan, but no milestone of it runs. Holding a row never blocks the other rows. A dependency cycle
among rows in the run is a blocker.

A `live_after` entry that is unmet, or that the user says is not live, holds only its milestone and the milestones after
it in the row. The milestones before it still run. Mark the held ones HELD.

These are the only ways a row or milestone is held. A check only the user can perform never holds one. Examples are a
live trial, a test in the user's browser, or the user's ruling on a trial's outcome.

Build everything up to that check. When the rest of the milestone's checks pass, mark it `DONE` and say in its As built
block which check is left to the user. A parallel row's milestone stays `IN PROGRESS` until the row integrates, as
`/work-queue` "Parallel rows" says. When the proposal makes that check a condition of `DONE`, split it into a new
milestone by amendment, as `/work-queue` "Implement each milestone" describes. Then run everything before it.
