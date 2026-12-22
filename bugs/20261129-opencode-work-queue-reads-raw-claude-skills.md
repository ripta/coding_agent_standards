# OpenCode's `/work-queue` reads the raw Claude skills instead of their OpenCode builds

**Status:** fixed 2026-12-08

**Fixed:** 2026-12-08. `convert_body()` in `bin/build-opencode` now points every path to a skill, command, or
agent that the build also writes at its OpenCode copy. The user chose to cover commands and agents as well as
skills. A new check fails the build when any such path to the Claude copy survives in the output. That check is the
regression test: it failed on the unfixed script, naming the two `work-queue.md` lines and the `land-branch` line.
The one-off `work-on.md` and `merge-fix-loop` redirects are gone, since the generic one covers them.

**Update:** 2026-12-21. The build now copies the standards and scripts into its output, and points every plugin path
there. That replaces the redirects, apart from the one for an explicit-only skill. A built command can no longer read a
checkout path at all. `session-report` and `schedule-proposal` are read from the output. The check for Claude copies
is now a check for any source-tree path, plus a check that every output path a built item cites exists.

## Observed

OpenCode's built `/work-queue` tells the run to follow `claude/skills/session-report/SKILL.md` and
`claude/skills/schedule-proposal/SKILL.md` in the source tree. Those are the Claude copies. The build also writes an
OpenCode copy of `session-report`, but the command never points at it. The raw `session-report` skill names
`CLAUDE_CODE_SESSION_ID`, which an OpenCode session does not set.

## Cause

`convert_body()` in `bin/build-opencode` rewrites `${CLAUDE_PLUGIN_ROOT}` to the source tree. Line 279 then redirects
only `commands/work-on.md` to the output. No substitution redirects the two skill paths, so they keep pointing at the
source tree.

The line 279 substitution is a perl `s{}{}`, which matches silently or not at all. The path it rewrites holds no token
that the leftovers grep looks for. If the substitution ever stops matching, OpenCode's `/work-queue` reads the Claude
`work-on.md`, and nothing fails.

## Repro

1. Run `OPENCODE_OUT=<scratch dir> bin/build-opencode`.
2. Run `grep -n "skills/session-report\|skills/schedule-proposal" <scratch dir>/commands/work-queue.md`.

Expected: both paths point into `<scratch dir>/skills/`. Actual: both point into the checkout's `claude/skills/`.

## Fix

Redirect each skill path that a built command reads to that skill's built copy, when the build writes one. Make the
redirects fail when they do not match, the way `rewrite()` does. Skills the build does not write need a design call:
build them, or keep the raw read on purpose and say so. Snapshotting the docs and skills into the OpenCode output would
settle this more broadly.
