# Proposals

A proposal describes a feature or change at the design level before implementation begins.

## Lifecycle

```text
draft → designing → accepted → implemented
                       ↓
               deferred / rejected
```

Any status may become **superseded**. Any status except `implemented` may become **retracted**.

- **draft**: Initial concept, incomplete
- **designing**: Under active design; open questions being resolved
- **accepted**: Design finalized, ready for implementation. Scheduling it adds queue rows and leaves its status alone.
  See `plans.md` "Scheduling a Proposal"
- **implemented**: Every milestone is finished, and at least one is `DONE`. See "Milestone Status"
- **deferred**: Paused, with a revisit hook that says when to look again. See "Revisit Hooks"
- **rejected**: Will not implement
- **superseded**: Replaced by a different proposal, from any prior status (with reference to the other proposal)
- **retracted**: No longer in effect, from any unimplemented status (with reason)

## Proposal Document Format

```markdown
# PROJ-NNN: Title

**Status:** draft
**Created:** YYYY-MM-DD
**Updated:** YYYY-MM-DD
**Revisit:** (deferred proposals only) when <condition>; on or after YYYY-MM-DD (<anchor>)

## Dependencies

- PROJ-NNN (if any)

## Impacts

- PROJ-NNN — section(s) of this proposal that affect it

## ADR Deviations

- ADR-NN P1 under C1: why this proposal falls in the carve-out (if any)

## Summary

Brief description of the proposal.

## Motivation

Why this change is needed.

## Design Decisions (Settled)

### Decision title

Decisions made with rationale. A contract that crosses deploy units states its skew behavior. See "Version Skew".

**Decided by:** user, YYYY-MM-DD

## Design Decisions (Open)

Unresolved questions with candidate options.

## Risks

- **Risk description** — likelihood: medium, impact: high.
  Mitigation: how it is reduced or detected early. (Or — Accepted: why it is tolerable.)

## Milestones

### M1: Title

**Status:** NOT STARTED

One-line goal (optional).

- A check the finished work must pass
- Another check

### M2: Title

**Status:** DONE

- A check the finished work must pass

**As built:**

- What implementation found that the checks above do not say

## Decision Log

Minor decisions with dates. Each ADR candidate gets an entry with its
outcome, per design.md "Recording ADR Candidates".

## References

- ADR-NN: decision explanation
```

## Rules

- Sequential numbering per project, prefixed with a short project-specific token in place of `PROJ`. Pick a prefix that
  is easily distinguishable and identifiable for the project (e.g., `HP-001` for hotpod, `RPT-001` for a project named
  Reporting). `PROJ-` is permitted but discouraged when a more specific prefix is available; the prefix is fixed once
  chosen.
- Numbers are permanent and never reused
- One proposal per file
- File naming: `<PREFIX>-NNN-short-description.md` (kebab-case), where `<PREFIX>` is the project-specific token. The
  description is the title
- The title is for clarity. It names the feature or the change in about two to six words, as a noun phrase or a short
  imperative, such as "Export Presets" or "Shard the CI Tests". Never write it as a sentence that states a behavior or
  an outcome, such as "The Export Never Blocks the Main Thread". That statement belongs in the Summary
- An imperative title names the work to do. One that names a property to hold, such as "Never Block the Main Thread",
  is the same sentence without its subject
- Sentence titles a project already has are not a convention to match. `design.md` "Titles" says the same for ADRs, and
  says who renames an old title
- Milestones are plain ordinals counting from 1, and never carry the proposal number as a prefix. Refer to one as
  `PROJ-004 milestone 5`, or `PROJ-004 M5` for short. See `tracking.md` "Referring to Milestones"
- A milestone's number is permanent once any queue row names it. Until then it may be renumbered
- A proposal never depends on a queue row. See `tracking.md` "Dependency Direction"
- A proposal may carry an optional `**Tradeoffs:** expedient — <reason>` line after `**Updated:**`. It lowers the bar
  for design options in the proposal and in the queue rows that implement it. Add it only when the user asks for it.
  See the "Choosing Options" section of `rules/decision-making.md`
