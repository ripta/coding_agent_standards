# The Codex bundle's guardian and wiki docs name scripts the bundle does not ship

**Status:** open

**Validation:** confirmed on 2026-11-29 by a build test that scans the built bundle. Not reproduced in a Codex
session.

## Observed

The Codex bundle copies `project-management/guardian.md` and `knowledge/wiki.md`. The first names
`guardian_hooks.py` and `guardian_rules.py`. The second names `wiki.py`. The bundle's `scripts/` directory holds none
of the three. A Codex run that follows either doc calls a script that does not exist.

## Cause

`SCRIPTS` in `bin/build-codex` lists the scripts the bundle copies, and it leaves these out. The build also keeps both
docs on the baseline's on-demand list, so it copies them without checking what they call.

## Repro

1. Run `tests/test_build_codex.py::BaselineBuildTests::test_every_script_a_shipped_doc_names_is_in_the_bundle` with
   `guardian_hooks.py`, `guardian_rules.py`, and `wiki.py` removed from the `shipped` set.
2. Read the failure. It names each missing script and the doc that names it.

Expected: every script a shipped doc names is in the bundle. Actual: three are missing.

## Fix

This needs a design call:

- Ship the three scripts, with any module they import. The guardian scripts serve Claude Code hooks, so they may do
  nothing under Codex.
- Leave the docs out of the Codex bundle, since the guardian protocol and the wiki layout are not Codex features.
- Keep the docs and translate their script calls away, as the Codex build does for other Claude-only text.

The build test carries an allowance for these three names. Remove it once this is settled.
