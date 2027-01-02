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

Only a `/work-queue` run follows the rest of this document, from its planning on. `/work-on` does not.

### Dependencies and Holds in a Run

`project-management/plans.md` "The Queue File", "Other Projects' Proposals", and "Awaiting Deploy" define a met,
blocked, unresolved, and awaiting deploy dependency. A run sorts the others into two classes:

- In-run: its state is `unmet`, and every milestone it waits on is in this run. The row waits for the run to finish
  them. A deploy dependency is never in-run, since the run cannot deploy.
- Unmet: anything else.

A row is held when the run's notes hold it, or when it has an unmet, blocked, or unresolved dependency. It is also
held when an earlier row of its proposal is held, or when it depends on a held row. A row gate the user says is not
live holds its row too. A leftover row branch holds its row. See "Leftover Branches".

A held row stays in the plan, but no milestone of it runs. Holding a row never blocks the other rows. A dependency cycle
among rows in the run is a blocker.

A `live_after` entry that is unmet, or that the user says is not live, holds only its milestone and the milestones after
it in the row. The milestones before it still run. Mark the held ones HELD.

These are the only ways a row or milestone is held. A check only the user can perform never holds one. Examples are a
live trial, a test in the user's browser, or the user's ruling on a trial's outcome.

Build everything up to that check. When the rest of the milestone's checks pass, mark it `DONE` and say in its As built
block which check is left to the user. A parallel row's milestone stays `IN PROGRESS` until the row integrates, as
"Integration" says. When the proposal makes that check a condition of `DONE`, split it into a new milestone by
amendment, as `/work-queue` "Implement each milestone" describes. Then run everything before it.

### Pins from a Guardian

A guardian that starts a run may pass `--pins <path>`. The file is a JSON array of pins, each
`{rule_id, file, checkout, topic, paths}`. The guardian writes it with `guardian_rules.py pins`, as
`project-management/guardian.md` gives the call. A pin is a topic the user reserved for themselves, with path globs
relative to its checkout.

A pin applies only to paths inside its own `checkout`, taken relative to that checkout's root. A path in another
checkout, or a path outside every checkout, never matches it. Match each touched path in the checkout that owns it, then
against that checkout's pins.

The run never reads a guidance file or the guardian's state. It sees only this list. A run the user starts directly has
no pins.

The pin file fails closed. When it is missing, unreadable, or not a JSON array of objects that each carry `rule_id`,
`file`, `checkout`, `topic`, and `paths`, the run stops before it presents a plan. It tells the user it could not read
the pins, and names the file. It never proceeds as if there were none, since a missed pin means the user's reserved
topic gets decided without them.

A pin never blocks a row. It changes how a pinned question is asked, and how a pinned guess is kept:

- A pinned question the plan can foresee is a front-loaded question, per "Front-Loaded Questions".
- A pinned question that appears mid-run gets the run's best guess, like any other. The guess lands in a commit of its
  own, through the patch flow in `/work-queue` "Implement each milestone". The report lists it at the top, as awaiting
  the user's ruling. The guardian asks the user about it when the run ends.

The run backstops the pins against what each implementer touched.

Match every path the implementer touched against the globs of the pins whose `checkout` holds it, relative to that
checkout's root. Read the diff only for the paths that match. Match generously. A doubtful match costs one diff.

Judge whether the change decides a pinned topic. When it does and no patch carries it, the choice is a pinned guess
found only by this backstop. It shares a commit with other work, so the report says so. Ask the implementer to split it
into a patch when that is cheap.

### Front-Loaded Questions

These always count as questions:

- A proposal whose status is not `accepted`. This blocks its rows, as it does in `/work-on`.
- Each `blocked` dependency the run classified, with its reason. Name a `Replaced by` hint when there is one.
- A dependency cycle among the rows.
- Whether each `awaiting deploy` entry the run classified is live. Ask once per deployment, even when several entries
  wait on it. A yes lets the work run. A no on a row gate holds its row. A no on a `Live after` line holds only that
  milestone and the ones after it in the row, as "Dependencies and Holds in a Run" says. See `plans.md` "Awaiting
  Deploy".
- The session report directory, when the run could not resolve it.
- An ambiguity that only the user can settle: a contradiction between the proposal and the code or an ADR, or a choice
  the documents do not constrain at all and that would be costly to reverse. A guess is costly to reverse only when it
  reaches users before the user can review it. The run never pushes, so its own commits are not costly to reverse.