- A `deferred` proposal carries a `**Revisit:**` line after `**Updated:**`. See "Revisit Hooks"

## Milestones

A milestone is a subsection of the Milestones section. Its heading is `### MN: Title`. A `**Status:**` line follows,
then an optional one-line goal. Then come plain bullets, each phrased as a check. The bullets are the milestone's
acceptance criteria. There is no separate description and no separate checklist.

A check judges the work. Its result can show the work is wrong, so the milestone is not done until it passes. That holds
when only the user can run it. Examples:

- The user looks at the new settings page and confirms the layout
- A live trial against production traffic meets its error budget
- The user rules on whether a trial's outcome justifies the default

A chore whose timing does not matter is never a check. It shows nothing about the work, and it can happen whenever the
user next touches the place it applies to. List it in the As built block, so the user can find it. Examples:

- Approving external imports in each project, which Claude Code prompts for at that project's next session
- Committing a migrated file in another repo the user owns
- Restarting a long-running session so it picks up a new plugin version

A milestone whose checks read production state that another deploy unit's deployment produces carries a
`**Live after:** PROJ-NNN MN deployed` line, directly after its `**Status:**` line. Only that milestone waits for the
deployment. See `plans.md` "Live Checks".

The bullets are never ticked. A ticked box would be a second record of progress beside the milestone's status.

Rationale goes in Design Decisions or in the goal line, not in a bullet. A measurement or decision-revisit milestone
states its check as a recorded result, such as "the gate result and every slower row are recorded in the As built
block".

### Milestone Status

A milestone's `**Status:**` line is the only record of its execution progress. The values are:

- `NOT STARTED`: no work has begun
- `IN PROGRESS`: work has begun and is not finished
- `DONE`: the work is merged and its checks pass
- `DROPPED`: the work will not be done under this milestone

A milestone is finished when it is `DONE` or `DROPPED`. `DROPPED` is terminal. A dropped milestone is never revived.
New work takes a new milestone number.

Dropping a milestone is a divergence, and needs the user's approval. Its reason goes in the Decision Log, and the
milestone's As built block links to that entry. When the work moved to another milestone, the As built block also
carries a fixed line:

```markdown
Replaced by: PROJ-NNN MN
```

The line names only a milestone that a queue row names, since only those are never renumbered. Until the replacing work
is scheduled, it names the replacing proposal, `Replaced by: PROJ-NNN`.

An `accepted` proposal becomes `implemented` when every milestone is finished and at least one is `DONE`. Whoever
finishes the last milestone writes `implemented` in the proposal and the proposal index.

A check reports each of these:

- A milestone status outside the four values above. A misspelling such as `CANCELED` would otherwise read as pending
  forever
- A `DROPPED` milestone with no Decision Log link
- A `Replaced by` line that names a milestone that does not exist, one that is itself `DROPPED`, or one that no queue
  row names
- An `accepted` or `implemented` proposal whose status disagrees with its milestones, in either direction
- An `accepted` proposal whose milestones are all `DROPPED`. It can never become `implemented`, and its dependents would
  wait silently. The user retracts or supersedes it
- An `accepted` proposal whose milestones are not in this form. Live work must carry milestone status

The check skips `deferred`, `rejected`, `superseded`, and `retracted` proposals, whose milestones may be dropped without
the proposal being built. It also skips history from earlier eras. `scripts/proposals.py check` in the plugin runs it.

### As Built

Each milestone that has started ends with an `**As built:**` block. It records what implementation found: bugs found
and fixed along the way, residuals, measurements, fixture choices, and scope narrowed. A `DONE` or `DROPPED` milestone
always has one, even if it says only "Nothing beyond the checks." The fixed label keeps a note from blending into the
checks above it.

The block follows these rules:

- A bug with its own file is linked, not retold
- Lists of files, symbols, and line numbers are left out. They lose their value once the work merges
- Measurement tables go in one named place, the Decision Log or a linked research document
- A divergence's reason lives only in the Decision Log. The as-built note points to it
- A note that spans milestones goes on the milestone that found it. A note about ordering goes in the queue

