# Tracking

## Cross-Reference Conventions

Documents reference each other using these patterns:

- Proposals list dependencies under `## Dependencies` as a bullet list: `- PROJ-001`
- Proposals list ADRs and other references under `## References` as a bullet list: `- ADR-01: decision explanation`
- Queue rows name milestone ranges: `PROJ-003 M1-M4`
- A reference to another project's proposal keeps that project's prefix: `OTHER-007 M2`. The queue's
  `## Other proposals` section says where that project's proposals live. See `plans.md` "Other Projects' Proposals"
- ADRs list the originating proposal under `## References`: `- PROJ-001 (originating proposal, if any)`

## Referring to Milestones

A milestone belongs to a proposal. Write it `PROJ-004 milestone 5`, or
`PROJ-004 M5` for short. A range is `PROJ-004 M3-M5`.

A milestone is a plain ordinal. It never repeats the proposal number as a
prefix. `PROJ-004 milestone 4.5` is wrong. The wrong form restates a number the
reader already has.

Work has no name besides its milestone ID. A queue row is named by its range.
Prose that needs a common noun for a row says "queue row". The word "phase"
names artifacts from earlier eras only. See `eras.md`.

## Dependency Direction

Design dependencies are expressed between proposals. A proposal never depends on
a queue row.

The queue is derived from proposal dependencies. A proposal that names a queue
row as a dependency inverts that, and makes the schedule load-bearing for the
design. Rows split and reorder. Proposal and milestone IDs are permanent.

- In a proposal's `## Dependencies`, `## Impacts`, Design Decisions, and
  Milestones, reference only `PROJ-NNN`, `PROJ-NNN milestone N`, and the
  `PROJ-NNN MN` short form
- A proposal's Decision Log may name a queue row or a phase from an earlier era,
  because recording what happened is history rather than dependency
- A scheduling dependency goes in the queue row's depends-on cell, and its
  reason in the row's note. See `plans.md` "The Queue File"

## Metadata

Each artifact type uses inline markdown metadata (not YAML frontmatter), but the fields differ by type:

- Proposals: `**Status:**`, `**Created:**`, `**Updated:**`, and `**Revisit:**` when deferred
- Proposal milestones: `**Status:**`, under the milestone's heading, and `**Live after:**` on the line after it when
  the milestone's checks need another deploy unit's deployment
- ADRs: `**Status:**`, `**Date:**`
- Bugs: `**Status:**`, plus `**Validation:**`, `**Triaged:**`, `**Estimate:**`, and `**Fixed:**` when they apply

The colon goes inside the bold, in every artifact type and every field.

## Status Vocabularies

Each artifact type has its own status values. The casing differs by type. This
is deliberate, not drift.

- Proposals use lowercase words: `draft`, `designing`, `accepted`,
  `implemented`, `deferred`, `rejected`, `superseded`, `retracted`
- ADRs use lowercase words: `proposed`, `accepted`, `superseded`, `deprecated`,
  `retracted`
- Proposal milestones use uppercase: `NOT STARTED`, `IN PROGRESS`, `DONE`,
  `DROPPED`
- Bugs use lowercase words: `open`, `accepted`, `proposed`, `fixed`,
  `not-reproducible`, `by-design`, `wont-fix`
- Ideas use lowercase words: `open`, `unclear`, `infeasible`

Each vocabulary is closed. A value outside it is an error, not a synonym. A
check reports it. See `proposals.md` "Milestone Status".

Proposals and ADRs share `accepted`, `superseded`, and `retracted`. Name the
artifact alongside those. Earlier eras used other values, such as `scheduled` for
proposals and `PLANNED` and `COMPLETE` for phases. See `eras.md`.

## Numbering Padding

Padding width differs by artifact type. This is deliberate, not an oversight:

