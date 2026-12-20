---
name: schedule-proposal
description: |
  Schedule accepted proposals (PROJ-NNN) by adding their milestones to the
  project's queue. With no ID, recommends which to schedule and asks. Spec-only:
  edits queue.md and the proposals' Decision Logs. No code planning or
  implementation. Invoked as `/schedule-proposal [PROJ-NNN ...]`.
model: sonnet
allowed-tools: AskUserQuestion, Read, Write, Edit, Glob, Grep, Bash
---

You schedule one or more proposals by adding queue rows for their milestones. This is spec-only. You do not plan code,
scan the codebase, or implement anything. Your only artifacts are `queue.md` and the proposals.

The queue lives in `${CLAUDE_SKILL_DIR}/../../project-management/plans.md`. Metadata, status vocabularies, and
milestone references live in `${CLAUDE_SKILL_DIR}/../../project-management/tracking.md`. The proposal format lives in
`${CLAUDE_SKILL_DIR}/../../project-management/proposals.md`. All three are bundled alongside this skill. They are the
only source for the formats, and this skill does not carry its own copy. Always defer to a project-specific deviation
when one exists.

`${CLAUDE_SKILL_DIR}/../../scripts/proposals.py` reads the queue and the proposals. Run it with `python3` and
`--proposals-dir <dir>`. Use it rather than parsing the files by hand. It resolves another project's proposals through
the `## Other proposals` entries in `queue.md`. Pass any `--proposals-for PREFIX=PATH` override the user gives to every
call.

## Inputs

The skill's arguments are proposal identifiers such as `PROJ-033`, or none. If one is malformed, ask for it with
AskUserQuestion, on its own, before anything else. With none, Step 2 recommends candidates and asks which to schedule.

Several proposals make one batch. Steps 3 to 8 then cover the whole batch at once, with one question call. Its answers
are the approval.

## Workflow

### Step 1: Load the standards

Read `plans.md`, `tracking.md`, and `proposals.md` from `${CLAUDE_SKILL_DIR}/../../project-management/`. If any cannot
be read, stop and tell the user this skill is installed without its standards. Do not schedule from memory.

Then check the project for deviations. Look in its `CLAUDE.md`, `AGENTS.md`, and any local planning doc. If a project
convention conflicts with the standard, follow the project.

### Step 2: Locate and validate, without asking

Do all of this before any question.

1. **Directories.** Find the proposals directory with `python3 ${CLAUDE_SKILL_DIR}/../../scripts/proposals.py locate`,
   per "Lookup Rule" in `tracking.md`. It needs no `--proposals-dir`. It finds the nearest of the common locations
   (`spec/proposals/`, `docs/proposals/`, `proposals/`). When it reports several candidates, ask which component, with
   AskUserQuestion, and run it again with `--start` set to a path in that component. This is the one question that
   comes before detection. When it reports none, tell the user there is nothing to schedule, and stop. The directory
   may be a symlink into a separate specs repo. Follow it. Run
   `python3 ${CLAUDE_SKILL_DIR}/../../scripts/detect_era.py --specs-dir <specs dir>`. If it reports era 0, 1, 2,
   `mixed`, or `partial`, the project has not finished migrating to era 3. Stop and tell the user to migrate first, with
   `/migrate-era`. Era 3, or no era at all for a project with no scheduled work yet, may go on.

2. **Queue.** Read `queue.md` in the proposals directory, and `history.md` when it exists. Together they are the
   queue, and "queue row" below means a row in either file. If `queue.md` does not exist, this is the project's first
   scheduled work. Step 5 creates it in the form `plans.md` "The Queue File" gives.

3. **Recommend, when no ID was given.** Run `proposals.py candidates --proposals-dir <dir>`. Show its tiers, as
   `plans.md` "Choosing What to Schedule" describes, in its order. For each candidate, give its unscheduled milestones,
   what it unblocks, the open bugs it cites, its `**Created:**` date, and a one-line reason drawn from its `motivation`.
   Name what each waiting candidate waits on, and each not-schedulable one's reasons.

   Then ask which to schedule, with AskUserQuestion in one multi-select call. Offer the first three ready candidates,
   and mark the first "(Recommended)". End with a "Do not schedule" option. Say in the question that "Other" takes any
   IDs from the list, such as a waiting candidate together with what it waits on. When the ready tier is empty, offer
   the waiting candidates' dependencies that are themselves candidates. When there are no candidates at all, say so,
   route any not-schedulable ones to `proposal-reviewer`, and stop. Stop as well on "Do not schedule".

   The picks are the batch. Continue as if they had been the arguments.

4. **Batch order.** With several proposals, put each after any proposal in the batch that its Dependencies section
   names. Otherwise keep the order they were given or picked in. A dependency cycle in the batch is a stop.

5. **Proposal.** For each proposal, find `<ID>-*.md` in the proposals directory. If none exists, tell the user and stop.
   Read it and capture the title, `**Status:**`, `**Tradeoffs:**` if present, Dependencies, Design Decisions (Settled),
   Design Decisions (Open), Milestones, Risks, and the Decision Log.

