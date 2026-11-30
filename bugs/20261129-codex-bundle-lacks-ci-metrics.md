# The Codex bundle ships no `ci_metrics.py`, which its copy of `practices/testing.md` tells a run to call

**Status:** fixed 2026-11-29

**Fixed:** 2026-11-29. `bin/build-codex` now ships `ci_metrics.py`, which imports only `pr_watch.py`, already in the
bundle. A build test in `tests/test_build_codex.py` fails when a shipped doc names a script the bundle lacks. It found
three more missing scripts, which `20261129-codex-bundle-docs-name-unshipped-tools.md` records.

## Observed

The Codex bundle's `practices/testing.md` "When a suite counts as gated" tells a run to read the first-try rate with
`python3 <root>/scripts/ci_metrics.py analyze`. The bundle has no such script. The call fails, so a Codex run always
counts the first-try factor as having no data. That stays harmless until a project states a first-try threshold.

## Cause

`SCRIPTS` in `bin/build-codex` lists the scripts the bundle copies. It leaves out `ci_metrics.py`.

## Repro

1. Read `SCRIPTS` near the top of `bin/build-codex`.
2. Search `claude/practices/testing.md` for `ci_metrics.py`.

Expected: every script a shipped doc tells a run to call is in `SCRIPTS`. Actual: `ci_metrics.py` is missing.

## Fix

Add `ci_metrics.py` to `SCRIPTS`, with any module it imports. Add a build test that every `scripts/<name>.py` a shipped
doc names exists in the bundle.