- ADRs: 2-digit (`ADR-01`). Architectural decisions are comparatively rare per project.
- Proposals: 3-digit (`PROJ-001`). Proposal volume is typically higher over a project's lifetime.
- Milestones: unpadded (`PROJ-004 M12`). Milestones are referenced in prose and queue rows, not sorted as filenames.

Keep each artifact type's padding fixed once established; do not repad existing files. These widths are defaults for a
new project. A project that started with another width, such as `ADR-0001`, keeps it, and tools match the existing
files.

## Specs Directory

Spec and design documents may live in a centralized specs directory, symlinked into each project's `spec/` or `docs/`
directory. This keeps individual repos uncluttered while maintaining a single source of truth. If neither `spec/` nor
`docs/` are symlinks, then it means the documents live in the project repository and are committed directly there.

Proposals live in their own subdirectory under this specs directory: `spec/proposals/` (or the `docs/` equivalent). It
holds the proposals, the proposal index, `queue.md`, and `history.md`. This is why `proposals.py locate`, and the
proposal-related skills and commands that run it, look for `spec/proposals/` and `docs/proposals/` as common locations.
They're checking for this directory. A `spec/phases/` directory is history from an earlier era. See `eras.md`.

ADRs are usually named `spec/adrs/`, although legacy projects have no fixed subdirectory name; place them alongside any
existing ADRs, or ask where they should live if none exist yet.

Bugs live in `bugs/` beside the proposals directory, such as `spec/bugs/` next to `spec/proposals/`, or the `docs/`
equivalent. Some projects use `bugs/` at the repo root. The "Lookup Rule" below checks `<proposals parent>/bugs` first,
then `<repo root>/bugs`. Use the first that exists. When none does, create `bugs/` beside the proposals directory. When
the project has no proposals directory either, ask the user where bugs go.

In a repo with several components, a bug goes with the component that owns the code, when components keep their own
specs. The same rule finds that component's bugs directory. See "Bugs" below for the format.

Ideas live in one file, `ideas.md`, beside the proposals directory, such as `spec/ideas.md` next to `spec/proposals/`.
Use the file that exists. See "Ideas" below for the format.

The threat model lives in one file, `threat-model.md`, beside the proposals directory. See "Threat Model" below.

### Index File Name

A proposals directory has exactly one index. So does a bugs directory. It is named `index.md` or `README.md`. A new
index is `index.md`. Skills and commands accept either name.

A directory holding both is out of standard. Consolidate it before any tool updates its index. Merge the rows and any
prose into one file, then delete the other. A tool that finds both stops before editing either one and tells the user.

## Lookup Rule

A repo can hold several components. Each may keep its own specs, Makefile, and `.gitignore`. The ones nearest the code
at hand belong to it. A skill or command that needs them follows this rule and does not search on its own. A project's
own instructions override it.

1. **Specs.** Run `python3 <root>/scripts/proposals.py locate`. The `<root>` is the plugin root that the
   `coding-standards:` line at session start names. The command searches up from the current directory, or from
   `--start DIR`. It takes the nearest proposals directory, as "Specs Directory" names the locations. It stops at the
   repo boundary, a `.git` directory or file. It prints JSON with `repo_root`, `proposals_dir`, `index`, `queue`,
   `history`, `ideas`, `threat_model`, `bugs_dir`, and `bugs_index`. Each is an absolute path, or null when nothing
   was found.
2. **Which component.** A monorepo can keep a proposals directory per component. A root that keeps its own proposals
   directory hides theirs from a search that starts there. A root that keeps none searches below it, checked-out
   submodules included. A single component found there is returned as found, with `found_below` set to true. Pass
   `--start` a path inside the component the work concerns. When several candidates match, `locate` exits non-zero and
   lists them. Ask the user which component, with AskUserQuestion, then run it again with
   `--start`. When none exists, it exits with a distinct code. Follow the creation rules under "Specs Directory" and
   "Bugs".