- A pinned topic, for each milestone whose files overlap a pin's globs. Match a file only against the pins of the
  checkout that holds it. Ask it even when the plan does not foresee the question. Match conservatively, since a missed
  pin is only found after the work.
- A pinned topic that one of the plan's best guesses decides. Move that guess here, as a question.

This list is closed. Everything else becomes a best guess in the plan. Never offer to hold, pause, or skip work, or to
hand a step to the user, as an option. Needing the user's credentials, browser, or live check is not a question.
"Dependencies and Holds in a Run" and `/work-queue` "What the user authorizes by approving the plan" cover them.

Needing a change that only the user can make is not a question either. A sandbox path, a permission, and a machine
setting are examples. It is not a contradiction with the proposal, even when a milestone's check depends on it. Take the
best guess, and plan the work against it. Name the change in the plan, beside the checks left to the user.

### The Run's Plan

The plan of the run holds:

- The run: every milestone in its expected run order, with its row and a one-line description
- Each row's dependencies, and how each is met
- Each held row, with the reason it is held, and the fix for each unresolved dependency
- Each row `proposals.py next` skipped, with its reasons
- Each command that needs the user's credentials, and the milestone that runs it
- Each check left to the user, and the milestone it belongs to
- For each milestone, what "Plan Contents" lists, kept short
- Each row's predicted file set, the rows that run together, and for each pair what "Setting Up a Worktree" says the
  plan names
- The check scope for each milestone, picked by "Choosing the Check Scope" in `practices/check-scope.md`. Give the
  expected list with a reason for each suite, and the paths the milestone is expected to change, since the scope assumes
  them. Give the worst case too: the full suite, its recorded cost, and each suite that needs the screen left alone.
  Name those suites, so approving the plan covers them. A milestone under a project check rule says so
- The best guesses already made, each with the document it rests on
- The pins, and each milestone whose files overlap one
- Whether the Makefile has a `clean-oversized` target, and its limits. Say that the run may delete all build output in
  this checkout when a limit is passed, release builds included
- The session report directory

### The State File

Record the code repo's current `HEAD` before the first milestone, and again before the first milestone of each row.
These are the base commits for the row and final reviews. Keep a list of every specs-repo commit the run makes, per row.
When the specs live in the code repo, the code commits are the specs commits.

Keep these SHAs in the run's state file, never in a session report or any other committed doc. A rebase rewrites the
project's SHAs, so a recorded one can point at nothing. The state file is
`~/.local/state/coding_agent_standards/work-queue/<code repo directory name>-<first row report's basename>.json`. It
survives context compaction and a resumed session on the same machine. The session report names the same commits by
subject.

The state file also lists every commit the run makes on each repo's checked-out branch, in that branch's order, with its
SHA and subject. That covers milestone, bug-fix, bug-file, patch, report, row-finish, and `DONE` commits alike. Append
each one right after the commit. A parallel row's commits join the list at integration, as "Integration" says. The
session report cannot stand in for this list, since it never names the commit that carries it.

Until a parallel row integrates, write each commit it makes on its branch into the row's record instead, patch commits
included. "Leftover Branches" tells a fast-forwarded row from a leftover by that record.

The state file is a JSON object with a `version`. Version 3 holds the base commits, the specs commits, and the commit
lists, as above. It also holds a record for each row with a branch, which is each parallel row. The record has the row's
`branch`, `worktree`, `base` commit, run status, and specs commits. It also lists each commit the row has made on its
branch, with its subject. A command that does not recognize the `version` stops and asks the user.

Version 2 is the same without the commit lists. A file with no `version` is the serial format, with the base commits and
specs commits and no row records. Read either as what it is, so a run started before this change resumes. Never add
commit lists to such a file partway through a run. A list that starts late would match a rewritten history one commit
short, and name a run commit as the base.

When the state file is missing, find each commit from its subject in the report. Find each row's branch and worktree
from the report too. Ask the user about a subject that matches no commit or several.

Before each review, check that every commit in each repo's list is still an ancestor of that repo's `HEAD`, with
`git merge-base --is-ancestor`. A version 2 or serial file has no lists, so check its base commit instead. When a check
fails, the history was rewritten, often by another session sharing the branch. Recover in that repo without asking when
the run's commits all survived:

1. Let N be the length of the repo's list. Read the newest N + 1 commits with
   `git log --first-parent --format='%H %s' -n <N + 1> HEAD`.
