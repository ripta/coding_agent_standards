# A context compaction drops a user message that arrives mid-run

**Status:** open

**Component:** Claude Code harness (context compaction summary). The workaround belongs in
`claude/commands/work-queue.md`.

**Reproduces on:** Claude Code 2.1.337, seen once in a `/work-queue` run. Not reproduced on demand.

## Observed

A `/work-queue` run was waiting on a full UI suite run of about 50 minutes, which its approved plan named. The user
sent one message: "Why are we running the full suite?!" The context compacted on the next turn, before the run
answered.

The compaction summary did not carry the message. It told the resumed session to run the full suite and commit the
milestone, "per the approved plan". The resumed session never answered the question. It kept the full run going. It
scoped its next UI run only after it read a memory on its own, about 10 minutes later.

The user's message is the only steer a `/work-queue` run gets once the plan is approved. Losing it means the run keeps
doing what the user just objected to.

## Cause

The compaction summary is written by the harness, not this repo. Its "pending tasks" and "next step" come from the
plan and the run's own last actions. A one-line user message that arrived just before compaction lost out to them.

`claude/commands/work-queue.md` says to re-read the run state, the session reports, the proposals, `queue.md`, and
`history.md` after a compaction. None of those holds a message the user sent mid-run, so the re-read cannot recover it.

## Repro

No deterministic repro yet. The conditions seen:

1. A `/work-queue` run with a long-running check in flight and a long context.
2. The user sends a short message, such as a question, while the run waits.
3. The context compacts before the run's next reply.

Expected: the resumed session answers the message, or at least sees it. Actual: the summary leaves it out, and the
session continues the plan.

## Fix

The harness fix is upstream: a compaction summary should carry every user message since the last reply verbatim.

This repo can work around it in `/work-queue`. Options, each a design call:

- Record each mid-run user message in the run's state file as soon as it arrives, before acting on it, and mark it
  answered once the run replies. The post-compaction re-read then lists unanswered messages first.
- Record it in the session report's run state instead. That is visible to the user, but it puts chat into a committed
  doc.
- Tell the run to answer a user message in its very next reply, before any other step. That narrows the window, but
  a compaction can still land first.

## Workarounds

None yet.