Keeping the note beside the milestone text lets a reader check the text against what shipped in one read.

## Amending a Proposal

When implementation changes, narrows, or corrects a decision or milestone, edit that decision or milestone text in
place. A Decision Log entry records the change, its date, what the text said before, and why it changed. Recording it in
the Decision Log alone is not enough. The text a reader trusts would stay wrong.

An amended decision or milestone carries one marker, such as "Amended 2026-10-17; see Decision Log." A later revision
replaces the marker. It does not add a second one. The marker tells a reader the text changed. The log entry keeps the
prior meaning without relying on git history, which does not follow a spec moved between repos.

An amendment to a decision the user made needs the user's answer first. Ask it as "A User's Decision" in
`rules/decision-making.md` describes. A correctness fix is not an amendment, and needs no answer. See "Correctness
Fixes" below. A run that does not ask records a `**Pending override:**` line instead. See "Who
Decided". When the user approves the amendment, set the decision's `**Decided by:**` line to `user` with that date.

Amending a decision that an accepted ADR records changes the ADR too. Otherwise the two disagree. Amend the ADR in
place, and strike any part whose reason failed. Write a superseding ADR only when a different decision replaces it, for
a new reason. See `design.md` "Changing an Accepted ADR".

A proposal that departs from an accepted ADR lists the departure under `## ADR Deviations`. Each entry names the ADR,
its principles, and the carve-outs that cover it. Without a covering carve-out, the entry gives the proposal's own
reason. See `design.md` "Deviating from an ADR".

## Who Decided

Every settled decision ends with a `**Decided by:**` line. It names who made the decision and when:

- `**Decided by:** user, 2026-11-26` when the user chose it. That includes a decision the user stated in the request
  that drafted the proposal, and an option the user picked in a review
- `**Decided by:** proposal-reviewer (autonomous), 2026-11-26` when an agent settled it without asking. Name the tool
  and its Decision Log tag
- `**Decided by:** unknown` when nothing on record says who chose it. Never guess `user`

A decision has one decider. When the user chose a direction and an agent chose the mechanism under it, write them as two
settled decisions. A mechanism written under a direction the user picked is a decision of its own, not the user's. See
`rules/decision-making.md` "Scope Additions".

`proposals.py check` requires the line on every settled decision in a proposal created on or after 2026-11-27. An older
proposal gets the line on each decision a review or an edit touches. Take the decider from the Decision Log: an untagged
entry means the user, a tagged one the tool its tag names. When the log does not say, write `unknown`.

### A User's Decision

A decision whose line says `user` belongs to the user. No agent or process changes it, narrows it, drops it, or defers
it. That covers its wording, even when the direction stays the same. Only the user's own answer changes it. See "A
User's Decision" in `rules/decision-making.md`. A correctness fix is the one exception. It leaves the text alone too,
and adds a line of its own. See "Correctness Fixes".

An agent that recommends something different leaves the decision's text as it is. It adds a `**Pending override:**`
line under the `**Decided by:**` line. The line gives the recommendation, its reason, and the tool that recommends it:

```markdown
**Decided by:** user, 2026-11-26
**Pending override:** declare a number above every past version, since old scripts naming 1.0 would pass the version
check. Recommended by proposal-reviewer (autonomous).
```

Its Decision Log entry carries `(autonomous, override pending)`, or the tag of the tool that recommends it. Work goes on
building on the user's decision until the user answers. Nothing builds on the override instead:

- An open question offers at least one option that honors the user's decision as written. A question whose every option
  assumes the override has decided the override for the user
- No other decision, milestone check, or risk mitigation rests on the override. A mitigation that needs it is part of
  the override. Write it into the `**Pending override:**` line, and leave the risk unmitigated until the user answers