2. Compare the newest N subjects with the list, newest first, position by position. The subjects come from the state
   file, never from the report.
3. On an exact match, the commit at each position replaces the recorded commit at that position. In the code repo, the
   commit below them is the new run base. Rewrite every SHA the state file stores for that repo: the list, the run base,
   each row's base, and the specs commits. A stored SHA that was a run commit takes that commit's new SHA. One that was
   the old run base takes the new run base.
4. Compare content with `git range-diff <old oldest commit>^..<old newest commit> <new oldest commit>^..HEAD`. Add one
   line to the session report: the history was rewritten, the new base by subject, and each run commit whose content
   changed. When the old commits no longer resolve, the line says so. A content change under the same subject is a note,
   not a stop, since an ordinary rebase onto changed context makes one too.
5. On any mismatch, stop and ask the user for the new base. Name each position whose subject differs. A foreign commit
   among the run's commits, a squash, and a dropped commit all land here.

A version 2 or serial file has no list to match, so a rewrite under one stops and asks the user for the new base, as
before. A parallel row's `base` lives on its own branch, which a rewrite of the checked-out branch does not touch. Keep
it as it is. Delete the state file when the run is done.

### Run Status

Track every milestone's run status: QUEUED, IN PROGRESS, DONE, DROPPED, HELD, or BLOCKED. A milestone the proposal marks
`DROPPED` is never work to run. A row is ready when it is not held or blocked and every dependency is met. An in-run
dependency becomes met when the run finishes it.

### Commits

Commit each path in the repo that owns it, with `git -C <owning repo> commit -- <paths relative to it>`. Staging by path
is not enough. Another session may share the checkout and have its own files staged, and a bare `git commit` takes them
too. Never use `git add -A`, `git add .`, or `git commit -a`.

A change inside a submodule commits there first. The pointer bump is then its own commit in the code repo. A milestone
that spans repos makes one commit in each, per "Submodules and Other Repos" in `rules/git-workflow.md`.

Write the message by `rules/commit-style.md`. Before committing, check the message against it, including Forbidden
Openers. Reviewers see diffs, not messages, so this check is the coordinator's.

When the specs live in a separate repo, also commit the proposal there, by path, with a subject in that repo's own
style. Record its SHA in the state file's list of the row's specs commits. When they live in the code repo, the proposal
goes in the same commit.

### Patches

Commit the patches one at a time, in the order the implementer gave. A patch that depends on another comes after it.
That is the order the implementer checked each prefix in. Apply the patch to the repo it names, then commit it alone, by
path, in that repo. Check its message as "Commits" says. A patch for the specs repo is a specs commit, so record its SHA
in the state file's list too.

A patch that does not apply goes back to the same implementer, which rebuilds it against the committed tree. Never force
one. When every patch is committed, delete the patch files.

Each patch is a pinned guess. Name its commit subject in the report, with the patch it depends on, when there is one.
Reverting a patch that dependent work rides in removes that work too, and the report says so.

### Lookahead

While a milestone is in review, the next milestone of its row can be planned. The lookahead plans it. It writes nothing.

Run a lookahead only when the reviewed milestone's row has a next QUEUED milestone. Pass over a DROPPED one to find it.
A row's last milestone gets no lookahead. Neither does a next milestone that is HELD or BLOCKED. Row reviews and the
final review get none, and a lookahead never crosses into another row.

Settle the lookahead before the file-list comparison of the reviewed milestone, in `/work-queue` "Implement each
milestone". Settled means it finished or was stopped. A write after the comparison would go uncaught or carry into the
next milestone. The commit waits for the settle, never for the plan's content. The plan is optional.

After the settle, a file that neither the implementer's report nor its fixes name, and that shows in the comparison, is
the lookahead's. Have the implementer restore it before the commit, and record it in the session report.

A write to a file the implementer also changed cannot be told from the implementer's own edit by the file list. Nothing
in the run catches it. The reviewer may notice an odd hunk. The brief's ban is the guard for every row. `/work-queue`
"Implement each milestone" holds that brief.

Drop the plan when the reviewed milestone does not commit, such as when its row blocks. Drop it when an amendment
changes which milestone comes next. A plan lost to a context compaction is gone too. The run never depends on a
lookahead.

### Row and Final Reviews

Finish a row only after its row review's fixes are committed. A parallel row waits for integration, as "Integration"
says.