6. **Validate.** Run `proposals.py check --proposals-dir <dir>`. Stop and report the failed check if any of these is
   true. In a batch, drop only the failing proposal and report it. The others go on, unless one of them depends on it:
   - The proposal's `**Status:**` is anything other than `accepted`.
   - `check` reports a finding on this proposal, such as milestones that are not subsections with a status line, or
     an index row that disagrees.
   - Design Decisions (Open) contains any item. An empty or absent section is fine. Route the user to
     `proposal-reviewer`.

7. **Unscheduled milestones.** List the proposal's milestones that are not `DONE` or `DROPPED` and that no queue row
   names. If there are none, tell the user the proposal is already fully scheduled, name its rows, and stop. A
   proposal may already have some rows. Then the unscheduled milestones must form one or more contiguous ranges that
   follow its last scheduled milestone. A gap between scheduled milestones cannot be filled, since rows of one
   proposal run in order. Stop and tell the user when you find one. Note whether its existing rows carry notes,
   since every row of a multi-row proposal needs one.

8. **A revived proposal.** If the Decision Log has an entry that recorded removed queue rows at a deferral, read the
   ranges, depends-on cells, and notes it recorded. Offer them as the starting layout in Step 4.

9. **Dependencies.** For each `PROJ-NNN` in the proposal's Dependencies, find its state. A proposal earlier in the
   batch counts as `accepted` with queue rows, since its rows land first:
   - `implemented`: the dependency is met. It needs no depends-on entry.
   - `accepted` with queue rows: it becomes a depends-on entry. Name the milestone this work needs, as `PROJ-NNN MN`,
     when the proposal's text says which. Otherwise name the proposal, `PROJ-NNN`. A named milestone that is already
     `DONE` is met and needs no entry, unless it gets a `(merge after deployed)` gate in Step 3.
   - Anything else, or `accepted` with no queue rows: hold it for Step 3. A row that depends on it would be blocked.

   A dependency whose prefix is not this project's lives in another project. Resolve it the way `plans.md` "Other
   Projects' Proposals" describes:
   - Find the prefix's entry under `## Other proposals` in `queue.md`, or the user's `--proposals-for` override. With
     neither, look for the proposals directory that holds that prefix: another app's directory in this repo, a
     submodule, or a sibling checkout. Record the path relative to the directory `queue.md` really sits in, past any
     symlink. It becomes a new entry in Step 5. When you find no directory, or more than one, the path is a question
     for Step 3.
   - Read that project's proposal and its own `queue.md` and `history.md`. Apply the states above against them.
     "Queue rows" means rows in that project's queue. An `accepted` dependency with no rows there is scheduled in that
     project, not this one. Hold it for Step 3 as a blocked dependency.
   - An existing entry that does not resolve is not yours to edit. Report it, and suggest `--proposals-for` when the
     checkout sits elsewhere on this machine. The row would be held as `unresolved` until the entry resolves.

   Then check for deployment dependencies, per `plans.md` "Detecting Deployment Dependencies". Do not treat a
   separate repo, a consumer, a server, a release, a tag, or a module or version bump as a sign of one. Code
   availability is a plain dependency in every layout. Read the proposal's deploy units and its skew analysis, per
   `proposals.md` "Version Skew":
   - A contract that crosses deploy units, with a skew analysis that names a failing direction that cannot be made
     tolerant: record the entry, and quote the failing direction. It is a row gate candidate for Step 3.
   - A contract that crosses deploy units with no skew analysis: record it as a finding for `proposal-reviewer`. Do
     not ask a deploy question about it.
   - A milestone with a `**Live after:**` line: note it. Only that milestone waits for the deployment, so it needs no
     question and no depends-on marker.

   Every other entry is a plain dependency.

10. **Positions.** Note where new rows can go. A new row goes in `queue.md`, at the end or before any unfinished row.
    A finished row still in `queue.md`, from before `history.md` existed, is not a position. A row must not go above a
    row it depends on, or above an earlier row of the same proposal.

In a batch, every stop in items 5 to 10 that concerns one proposal drops only that proposal, as in item 6.

Report what you found in a few lines before asking anything. Name each plain dependency as plain, each `Live after`
line, each cross-unit contract that lacks a skew analysis, and each dependency in another project with the entry it
resolves through.

Then compute the layout, per "The layout" below, and show it in the same reply. Show the rows as they would be written:
each range, depends-on cell, and note. Show the Decision Log line each proposal gets, and any existing row that needs a
note. Where a Step 3 answer changes a row, show each version, such as the depends-on cell with and without a row gate.

### Step 3: Ask once, up front

Make a single AskUserQuestion call. Every question the scheduling needs goes in that one call. Skip any question the
request or Step 2 already answered. The layout shown in Step 2 is what the answers approve, so this call is the
skill's only approval.

