# OpenCode's `/work-queue` keeps the Claude agent-liveness procedure

**Status:** fixed 2026-11-29

**Estimate:** small; one non-trivial decision, what OpenCode's liveness check reads. The build change is a perl
rewrite in `bin/build-opencode` plus two tokens for its leftovers grep. The decision is whether the block is dropped or
points at another OpenCode source. OpenCode's docs show no supported way to read a running child session.

**Fixed:** 2026-11-29. `bin/build-opencode` replaces the transcript and `agent_liveness.py` cases with a working-tree
check, `git diff --stat` and its submodule form. Its leftovers grep now rejects `<output-file>` and
`agent_liveness`, so `make test-opencode` fails if either returns. OpenCode's docs show a lost completion notice is
possible, and no supported way to read a running child session, so the block names no replacement for the transcript.

**Confirmed:** 2026-11-29. `OPENCODE_OUT=<scratch> bin/build-opencode` exits 0, and the built `commands/work-queue.md`
names `<output-file>` and `agent_liveness.py` at lines 463, 465, and 476.

## Observed

OpenCode's built `/work-queue` tells the coordinator to read a stalled agent's transcript from the notification's
`<output-file>` and query it with `agent_liveness.py`. Both are Claude Code mechanics. An OpenCode coordinator that
follows the step has no such file to read.

## Cause

`bin/build-opencode` rewrites `SendMessage` and `TaskStop` in that block of `claude/commands/work-queue.md` section 2,
step 4, but leaves the transcript and liveness text alone. Its leftovers grep has no `<output-file>` or `agent_liveness`
token, so the build passes. The Codex build replaces the whole block, and its `UNSUPPORTED` denylist in
`bin/build-codex` has both tokens.

## Repro

1. Run `OPENCODE_OUT=<scratch dir> bin/build-opencode`.
2. Run `grep -n "agent_liveness\|output-file>" <scratch dir>/commands/work-queue.md`.

Expected: no match. Actual: lines that name `<output-file>` and `agent_liveness.py`.

## Fix

Replace the block in the OpenCode build with OpenCode's way to wait on a subagent, as the Codex build does with its own.
Add `<output-file>` and `agent_liveness` to the leftovers grep. What OpenCode's wait looks like is a design call.
