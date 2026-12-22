# The OpenCode build fails when its output path contains "scratchpad"

**Status:** fixed 2026-12-21

**Fixed:** 2026-12-21. The leftovers check in `bin/build-opencode` cuts the output path from each line before it
matches, and reports each file relative to that path. The regression test is in
`tests/test_build_opencode.py`, whose shared build lands in a directory named `scratchpad`. The check failed on the
unfixed script.

## Observed

`bin/build-opencode` fails with "Claude-only references survived translation" whenever `OPENCODE_OUT` is a path that
contains the word `scratchpad`, such as a Claude Code session's scratchpad directory. Every hit it lists is the output
path itself, not a Claude-only reference. `make test-opencode` builds into a `mktemp -d` directory, so `make ci` does
not hit it. A session that builds into its scratchpad to check a change does.

## Cause

The leftovers grep near the end of `bin/build-opencode` matches the bare token `scratchpad`. Built files embed `$OUT` in
their paths, and `grep -rn` also prints each file's path. Both carry the word when `$OUT` does.

## Repro

1. `OPENCODE_OUT=$TMPDIR/scratchpad/oc bin/build-opencode`

Expected: the build succeeds, as it does with `OPENCODE_OUT=$TMPDIR/oc`. Actual: it exits non-zero and lists lines in
`commands/bug-sweep.md`, `commands/work-queue.md`, `skills/land-branch/SKILL.md`, and `skills/merge-fix-loop/SKILL.md`
whose only match is the output path.

## Fix

Make the check ignore `$OUT` itself. One way strips the literal `$OUT` prefix from each line before matching, and greps
with `-h` so file names do not match. Another matches `scratchpad` only where it is not part of `$OUT`. The first also
protects every other token on the list from the same false hit.