3. **Makefile and `.gitignore`.** Use the one nearest at or above the target path, up to the repo root. When the changed
   paths span several, use each path's own. A path with none has none. Say so. Do not take a farther one in its place.
   `makefile-helper` uses the nearest Makefile. It may mention the repo root's Makefile when that one differs, but must
   not run it in place of the nearest one.

## Bugs

Each bug is one file, named `YYYYMMDD-short-name.md`. The date is when the bug was first observed. Filing it is covered
by `rules/found-bugs.md`. Verifying it later is the `bug-triage` skill's job. `bug-sweep` runs `bug-triage` over every
open bug in one unattended run.

The file opens with a title that states the wrong behavior in one line. The `**Status:**` line comes right after it.
The status vocabulary is under "Status Vocabularies" above. The sections follow:

- `## Observed`: what goes wrong, as a user or caller sees it
- `## Cause`: the code that produces it, by file and line. Leave this out when the cause is unknown
- `## Repro`: the commands or input that show it, with the expected and the actual result
- `## Fix`: the suggested fix. Name each design call it needs, with its options. A partial fix that already landed is
  recorded here by commit subject
- `## Workarounds`: what works around the bug today, and what to remove once it is fixed. Leave this out when nothing
  does

A bug the filer could not confirm stays `open`. A `**Validation:**` line under the status says what was tried, and that
it did not confirm the bug, such as `**Validation:** not confirmed; the repro needs a second node`. `bug-triage`
reproduces it later.

Three more lines under the status, `**Purpose:**`, `**Reach:**`, and `**Harm:**`, say why the behavior is a bug. The
filer writes all three, and `bug-triage` checks them. See "Purpose, Reach, and Harm" below. A bug filed before these
lines existed may lack them. `bug-triage` adds them.

`fixed`, `not-reproducible`, `by-design`, and `wont-fix` close a bug. The others leave it open. Two of the closed
statuses need a `**Resolution:**` line under the status, which says why the bug closed:

- `by-design`: the behavior reproduces, and it is what the code is meant to do. The line cites the contract that says
  so: a doc, an ADR, a test that asserts the behavior, or a decision the user recorded. Code that disagrees with its
  own docs is a bug, not a design. Only the user closes a bug as `by-design`
- `wont-fix`: the bug is real, and the user decided not to fix it. The line gives the user's reason and the date they
  decided. Only the user closes a bug as `wont-fix`

A bug the filer finds to be by design before filing gets no file. See `rules/found-bugs.md`.

The directory's index opens with a short note on the format, then a table with one row per bug. The columns are Bug,
Status, and Summary. The Bug cell links the file. The file's `**Status:**` line is the authority, and the index mirrors
it. Change both in the same commit.

### Purpose, Reach, and Harm

A claim that is true, or a function that can be made to misbehave, is not yet a bug. Answer three questions from
evidence.

**Purpose: what is the feature for?** Cite the source by file and line. The sources are a doc, a proposal or an ADR, a
decision the user recorded, and the control that sets the behavior, with its label and its default.

- Find the control before you call the intent unknown. Look for the form field, flag, setting, or API field that governs
  the behavior. Search for what writes the value, and for what reads it. A control that nothing reads is itself the
  bug, and its label and default state the intent. Correct the report to say so, and check every other place the
  control should govern.
- Quote any text that describes the current behavior, an As built note included. A fix that contradicts it is a
  non-trivial decision.
- A name, a commit subject, and the shape of the code are hints, not sources. Never infer a purpose from the kind of
  feature it resembles. A check that refuses some input is not a security barrier because such checks often are.

Record it as `**Purpose:** <one sentence>, per <source>`, or `**Purpose:** unknown; searched <where>`.

**Reach: who meets this in normal use?** Trace each path that produces the state or the input. Name the person or the
program that takes one, and the steps.

- Failures that happen to a running system are normal use. Those include a database error, a timeout, a crash, a
  cancelled request, and two requests at once.
