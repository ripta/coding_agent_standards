# The Codex bundle's guardian and wiki docs name scripts the bundle does not ship

**Status:** fixed 2026-11-29

**Estimate:** medium; one non-trivial decision, how the bundle serves the two docs. Files: `bin/build-codex`,
`codex/scripts/translate.py` for the third option, and `tests/test_build_codex.py` to drop its allowance. The bundle
cannot drop either doc, because shipped docs cite both. `wiki.md` is cited by the `session-report` skill, and
`guardian.md` by `guardian-requests.md`, `decision-making.md`, `proposals.md`, and the `work-queue` skill.
`wiki.py` and `guardian_rules.py` import only the standard library. `guardian_hooks.py` reads
`CLAUDE_CODE_SESSION_ID`, so it serves Claude Code hooks only.

**Fixed:** 2026-11-29. `bin/build-codex` now ships `wiki.py`, `guardian_rules.py`, and `guardian_hooks.py`. The last
ships only as a module, because `guardian_rules.py` imports it. The Codex build rewrites `guardian.md` so it never tells
a run to call `guardian_hooks.py`, which reads a Claude Code session ID. Each rewrite fails the build when its text is
missing. `guardian_hooks.py --help` now prints its usage and exits 0, as the bundle's import check expects. The build
test no longer carries an allowance.

**Confirmed:** 2026-11-29. The build test fails with the three names unlisted. Each of the two docs ships because
`bin/build-codex` copies the `project-management/` and `knowledge/` directories whole.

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
- Leave the docs out of the Codex bundle. Shipped docs cite both, so the citations would need translating too.
- Keep the docs and translate their script calls away, as the Codex build does for other Claude-only text.

The build test carries an allowance for these three names. Remove it once this is settled.