For a parallel row, the row review's code range runs in the row's worktree, from the row's `base` in the state file to
the row branch's tip.

Finishing a row follows `project-management/plans.md` "Working a Milestone". A proposal whose milestones are all
finished becomes `implemented`, and the proposal index says so. The row moves from
`queue.md` to the end of `history.md`. Run `proposals.py check --proposals-dir <dir>`, and fix what it reports. Commit
these edits by path, and record the specs commit. Writing `implemented` before the review's fixes land would freeze the
proposal before its last amendment.

A blocked parallel row's commits are not in the final review's range.

The final review is also the run's ADR review. Ask the reviewer for one, so it checks every ADR the range adds or
edits. Row reviews do not ask for it.

A fix to a proposal the run already marked `implemented` is a correction of fact. It needs its Decision Log entry, per
`project-management/proposals.md` "Implemented Proposals Are Frozen".

### Session Reports

Each row has one report, written with the `session-report` skill.

Create the file when the row starts, and name it for the row, such as `YYYYMMDD-proj-004-m3-m5-<short-title>.md`. Then
amend that same file after every milestone and review: re-read it and update it in place. The skill's rule to extend the
slug on a filename collision applies only when creating a row's file, not when amending it. Do not start a new file per
milestone.

When the run has pinned guesses, the report lists them at the top. Each one is a pinned decision awaiting the user's
ruling. It names the pin's rule ID and topic, the guess and its commit subject, and any patch it depends on. It also
says whether only the path backstop found it, in a commit shared with other work.

The report records, per milestone:

- The commits, by subject, in the code repo and the specs repo
- The checks run, and their result
- The check scope each milestone ran, the reason for it, and what widened from the plan's list
- Every best guess: the ambiguity, the choice made, the document it rests on, and what would change if the guess is
  wrong
- Each review finding, and its disposition: fixed, dismissed with the reason, deferred, or left for the user. When the
  implementer's Traces report a finding as not confirmed, record its diagnosis as unresolved, here and in any Decision
  Log entry, whatever verdict the reviewer gave
- Each bug found, and whether it was fixed, with the commit subject, or filed, with its bug file
- Any deviation from the proposal, and anything left open

Beside what is recorded per milestone, the report records:

- For a parallel row, each contention an agent reported and its ruling, each setup failure, and each hook or config
  change that setup made and the coordinator restored

The first row report of the run also carries the run state, near the top. It names the base commits and each row's specs
commits by subject. It names each parallel row's branch and worktree. It lists every milestone with its run status, and
each held or blocked row with its reason. Update it whenever a status changes. Later row reports link to it.

After a context compaction, re-read the run state, the session reports, the proposals, `queue.md`, and `history.md` to
find where the run stands, then continue. A run resumed in a new session does the same. The run's reports are still its
own to amend, even once committed.

The report directory may sit inside the code repo or the specs repo, such as at `./spec/reports`. Decide which by the
directory's owning repo, per "Resolve the target directory" in `skills/session-report/SKILL.md`, not by the path as
written. A `./spec` that links to a separate specs repo puts the reports in the specs repo. Then the run commits the
reports in that repo.

Each commit the run makes there carries the reports' current amendments, by path. A report never names the commit that
carries it. `git log` on the report finds that commit.

A parallel row's report names its branch and worktree. The coordinator writes every report in the main checkout, and
none travels on a row branch. When the reports live in the code repo, a parallel row's amendments cannot ride its
milestone commit. Commit them by path on the checked-out branch as their own commit, and check the message as "Commits"
says.

When the run is done, commit the reports' last amendments by path as their own commit. In the code repo, check its
message as "Commits" says. In the specs repo, write its subject in that repo's own style, as for the other specs
commits.

### When to Block a Row

Block a row, and say why, only when:

- A build failure, or a test failure the work caused, cannot be fixed within the milestone's scope
- A review finding needs a design decision the documents do not cover, and any guess would be costly to reverse
- The work contradicts an ADR, and honoring the ADR would change the approved plan
- The work contradicts the proposal's goals, and no amendment can reconcile them
- The work cannot honor a decision the user made. Only the user changes one, so the run records a pending override and
  does not amend it

These are last resorts. `/work-queue` "What the user authorizes by approving the plan" relaxes the rule to ask before
deciding an ambiguity. This section does not restore it. Read the conditions this way:

- A guess is costly to reverse only when it reaches users before the user can review it. The run never pushes, so its
  own commits are not costly to reverse. A format or API that no milestone ships on its own is not either.
- A proposal that contradicts itself is not a contradiction with the work. Pick the narrowest reading the proposal and
  the shipped code support, and amend the proposal to match, as `/work-queue` "Implement each milestone" describes.
- A best guess the approved plan records stays a best guess when review confirms the ambiguity behind it. The plan
  approval already covered it.
- A pinned question never blocks a row. It gets a best guess in its own commit, per "Pins from a Guardian". The user
  rules on it afterward.
- A change that only the user can make never blocks a row. A sandbox path, a permission, and a machine setting are
  examples. Build against the best guess. Report the change, and each check that waits on it, as left to the user.

Before blocking, commit any finished work that passes the checks. Unfinished work must not leak into the next row's
commits, and it must never be discarded.

A parallel row is the exception to stashing. It keeps its worktree and branch as they are, uncommitted work included,
and nothing is stashed. Its finished milestones stay off the checked-out branch and are not `DONE`. Name the branch and
worktree in the report, with the row's uncommitted specs edits and the steps to resume the row.

For any other row, stash the work by path, in the repo that owns the paths, with a message that names the milestone,
e.g. `git -C <repo> stash push --include-untracked -m "work-queue: blocked PROJ-004 M4" -- <paths>`.

Stash the milestone's proposal edits the same way in the specs repo when it is separate, and a submodule's edits in the
submodule. Record each stash, the unfinished work, and the blocker in the session report. The milestone stays
`IN PROGRESS` in the proposal.

A milestone that blocks before its patches are committed has pending patches. Apply each one to its repo, then stash it
by path with the rest of the unfinished work, so no patch is lost. Delete the patch files once stashed. The report names
each patch beside its stash.

Mark the row's remaining milestones BLOCKED. Mark every milestone of a row that depends on it, directly or not, HELD.
Then continue with the next ready row. Everything short of these conditions is a best guess, not a block.

### The Final Report

The run's final report to the user holds:

- Each pinned guess first, as awaiting the user's ruling, with the patch it depends on and any found only by the path
  backstop. When a guardian started the run, it asks the user about each one
- The commits made, in order, in each repo
- The session report paths
- The best guesses that most deserve their review
- The ADR candidates the run recorded, deduplicated, each with how it passes the three tests, per "Listing ADR
  Candidates" in `design.md`, and the proposal whose Decision Log holds it. Most runs have none. Do not write them. The
  user decides which get written, usually in the next `/proposal-reviewer` run
- Every edit the run found but did not make: freeze hunks with origin `other` or `unknown`, and findings with
  disposition `user`
- Each pending override the run recorded, asked per "A User's Decision" in `rules/decision-making.md`
- Each held or blocked row, what it waits on, and any stash holding its unfinished work. For a parallel row, name its
  branch and worktree instead, the uncommitted specs edits it holds, and the steps to resume it
- Each parallel row that fell back to the main checkout, and why its setup failed
- Each substantive topic the run generalized or removed in place of asking to disclose it, per "Promotion" in
  `rules/disclosure.md`
- Anything else left open

### Parallel Rows

The steps of `/work-queue` describe a serial row. This section says when a run keeps two rows in flight, and how a
parallel row differs. The run is still one session. This session is the coordinator for every row. A row's milestones
still run one at a time, in number order.

#### Pairing Rows

A run keeps at most two rows in flight. The plan pairs two rows only when all of these hold:

- Both rows are ready, per the Readiness rule in `plans.md` "The Queue File"
- Neither row depends on the other, directly or through a third row in the run
- The plan's predicted file sets for the two rows share no path. A row's set is the union of the files its milestones
  are planned to touch
- The code repo has no submodules, which `git submodule status` shows. A run in such a repo is serial, since git's
  support for submodules in several checkouts is incomplete
- When the project has a dependency manifest, the plan names the install for it, as "Setting Up a Worktree" says. A
  manifest with no named install keeps the run serial

The plan lists each row's predicted file set and names the pairs. Approving the plan approves the parallelism. Nothing
in `queue.md` records it. When no second row qualifies, the run is serial.

A row's placement is fixed when it starts. A row the plan pairs starts in its own worktree, even when it starts first. A
row that starts in the main checkout never gets a partner, and a row that becomes ready meanwhile waits until it
finishes. While a worktree row is in flight, start its partner when ready, or wait. Never start an unpaired row in the
main checkout then. A row in no pair waits until no worktree row is in flight.

