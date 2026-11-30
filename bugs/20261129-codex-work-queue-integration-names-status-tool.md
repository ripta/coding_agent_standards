# Codex's `/work-queue` integration step still names the Claude status tool

**Status:** fixed 2026-11-29

**Estimate:** small; no non-trivial design decisions. Two files, `codex/scripts/translate.py` and `bin/build-codex`,
plus a test in `tests/test_build_codex.py`. The Codex checklist has one step per milestone and no per-row `current`.
The existing Codex text already reports transitions in commentary, so the integration sentence follows that pattern.

**Fixed:** 2026-11-29. `codex/scripts/translate.py` now rewrites the Integration sentence to say the row is
integrating in commentary. `bin/build-codex` rejects `\bstatus tool\b`, so a missed Claude status call fails the build.
Tests are in `tests/test_build_codex.py`.

**Confirmed:** 2026-11-29. Translating `claude/commands/work-queue.md` for Codex in memory leaves "and call the status
tool for that row as section 2 says" in the Integration section, which the Codex section 2 no longer describes.

## Observed

The Codex `/work-queue` tells the coordinator, in section 7 "Integration", to set a row's `current` to step
`integrating` and "call the status tool for that row as section 2 says". Codex's section 2 no longer describes that
tool. It describes an `update_plan` checklist, which has no rows, no `current`, and no `integrating` step.

## Cause

`codex/scripts/translate.py` replaces section 2's `work_queue_status` text with the `update_plan` text. No replacement
covers the sentence at `claude/commands/work-queue.md` line 1024. Codex's `UNSUPPORTED` denylist in `bin/build-codex`
has no pattern for "status tool", so the build passes.

## Repro

1. Run the Codex translation of `work-queue` in memory, or build into a scratch directory.
2. Search the result for `status tool for that row`.

Expected: no match, or text that describes `update_plan`. Actual: the Claude sentence, unchanged.

## Fix

Translate the integration sentence for Codex, such as by marking the row's checklist step while it integrates. Add
`\bstatus tool\b` to `UNSUPPORTED`. The word boundary keeps it from matching "status tools" in Codex's own role text.
