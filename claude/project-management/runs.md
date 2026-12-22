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
- Each row `next` skipped, with its reasons
- Each command that needs the user's credentials, and the milestone that runs it
- Each check left to the user, and the milestone it belongs to
- For each milestone, what "Plan Contents" lists, kept short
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
each one right after the commit. A parallel row's commits join the list at integration, as `/work-queue` "Parallel rows"
says. The session report cannot stand in for this list, since it never names the commit that carries it.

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

Finish a row only after its row review's fixes are committed. A parallel row waits for integration, as `/work-queue`
"Parallel rows" says.

A proposal whose milestones are all finished becomes `implemented`, and the proposal index says so. The row moves from
`queue.md` to the end of `history.md`. Run `proposals.py check --proposals-dir <dir>`, and fix what it reports. Commit
these edits by path, and record the specs commit. Writing `implemented` before the review's fixes land would freeze the
proposal before its last amendment.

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

A parallel row is handled as `/work-queue` "When to block a row" says.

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
- Each substantive topic the run generalized or removed in place of asking to disclose it, per "Promotion" in
  `rules/disclosure.md`
- Anything else left open
