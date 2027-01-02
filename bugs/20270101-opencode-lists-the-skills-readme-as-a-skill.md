# OpenCode lists the built skills README as a skill

**Status:** open

**Validation:** confirmed on OpenCode 2.5.1 that the skill list holds the entry. Whether OpenCode offers a skill with no
description to the model was not checked.

**Purpose:** the build ships `skills/README.md` so the docs it copies can cite it, per the commit "Build OpenCode from a
staged snapshot of the standards it reads". It is a doc, not a skill.

**Reach:** anyone who builds the OpenCode output and lists `opencode/skills` under `skills` in
`~/.config/opencode/opencode.json`, as `README.md` "Installing into OpenCode" says to.

**Harm:** the user's skill list shows a `README` entry that does nothing useful when it is picked.

## Observed

OpenCode's skill list holds an entry named `README`, with no description, beside the built skills.

## Cause

`bin/build-opencode` copies `claude/skills/README.md` to `skills/README.md` in the output. OpenCode reads a markdown
file at the top of a skills directory as a skill.

## Repro

1. Run `bin/build-opencode` with `OPENCODE_OUT` set to a scratch directory.
2. Write a temporary `opencode.json` whose `skills` lists the absolute path of that output's `skills` directory.
3. Run `opencode serve` with that config, then `GET /api/skill`.

Expected: only the built skills. Actual: the list also holds `README`, whose path ends in `skills/README.md`.

## Fix

One design call. `practices/configuration.md` and `hooks/README.md` cite the file, and the build copies the first as it
is.

- Ship the README outside `skills/`, and rewrite the citations in the copied docs. Those docs are raw copies today
- Move what the docs cite out of the skills README into a practices doc, and stop shipping the README. The Claude and
  Codex text then changes too