- **Confirm and position.** "Schedule `PROJ-NNN: <title>`, and where?" Always ask. Accepting a proposal is not
  scheduling it, and `plans.md` requires an explicit request. Offer "At the end of the queue", one option for each
  unfinished row it may go before, and a "Do not schedule" option. When there are many unfinished rows, offer the end,
  the next few rows, and let the user name another in "Other". Ask it once for a batch. The batch's rows go together,
  in batch order, at the chosen position. A user who picked the batch in Step 2 already asked for it, so this question
  then confirms only the position.
- **Row gate.** Ask only about the row gate candidates Step 2 found. For each one, ask whether this row must not merge
  until that work is deployed, which makes the entry `PROJ-NNN MN (merge after deployed)`. Quote the failing direction
  from the skew analysis in the option. Only the user decides a row gate. Ask in one multi-select question within the
  same call. Skip it when Step 2 found no candidate.
- **Blocked dependencies.** If a dependency is not `accepted` or `implemented`, or has no queue rows, ask whether to
  schedule anyway. The new row would be blocked until the dependency is scheduled or settled. Fold in each other
  project's path that Step 2 could not find, with one option per candidate directory and "Other" for a typed path. A
  row whose entry the user declines is held as `unresolved`.
- **Splitting.** Ask only when the user's request or a revived layout suggests more than one row, or when other work
  should be built between this proposal's milestones. Each split needs a note saying why. Rows split only along
  milestone boundaries.

Four questions is the cap. In a batch, each question covers every proposal, with one option per entry.

### Step 4: Settle the layout

Apply the Step 3 answers to the layout Step 2 showed, then go on to Step 5. Do not ask for approval again. The answers
already gave it.

One case needs a second question. An answer typed in "Other", such as a position or a split no option offered, can
produce a layout the user has not seen. Show that layout, and ask the user to approve it before writing.

#### The layout

Compute each new row: its milestone range, its depends-on cell, and its note. A note carries the reason for a
dependency or a split. Every row of a proposal that has more than one row needs a note saying why. When this run
gives a proposal its second row, an existing row may lack a note. Never edit it. Name it in the plan, and ask the user
to add the note.

### Step 5: Write the queue rows

Insert each row at its approved position in `queue.md`. Never move, renumber, or edit an existing row, and never edit
`history.md`. If `queue.md` does not exist yet, create it with the heading, the table header, and the new rows.

Add each new entry from Step 2 under `## Other proposals`, below the table, as `- OTHER: <path>`. Create the section
when the queue has none. Never edit an existing entry.

### Step 6: Update the proposal

Update each scheduled proposal:

- Set `**Updated:**` to today's date.
- Add a Decision Log entry: `- YYYY-MM-DD: Scheduled as <range> in queue.md.` Name every row when there are several.
  `tracking.md` allows a Decision Log to name a queue row, because the entry records history.
- Do not change `**Status:**`. Scheduling leaves it `accepted`. Do not change the proposal index.

Milestone numbers named by a queue row are now permanent. Say so in the report.

### Step 7: Verify

Run `proposals.py check --proposals-dir <dir>`, and `proposals.py row --proposals-dir <dir> PROJ-NNN` for each
proposal's first new row. Report each dependency's state from `row`. Fix any `check` finding this run caused. A
dependency this run gave an entry must not come back `unresolved`.

### Step 8: Report

Summarize:

- Each proposal scheduled, and where its rows went.
- Each proposal dropped from the batch, and why.
- Each new row, with its range, depends-on cell, and note.
- Each dependency, with its state, and any that is blocked or unresolved.
- Each `## Other proposals` entry written, with the prefix and path, and each existing entry that does not resolve.
- Each cross-unit contract that lacks a skew analysis, as a finding for `proposal-reviewer`.
- Every file created or edited.
- That the milestone numbers the rows name are now permanent.

## Rules

- Spec-only. No code reads, no Agent sub-tasks for codebase exploration, and no planning beyond what the proposal
  contains.
- Never invent milestones or checks. If the proposal lacks them, route the user to `proposal-reviewer`.
- Detect before asking, then ask once. The pick in Step 2, when no ID was given, comes before that. The Step 3 answers
  approve the layout Step 2 showed. Write nothing before them. Ask again only for a layout an "Other" answer produced.
- Recommend, never pick. Schedule only what the user named or picked.
- Never move, split, or edit an existing queue row or `## Other proposals` entry. Never renumber a milestone.
- Treat any non-`accepted` proposal status as a hard stop for that proposal. Do not change it to make scheduling
  possible.
- Treat any open design question as a hard stop for that proposal, and route the user to `proposal-reviewer`.
- A depends-on cell names `PROJ-NNN` or `PROJ-NNN MN`. Only the user decides `(merge after deployed)`. Ask only when
  Step 2 found a cross-unit contract whose skew analysis names a failing direction. Never write the legacy
  `(deployed)` marker.
- Use the status values from `tracking.md`. Milestones are `NOT STARTED`, `IN PROGRESS`, `DONE`, or `DROPPED`.
