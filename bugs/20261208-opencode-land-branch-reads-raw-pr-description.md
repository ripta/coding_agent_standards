# OpenCode's `land-branch` reads the raw Claude `pr-description.md` instead of its OpenCode build

**Status:** fixed 2026-12-08

**Fixed:** 2026-12-08, by the fix for 20261129-opencode-work-queue-reads-raw-claude-skills. The generic redirect in
`convert_body()` now points `land-branch` at the built `commands/pr-description.md`, and the build's new check
failed on this path before the fix.

## Observed

OpenCode's built `skills/land-branch/SKILL.md` tells a run to write each batch's PR body by following the checkout's
`claude/commands/pr-description.md`. That is the Claude copy. It still holds `${CLAUDE_PLUGIN_ROOT}/...` paths and
Claude frontmatter, which an OpenCode session cannot resolve. The build writes an OpenCode copy of the command, but the
skill never points at it.

## Cause

`claude/skills/land-branch/SKILL.md:263` names `${CLAUDE_SKILL_DIR}/../../commands/pr-description.md`. The
`${CLAUDE_SKILL_DIR}` substitution in `bin/build-opencode` turns it into `$SRC/commands/pr-description.md`. The build
redirects that exact path for `merge-fix-loop` with a one-off `rewrite` block, near line 400, but has none for
`land-branch`. Nothing checks that no source command path survives in the output.

## Repro

1. `OPENCODE_OUT=$TMPDIR/oc bin/build-opencode`
2. `grep -n pr-description $TMPDIR/oc/skills/land-branch/SKILL.md`

Expected: the path points at `$TMPDIR/oc/commands/pr-description.md`. Actual: line 270 points at the checkout's
`claude/commands/pr-description.md`.

## Fix

This shares a design call with 20261129-opencode-work-queue-reads-raw-claude-skills: how wide the build's redirect and
its loud check reach. One option adds a `land-branch` rewrite like the `merge-fix-loop` one. The other redirects
`$SRC/commands/<name>.md` for every built command in `convert_body()`, and fails the build when any source path
survives in the output. That one also retires the one-off rewrites.