An in-run dependency on a parallel row's milestone is met only when the row integrates. A row that waits on it starts
from a `HEAD` that holds that code.

#### Leftover Branches

A blocked parallel row leaves its branch and worktree behind. At plan time, list the leftover branches with
`git branch --list` on `<prefix>work-queue<sep>*`, and the worktrees with `git worktree list`. Hold the row of each
leftover, and name the branch as the reason. Never rebuild a milestone a leftover branch holds.

A tip that is an ancestor of `HEAD` proves nothing alone. A row that blocked before its first commit has one. So does a
row whose commits are all on `HEAD` by other means. The row was fast-forwarded only when its state file record holds at
least one commit, and every one is an ancestor of `HEAD`. Check each with `git merge-base --is-ancestor`. An empty
record proves nothing, so that row is a leftover.

Integration step 1 replaces the record with the rebased commits, so the record matches what the fast-forward brought in.
Without a record, find each milestone's commit on `HEAD` by the subject the session report names.

When that holds and the specs are in a separate repo, the run may have stopped before `DONE` was written. For each
milestone not yet `DONE`, write `DONE`. Then finish the row as "Row and Final Reviews" says, in the main checkout, and
remove the branch and worktree. Neither hold the row nor rebuild it.

When that holds and the specs are in the code repo, the `DONE` commit rode the fast-forward. Only the finish remains.
Finish the row as "Row and Final Reviews" says, in the main checkout, and remove the branch and worktree.

When it does not hold, the row is a leftover. Hold it.

#### Branch and Worktree

The coordinator creates a parallel row's branch and worktree when the row starts. `<prefix>` is `branches.prefix` from
`pr_watch.py preflight`, per `practices/agent-branches.md` "Naming a Branch". Use `agent/` when there is no remote to
read. `<sep>` is the prefix's last character. `<row slug>` is the proposal ID and milestone range in lowercase, such as
`proj-004-m3-m5`.

Create them at the checked-out branch's current `HEAD`, with the command in `/work-queue` "Parallel rows".

The row branch is agent-owned and never pushed, per `practices/agent-branches.md` "Parallel Row Branches". Record its
branch, worktree, and base commit in the state file.

Every implementer, reviewer, `adr-impact`, and lookahead agent for the row works in that worktree. Its brief names the
worktree. Every git command, check, file-list comparison, and `git merge-base --is-ancestor` check for the row runs
there. When the session runs in a monorepo subdirectory, checks and `--proposals-dir` use the same subdirectory inside
the worktree.

When a row finishes, check that the worktree is clean. Remove it with `git worktree remove`, and delete the branch with
`git branch -d`. Never add `--force`. When removal is refused, leave the worktree and name it in the final report.

#### Setting Up a Worktree

A new worktree holds only tracked files. Prepare it before any edit:

1. Copy each gitignored file that the patterns in `.worktreeinclude` match, to the same path in the worktree. Read
   `.worktreeinclude` from the main checkout's root
2. Snapshot the shared git dir's hooks and config. Then run the plan's install, in the worktree. It uses the lockfile
   without re-resolving it, such as `npm ci` or `uv sync --frozen`. A project with no dependencies skips the install,
   and that is not a failure. Never use a setup target that installs git hooks or starts services
3. Check that tracked files in the worktree are unchanged. A changed tracked file is a setup failure. Check the hooks
   and config against the snapshot. When they changed, restore the earlier copy and name the change in the session
   report. That is not a setup failure
4. Run the full local checks at the row's base commit, in the worktree. When they run beside the other row's checks, a
   failure follows "Contention"

The plan finds the install the way it finds the local checks. It names the install command, the registry hosts it
needs, and the manifest and lockfile paths that trigger a reinstall. Never link the main checkout's dependency
directories into the worktree. The row's tests would then run against the main checkout's code.

A failed step is a setup failure. When it hits the first row to start, the run starts no second row, and that row
continues in the main checkout. When it hits a partner, the partner waits until the in-flight row integrates, then runs
in the main checkout. Remove the unused worktree and delete its branch, as above. Put the failure in the session report.

#### Agents in a Parallel Row

- The implementer writes As built notes, amendments, and Decision Log entries as usual. It leaves the milestone
  `IN PROGRESS`. The coordinator sets `DONE` at integration. No milestone of a parallel row reads `DONE` in the main
  checkout's specs, committed or not, before the row integrates
