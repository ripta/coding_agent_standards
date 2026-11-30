# `practices/testing.md` cites `claude/rules/work-discipline.md`, which resolves nowhere in a built bundle

**Status:** open

**Validation:** confirmed on 2026-11-29 by reading `claude/practices/testing.md` and `bin/build-codex`.

## Observed

`practices/testing.md` points a reader at `claude/rules/work-discipline.md` twice, in "Working in Slices" and
"Failures". That path exists only in this repo's checkout. In the installed plugin, the Codex bundle, and an OpenCode
snapshot, the file is `rules/work-discipline.md`. A reader following the citation there finds nothing.

## Cause

The two citations use a repo-root path. The Codex build rewrites `claude/rules/` to `rules/` only in
`project-management/tracking.md`.

## Repro

1. Run `grep -n "claude/rules/" claude/practices/testing.md`.

Expected: no match, or a path relative to the plugin root. Actual: two matches.

## Fix

Cite `rules/work-discipline.md`, as other shipped docs do. Check whether any other shipped doc cites a `claude/` path,
and whether a test should reject one.
