# Docs the Codex bundle copies raw name files the bundle does not ship

**Status:** open

## Observed

The Codex bundle copies most standards docs unchanged. Several name files by a bundle-relative or installed path that
the bundle does not hold. A Codex run that follows one finds nothing.

Two of these docs are ones a built skill tells its reader to open:

- `rules/decision-making.md` names `commands/guardian.md`. `project-management/guardian.md` names it too
- `knowledge/wiki.md` names `profiles/wiki.md` under the installed plugin's path

The others:

- `practices/configuration.md` names `skills/README.md`, `tests/test_standards.py`, and `html_deck.py`
- `rumdl/` names paths under `claude/`
- Several docs name a Claude Code plugin hook by its file name, such as `block-private-terms.sh` in
  `rules/disclosure.md`

`languages/python.md` also names `tests/test_models.py`. That one is an example path in the reader's own project, and
is not a defect.

## Cause

`bin/build-codex` copies these directories as they are. Commands become skills, so `commands/` is not in the bundle. No
profile but the baseline is shipped, and neither are `skills/README.md`, the tests, or the Claude hooks. The build's
cited-path test reads built items only: skills, the docs beside them, roles, and the translated convergence doc.

## Repro

1. Run `bin/build-codex`.
2. In the output, search for `commands/guardian.md` and `profiles/wiki.md`, then look for each file.

Expected: each named file is in the bundle. Actual: neither is.

## Fix

Each needs a design call, with these options:

- Ship the named file. `skills/README.md` cites `setup_permissions.py`, which the bundle also leaves out, so shipping it
  adds a dangling name of its own
- Rewrite the citing line for Codex in `bin/build-codex`, as it already does for a few docs
- Reword the shared doc so it names no file that one platform lacks

After the fix, the cited-path test in `tests/test_build_codex.py` could cover the copied docs too.