The agent then asks the user, per `rules/decision-making.md`. The option for the user's decision names everything that
keeping it carries, including each risk the override would have mitigated. Picking that option accepts those risks. On
the answer, remove the `**Pending override:**` line:

- When the user keeps the decision, leave its text and its `**Decided by:**` line alone. Record the answer in the
  Decision Log. Mark each risk the option named as accepted by the user. Withdraw anything that was built on the
  override. A keep is final. Do not ask about that decision or those risks again in the same review or run, in any
  wording. A new mechanism for the same concern counts as asking again
- When the user takes the recommendation, rewrite the decision and set its line to `user` with the answer's date. The
  Decision Log entry names both the user's earlier choice and the new one

`proposals.py check` reports a `**Pending override:**` line in an `accepted` or `implemented` proposal. The user answers
every pending override before the proposal is accepted.

### Correctness Fixes

This rule applies to every design and every agent, not only proposals. `rules/decision-making.md` points here.

A user picks a design for what it does. Nobody picks it for a bug it carries. When a design fails as written, fixing
the failure is not a design decision, and asking about it wastes the user's attention. "Keep it broken and record the
risk" is not a second option. Never offer it as one.

A finding is a correctness fix when all of these hold:

- **The failure is shown.** This session traced the code path, ran a probe, or read the failure in the document's own
  text. A critic's claim this session did not check, or a finding still marked `PLAUSIBLE`, does not count
- **The failure is real harm.** It loses or corrupts data, opens a security or trust-boundary hole, lets a caller
  exhaust a resource without bound, breaks an existing caller, stored data, or a wire format, breaks a stated invariant
  or contract, or defeats the goal the decision itself states
- **The fix keeps the direction.** It bounds, guards, exempts, or completes what was decided. It does not reverse the
  decision, drop or defer a feature, or narrow the purpose the decision states
- **No equally correct fix behaves differently.** When two fixes are equally correct and the user would notice the
  difference, the failure still gets fixed. Only the choice between the fixes goes to the user, as a design question.
  Whether to fix is never asked
- **Nothing in the fix needs the user.** It changes no accepted ADR's rule, adds no running cost, adds no dependency,
  and removes no out-of-scope statement. A new mechanism inside the decision's own component, such as a limit, a guard,
  or a record that keeps a stated guarantee, is part of the fix, not a scope addition. A new component, contract, or
  requirement the scope does not hold is still an addition

These stay with the user even when the finding is real:

- A decision the user kept against this same finding, and a risk the user explicitly accepted. A keep is final. See "A
  User's Decision" in `rules/decision-making.md`
- A fix that needs an ADR changed, a direction changed, or any item in the last test above. Ask it as a design question,
  and say it fixes a shown failure

Apply a correctness fix without asking, under any authorization or none, whoever made the decision. It gets no
`**Pending override:**` line and no question. Then make it visible:

- Never rewrite the decision's text or its `**Decided by:**` line. Add a `**Correctness fix:**` line under them. It
  states what changes, the failure it fixes, the evidence, and the tool that applied it, with the date. Outside a
  proposal, say the same in the commit body
- Report each fix in one line, in the next message the user sees, or at a run's gate. Never ask about it there

```markdown
**Decided by:** user, 2026-11-26
**Correctness fix:** a release that ends a held lease is never refused by a rate. A refused release leaves the client
renewing a lease its user gave up, traced in the client's release path. Applied by proposal-reviewer, 2026-11-28.
```

Where the decision's text and the fix differ, the fix governs. The user's text stays theirs, so their `**Decided by:**`
line stays true. Its Decision Log entry carries `correctness fix`, such as `(autonomous, correctness fix)` or
`(correctness fix)`.

A decision may carry several such lines, one per fix. Work builds on the fix, since it is settled. The user may reverse
any fix. Remove its line, record the failure as a risk the user accepted, and log the reversal untagged.

## Decision Log Tags

A Decision Log entry for a decision an agent settled without asking carries the tag its tool defines, such as
`proposal-reviewer`'s `(autonomous)`. An untagged entry means the user chose that decision, at the level of detail the
entry records. The decision's `**Decided by:**` line agrees with its entry. See "Who Decided".