- Each brief tells the agent how to report contention. It stops, says what it saw, and offers to yield. It does not ask
  before routine check runs
- The row-review brief says why As built blocks sit on `IN PROGRESS` milestones
- After each parallel-row agent reports, run `git status --porcelain` in the main checkout. Apart from session reports,
  it must match what it showed before the agent started. A difference is a stray write. Send the agent a message to move
  it into the worktree
- `/work-queue` "Implement each milestone", step 6, commits in the row's worktree, on the row branch. The commit's paths
  are relative to the worktree
- The lookahead's agent reads the row's worktree. The reviewed milestone's commits sit on the row branch. The next
  implementer reads their diffs there, since the main checkout's `git log` holds them only once the row integrates
- A separate specs repo gets the row's proposal edits at milestone time, as "Commits" says. The milestone stays
  `IN PROGRESS` there until integration
- Pass an absolute `--proposals-dir` on every `proposals.py` call. When the specs live in the code repo, use the
  worktree's copy for the row's proposal, and the main checkout's copy for `queue.md`, `history.md`, and the index.
  Reviews and the freeze check cover only the row's proposal path. Pass the row's current specs commits from the state
  file, which a rebase has updated

#### Contention

Agents run their checks as usual. One that runs into contention stops and tells the coordinator. Contention is a port in
use, a failure that does not follow from its own change, or a file or state that changed unexpectedly.

The coordinator rules at once. It may pause one row's agent until the other's checks finish. It may have the yielding
agent re-run when they finish. It may rule the failure real. Treat a failure as real unless the evidence ties it to the
other row's run.

A passing re-run shows only that the failure needs contention to appear. Record each contention and its ruling in the
report.

#### Integration

A row integrates after its row review's fixes are committed. Run one integration at a time. The coordinator does each
step:

1. In the row's worktree, rebase only the row's own commits onto the main checkout's current `HEAD`, with
   `git rebase --onto <main HEAD> <row base> <row branch>`. A plain rebase onto `HEAD` would also replay older run
   commits below the row's base when another session rewrote the checked-out branch. Keep the old base and tip. Update
   the row's `base` and specs commits in the state file. Replace the commits in the row's record with the rebased ones,
   from `git log --reverse --format='%H %s' <new base>..<row branch>`
2. When the rebase brings in a manifest or lockfile change, run the install again in the worktree. A failed install is
   an integration failure
3. Write `DONE` for the row's milestones. When the specs are in the code repo, commit it on the row branch. When they
   are separate, wait for step 5
4. Derive the check scope from the row's whole diff on the rebased tree, by "Choosing the Check Scope" in
   `practices/check-scope.md`, and run the reach check per "The reach check" in `practices/check-scope.md`. Run the
   chosen checks in the worktree, including `proposals.py check --proposals-dir <worktree's dir>`. Never reuse a scope
   derived before the rebase. Read the first-try rate with the anchor the approval named, and never take a new "now".
   Read the tables directory from the main checkout's instructions, since a gitignored `CLAUDE.local.md` is not in a
   fresh worktree
5. Fast-forward the main checkout with `git merge --ff-only <row branch>`. Suppose it fails. When `HEAD` is not an
   ancestor of the row branch, `HEAD` moved. Go back to step 1, and derive the scope again. When `HEAD` is an ancestor,
   the main checkout holds a change the run did not make. Leave the row unintegrated, and stash nothing. That counts as
   a block under "When to Block a Row", for the row's dependents and the final report. After the fast-forward, check
   whether it brought in a manifest or lockfile change. When it did, run the install in the main checkout before the
   next check there. Append the row's recorded commits to the run's commit list for the code repo, in order. When the
   specs are separate, write `DONE` in the specs repo and commit it by path
6. Finish the row as "Row and Final Reviews" says, in the main checkout. The row moves to the end
   of `history.md` now, so `history.md` records integration order. Then remove the worktree and branch as "Branch and
   Worktree" says

A rebase conflict or a check failure after the rebase is fixed in the row's worktree. The coordinator drives the rebase.
A fresh `implementer` only edits the files. A fresh `reviewer` gets the resolution as `git range-diff` of the old and
new ranges. Triage its findings as `/work-queue` "Implement each milestone" says. Then integrate again.

Neither is a blocker under "When to Block a Row" by itself.