- A person who runs a documented command, a build, or the test suite counts.
- An attacker counts when the feature takes input across a trust boundary. Name the boundary and what the attacker
  gains. That gain is the harm, and it needs the source that Harm asks for.
- A direct database write, a hand-made call to an internal service, and a probe test's fake do not count. Neither does
  a response that a third party has never been seen to send.
- When a stored state is the trigger, list every writer. Say whether each one can produce it.

Record it as `**Reach:** <who, and by what steps>`, `**Reach:** none; <the paths traced>`, or
`**Reach:** unproven; <the check that would settle it>`.

**Harm: who is worse off, and what do they lose?** Name the person or the program, and the loss. A loss is a wrong
result, lost data, lost time or money, or access that someone should not have.

- When the behavior defeats the purpose you cited, the harm is that purpose lost. Say what its user no longer gets.
  The purpose's source covers it.
- A harm that the purpose does not state needs a source of its own. An exposure, a privacy loss, and a security hole
  are of this kind.
- That source follows "A Harm Needs a Source" under "Threat Model" below.

Record it as `**Harm:** <who loses what>, per <source>`, or
`**Harm:** unknown; <what would have to be true for it to harm someone>`.

An unknown harm is a question for the user. Ask whether those conditions hold. Never ask which fix to take, and never
list fixes, until the user has said that one does. Record the answer as "Recording an Answer" below says.

The rule in `rules/decision-making.md` that a named failure mode is current ranks the options for a fix. It does not
show that anyone can reach the bug.

## Threat Model

A project's threat model is what its user has stated about who may see and do what. It says who the adversaries are,
who may read what, which data is sensitive, and what a deletion promises. Only the user states it. A session cites it,
or asks.

### A Harm Needs a Source

This rule covers every claim that something exposes, leaks, or endangers. Such a claim can sit in a bug, a review
finding, a proposal's Motivation or Risks, or an option's ranking. A benefit that consists of avoiding a harm is the
same claim.

- The sources are the threat model file, a doc, an ADR, a decision the user recorded, and an access rule in the code
  or the deployment's config. Cite one by file and line.
- For an exposure, name what is exposed and who can now read it. Then show that this reader could not read it before,
  and should not. Cite a source for each. A copy of data in a second place is not a harm. A log, a cache, a backup,
  and a browser's history are such places.
- Never infer a threat model from the kind of data or feature involved, or from an earlier fix. A fix that kept one
  value out of a log does not make every value in that log a secret.
- Data that could be sensitive is not shown to be. Name a stored instance, or the source that says so. An example you
  made up is not evidence.
- A claim with no source is a question for the user. Ask whether the condition holds, before any question about what
  to do. Until the user answers, the claim moves no option, blocks no change, and justifies no fix.

### The File

The file is `threat-model.md`, beside the proposals directory. `proposals.py locate` reports it as `threat_model`. In
a repo with several components that keep their own specs, each component has its own. Read it before you judge a
harm.

The file is optional. A project with none works as before, and no work waits for one. Only a harm claim needs a
source, and the other sources still count. A claim with no source becomes one question to the user. An unattended run
leaves that claim to the user and goes on.

It opens with a title and one line on what it is. Two lists follow:

```markdown
# Threat Model

What the user has stated about who may see and do what in this project.

## Stated

- 2026-11-27: Every signed-in user may read every document.
- 2026-11-27: Only the operator reads the server logs.

## Not Stated

- 2026-11-27: Whether a deleted document must also leave the backups. Asked for `20261127-short-name`.
```

- `## Stated` holds one statement per line, with the date the user made it. Keep the user's meaning, and their words
  where they fit in a sentence.
- `## Not Stated` holds each condition a session asked about that the user did not confirm or deny. It names what the
  question was for. A line here is not a source. It only shows that the question was asked.
- Every line is the user's. Never add your own reading of the code, a guess, or a subagent's claim.
- When the user changes a statement, replace its line and give it the new date. When the user settles a line under
  `## Not Stated`, move it.