An entry that settles a scope addition also carries `addition`, whoever settled it: `(addition)`, or
`(autonomous, addition)`. Removing or narrowing an explicit out-of-scope statement is an addition.

An entry that records a recommendation against the user's decision carries `override pending`, such as
`(autonomous, override pending)`. See "A User's Decision".

An entry that applies a correctness fix carries `correctness fix`, such as `(autonomous, correctness fix)`. See
"Correctness Fixes".

Tags let a reader, and every check, tell what the user chose from what was chosen for them.

## Implemented Proposals Are Frozen

Once a proposal is `implemented`, only these edits are allowed:

- Corrections of fact in its As built blocks
- Correcting a wrong claim about what shipped
- Links and references, including a new entry in References that links an ADR or another document. The entry may
  wrap onto continuation lines
- An ADR candidate's outcome, edited in place with the date of the change. See `design.md` "Recording ADR Candidates"
- A "Superseded in part by PROJ-NNN; see Decision Log" marker on a replaced decision or milestone
- Decision Log entries that record a supersession. Each says "superseded by PROJ-NNN" or "superseded in part by
  PROJ-NNN", naming the superseding proposal
- Decision Log entries that record a revisit-hook audit, and replacing the hook's date after that audit
- A "Changed by the user on YYYY-MM-DD; see Decision Log." marker on a decision or milestone the user changed, with a
  Decision Log entry on that date that says "Changed by the user". See "Changes the User Decides"
- Removing a `**Pending override:**` line the user answered, with a Decision Log entry that says "Pending override
  answered by the user"
- Status changes the lifecycle allows from `implemented`, such as to `superseded`
- The `**Updated:**` date

Any other change goes to a new proposal.

When the text and the shipped code disagree, the user says which is wrong. When the code is wrong, it is a bug, and the
text stays. When the text is wrong, it is a correction of fact. Its Decision Log entry says "Correction of fact" and
quotes the text it replaces, word for word. The quote ties the entry to its edit. An entry that only paraphrases leaves
the edit for the reviewer to judge.

### Changes the User Decides

The user may change shipped behavior, or reverse part of an implemented proposal, without a new proposal. The frozen
text stays as the record of what shipped. Put the marker "Changed by the user on YYYY-MM-DD; see Decision Log." on its
own line, or at the end of the decision or milestone it changes. Then add a Decision Log entry dated the same day that
says "Changed by the user" and what changed. The marker passes only with that entry.

A `**Pending override:**` line left in an implemented proposal still needs the user's answer. On the answer, remove the
line and add an entry that says "Pending override answered by the user", with the answer. When the user takes the
recommendation, the decision's text stays too. Mark it as a change by the user, as above.

Both forms record the user's own answer. An agent never writes one for a change it chose, or for a change it believes
the user would approve. A change the user did not decide goes to a new proposal.

### The Check

The freeze check enforces this. For each proposal a commit ever marked `implemented`, it diffs the file from that commit
to the working tree, whatever the status says now. That commit is the base, so the commit that writes `implemented` and
the last As built block is never a frozen edit. A proposal imported already `implemented` uses its first commit. A
status change passes only to `superseded`, and a `**Revisit:**` change only with its audit in the Decision Log.

A text edit outside As built passes when a Correction of fact entry quotes the removed text. An ADR candidate's outcome
passes when the text through its claim is unchanged and the new outcome is dated.

The check reports every change outside the list, and says whether the work under review made it. Uncommitted edits count
as the work's own. A change someone else made goes to the user, never to the implementer. `scripts/proposals.py freeze`
in the plugin runs it.

## A Proposal Never Blocks the User

A proposal is a plan. Once implemented, it is a record of what shipped. It has no authority over later work. Standing
principles live only in ADRs. See `design.md`.

- A proposal's decision is never a reason to refuse, delay, or argue against a change the user asks for.
- Before you call a request a departure, read the proposal and quote the text it departs from. A conflict you cannot
  quote is not one.
