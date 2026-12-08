# OpenCode's `/work-queue` reads the raw Claude skills instead of their OpenCode builds

**Status:** open

**Estimate:** small to medium, one file; one open design decision, raised by the sweep's critic on 2026-12-08:
_how wide the redirect and its check reach_. Skills only leaves the silent `work-on.md` redirect at
`bin/build-opencode:280` unchecked, though the Fix section asks that every redirect fail loudly. It also leaves
OpenCode's `land-branch` reading the raw `commands/pr-description.md` (see
20261208-opencode-land-branch-reads-raw-pr-description). Covering `$SRC/commands/<name>.md` and agents too fixes both,
and retires the one-off rewrites at lines 280 and 400-404. That changes what OpenCode's `land-branch` reads, beyond this
bug. The triage's earlier text follows. Both skills the command reads (`session-report`, `schedule-proposal`) are in
`SKILLS`, so the output already holds their builds. One perl line in `convert_body()` redirects
`${CLAUDE_PLUGIN_ROOT}/skills/<name>/` to `$OUT/skills/<name>/` for every name in `SKILLS`. A post-build check in
`bin/build-opencode` fails the build when a built skill's source path survives anywhere in the output. That check is the
regression test: `make test-opencode` already runs the build, and the check fails on the unfixed script. A pytest would
only repeat that build. A broader snapshot of docs and skills is out of scope.

Reproduced again on 2026-12-08. The built `commands/work-queue.md` lines 212 and 282 still point into the checkout's
`claude/skills/`. The built `session-report` copy has no `CLAUDE_CODE_SESSION_ID`, so the raw copy is the only one with
it. No other built file holds a source skill path.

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