### Topics

These are the topics a threat model covers. Use them to see which topic a harm claim falls under, and to phrase the
question when the file is silent. `/threat-model` interviews the user on each one.

A harm claim cannot be judged without the first six:

- **Users and roles:** who signs in, and what each role may read and change
- **Outsiders:** whether anyone unauthenticated reaches the service, and from which network
- **Operators:** who reads the logs, databases, backups, and metrics, and whether they may see user content
- **Sensitive data:** which stored data is private, and which is a credential that works for whoever holds it
- **Second copies:** whether logs, caches, backups, and outside services may hold that data
- **Deletion:** whether a deleted item must also leave those copies, and by when

The rest apply only when the project has the feature:

- **Tenancy:** whether one user or tenant may see another's data
- **Untrusted input:** which inputs come from someone other than the signed-in user, such as uploads, fetched pages,
  and webhooks
- **Shared links:** what a link holder can do, and for how long
- **Third parties:** which outside services receive user data
- **Clients:** whether a browser extension, a CLI, or a mobile app is trusted as much as the server
- **Out of scope:** the adversaries the user has decided not to defend against, such as someone with access to the
  host

A project may state more than these. The list is where to start, not a limit.

### Recording an Answer

When the user answers a question about a harm or the threat model, write the answer to the file at once. This holds
in every kind of session. Do not ask whether to record it.

- When `locate` reports no file, create it beside the proposals directory. When the project has no proposals
  directory, ask the user where it goes.
- Commit it with the bug or the proposal that the answer settled, in the repo that owns the file. Where
  `rules/git-workflow.md` does not allow commits, report the edit.
- Name each line you wrote in your report, so the user can correct it.

## Ideas

An idea is a feature or concern that no proposal covers yet. The ideas file holds them until one becomes a proposal or
is dropped. `idea-intake` checks new ideas against the code, the proposals, and this file, then writes the ones that are
new. `proposal-cleanup` removes an idea once a proposal covers it.

The file opens with a short intro paragraph. Each idea is one `##` section with no sub-headings. A section runs to the
next `##` heading, so a sub-heading would cut it short when it is removed. Each section holds:

- The heading: a short name for the idea
- A `**Status:**` line. The vocabulary is under "Status Vocabularies" above
- A `**Captured:**` line with the date it was written, as `YYYY-MM-DD`
- An `**Extends:**` line, only when the idea adds to something that already exists. It names the feature by file and
  line, the proposal by ID, or the idea by heading. The idea covers only what that thing lacks
- A paragraph on the problem: what the idea is for, and who wants it
- A paragraph on context: the related code by file and line, related proposals, and prior art
- A paragraph on feasibility: a sketch of the approach, its risks, and its open questions

An `infeasible` idea's feasibility paragraph says why, and what would change the verdict. It stays in the file, so the
same idea is not researched again. An `unclear` idea lists the questions it still needs answered. A section with no
status line reads as `open`. Older ideas files are free-form, and a project's own format overrides this one.

In a repo with several components that keep their own specs, an idea goes in the file of the component it changes.

## Markdown Quality

- Use a markdown linter with a shared config. The config is `rumdl/rumdl.toml.template` in the coding standards repo;
  copy it to `.rumdl.toml` at the project root. See `rumdl/README.md` for setup and for why it is copied rather than
  symlinked
- ATX-style headings (`#`)
- Dash-style unordered lists (`-`)
- Line length: 120 characters (excluding code blocks)
- GitHub Flavored Markdown

The 120 here governs markdown prose only. Code and code comments wrap at 100, which `rules/work-discipline.md`
sets and each language's formatter enforces. The two numbers are independent.

Configure the linter rather than trusting its defaults. rumdl's built-in MD013 width is 80, so a project that ships no
`.rumdl.toml` enforces 80 while documenting 120, and the run still looks clean.