- When the request does depart, say so in one line, then do the work. An open proposal gets amended. See "Amending a
  Proposal". An implemented proposal stays frozen as the record of what shipped then. The freeze limits edits to the
  proposal's file, never changes to the code.
- A conflict with an ADR is not a veto either. It is a question for the user. See "Choosing Options" in
  `rules/decision-making.md`.

## Revisit Hooks

A revisit hook says when to look at deferred work again. It is one paragraph, which may wrap:

```markdown
**Revisit:** when the parser handles streaming input; on or after 2027-01-15 (two releases after PROJ-012 ships)
```

It carries a condition, an on-or-after date with the anchor that justifies it, or both. A date without an anchor is
not a hook. The anchor says why that date, such as a release, a measurement window, or another proposal landing.

Every `deferred` proposal carries one, after `**Updated:**`. Deferred work that has no proposal becomes a `deferred`
proposal. A deferred decision carries one in its settled entry. See "Deferring Decisions". A guardian rule may carry one
too. See `guardian.md` "Guidance Files".

These three places are the only live hooks. The Decision Log records a deferral in prose, not as a `**Revisit:**` line,
since a log entry is history and its date is never replaced.

When the date passes, an audit is required. Its outcome is one of these:

- Act: the deferred work resumes, or the decision is settled. The hook's line is removed
- Extend: the date moves later, with the reason
- Abandon: the work is retracted or rejected, or the decision is closed. The hook's line is removed

The outcome goes in the Decision Log. Only the user picks it. A guardian rule has no Decision Log, so its outcome goes
in the guardian's ledger. Only extend and abandon apply to a rule. Act would remove the hook line, which an expedient
rule must keep.

`scripts/proposals.py hooks` in the plugin lists every hook in a proposal, with passed dates first. It does not list a
guardian rule's hook. The guardian lists those, at startup and when the user asks. The check reports a hook's structure
only: a `deferred` proposal with no hook, a date with no anchor, or a date that is not `YYYY-MM-DD`. It never reports a
passed date, so no tool fixes one by moving it.

## History from Earlier Eras

A proposal is history from an earlier era when it is no longer live and its milestones are not in the form above. No
longer live means `implemented`, `rejected`, `superseded`, or `retracted`. An era 1 milestone table with a status column
does not count as the era 3 form, though it uses the same status words. See `eras.md`.

The check and the tools skip history. A milestone of an `implemented` history proposal counts as met for a plain
dependency on it. A `(merge after deployed)` gate or a `Live after` line that names it awaits deploy until the user says
the deployment is live. See `plans.md` "Deployment Dependencies".

## Deferring Decisions

When a design question cannot be resolved at proposal time and is intentionally deferred, the deferral must point at a
concrete revisit mechanism. Vague deferrals like "revisit if needed" or "we'll see in implementation" are not
acceptable, because the question gets forgotten.

Acceptable revisit hooks include:

- A specific milestone in the proposal that revisits the question (e.g., "validated under PROJ-004 M5")
- A named follow-up proposal that will be filed to capture the resolution (e.g., "if X is observed, file PROJ-NNN with
  the chosen mitigation")
- A condition tied to a specific artifact, such as golden output review or a performance benchmark, that determines when
  the question is reopened

Every deferred question must move from the Open section to the Settled section as a "decision to defer". Its revisit
hook is captured both in the settled entry and in the Decision Log. A hook with a condition or a date is written as a
`**Revisit:**` line. See "Revisit Hooks".

## Version Skew

A proposal that changes a contract crossing deploy units states its skew behavior as a settled decision. See
`glossary.md` for deploy units. Such contracts include APIs, wire formats, events, shared stored data, and prompts or
payloads one unit sends another.

The analysis covers both directions and names the units on each side:

- Old to new: the deployed version of one unit talks to the new version of the other
- New to old: the new version of one unit talks to the deployed version of the other

A unit that rolls out gradually is also skewed against its own previous version. When the change alters a format that
replicas share or that the unit persists, the analysis covers old and new replicas of that unit too.

Each side must tolerate any version of the other. A deploy order, such as "the service lands first, in its own deploy",
is not a substitute. Rollouts stall, roll back, and overlap. An order the design depends on does not survive them.

A proposal may rely on an ordering only when the analysis shows a failing direction that cannot be made tolerant.
Removing a compatibility path or API version that a deployed unit still calls is one example. Dropping a column the
deployed version still reads is another. The proposal then names that failing direction. `plans.md` "Deployment
Dependencies" defines the queue gate for it.

## Risks

Every proposal carries a Risks section. It describes what could go wrong with the design. That means design-level
exposure, not implementation bugs: wrong assumptions, one-way doors, blast radius, failure modes nobody would notice.

- Each risk states a **likelihood** and an **impact** (low/medium/high) and carries either a **mitigation** (how the
  risk is reduced or detected early) or an explicit **acceptance** with rationale. A risk with neither is an open design
  question and belongs in Design Decisions (Open) instead.
- One-way-door decisions—hard or impossible to reverse after shipping, such as schema or data migrations, published
  API contracts, wire formats, or data backfills—must appear as risks unless the design itself removes the
  irreversibility (e.g., a down-migration, versioned contract, or feature flag), in which case the settled decision
  notes that.
- An ordering that the version-skew analysis cannot avoid is a one-way-door risk. The risk entry names the failing
  direction. See "Version Skew".
- A risk that rests on who may see or do what cites its source, per "Threat Model" in `tracking.md`. An exposure is
  such a risk. With no source, it is an open design question that asks whether the harm is real. It carries no
  mitigation, and no milestone is built on it, until the user answers. The same holds for a Motivation that rests on
  such a harm.
- "None identified" is acceptable only with a one-sentence reason (e.g., purely additive tooling with no consumers).
- A risk rated high likelihood and high impact blocks advancing the proposal to `accepted` until it is mitigated or
  explicitly accepted, with the acceptance recorded in the Decision Log.
- Deferring a risk's mitigation follows the same rules as deferring a decision: it needs a concrete revisit hook (see
  "Deferring Decisions").

## Cross-Proposal Impact

When a design decision in one proposal would change later proposals, the first proposal must note this. Suppose proposal
A has a decision that affects proposals B and C. A's text says so. B and C are updated at the time A is decided,
reviewed, or designed.

The Dependencies section already captures one direction (Y depends on X). The reverse, that X knows Y cares about a
specific part of X, is worth capturing too. Note the impacted proposal *and* the specific section(s) of this proposal
it cares about, not the entirety (unless that's accurate).

This is a recommended practice, not a strict requirement. Prioritize it on:

- Large projects (roughly 100+ proposals) where holding all the cross-references in your head no longer works.
- Projects that draft proposals in waves of 3–4 or more at once, where drift is most likely.

For small projects with one proposal in flight at a time, the maintenance cost usually isn't worth it.

Rot is expected. The list of impacted proposals can grow stale as work progresses. When drift is obvious while editing a
proposal, fix or remove the stale references opportunistically, even if cleanup wasn't why you opened the file. If rot
becomes unmanageable, this approach may be replaced with something else.

## Proposal Index

When creating the first proposal for a project, create an `index.md` in the proposals directory, even if this is the
only proposal that will ever exist. An existing `README.md` index is also accepted. See `tracking.md` "Index File Name".

Contents:

- Optional link to a glossary or other shared references at the top
- A table with columns: Proposal, Description, Status
- One row per proposal, with the proposal ID linking to its file
- An optional dependency graph section for active proposals, topologically ordered with arrows (`←`) pointing to
  dependencies; omit implemented proposals

Example table:

```markdown
| Proposal | Description | Status |
|----------|-------------|--------|
| [PROJ-001](PROJ-001-short-description.md) | Short description | implemented |
| [PROJ-002](PROJ-002-short-description.md) | Short description | accepted |
```

Update the index whenever a proposal is created or its status changes.
