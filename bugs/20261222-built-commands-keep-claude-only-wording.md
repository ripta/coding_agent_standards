# Built `work-on` and `work-queue` keep Claude-only wording and one dead command reference

**Status:** open

## Observed

The Codex and OpenCode builds of `work-on` and `work-queue` tell the reader things that are wrong on that platform, or
that do not read as English. No token check sees any of them.

- Codex `work-on` tells the reader to run `/migrate-era`, which the Codex bundle does not build
- Codex `work-on` reads "with available user-question", "the same available user-question call", and "If the arguments
  in the user's request includes"
- Codex `work-queue` says to arm a timer, and in step 4 not to start a shell timer
- Both builds say to run a worktree's install "through `cg_run`", in the sandbox
- OpenCode `work-queue` says to run commands "with the sandbox disabled", names only the project's `CLAUDE.md`, and
  writes `/schedule-proposal` as a command, though the build ships it as a skill

Every one of these is also in the build of the commit before the run commands were thinned into the run doc. The
thinning did not cause them.

## Cause

The source wording is written for Claude Code, and the builds rewrite it only where an entry names it.

- `claude/commands/work-on.md:51` names `/migrate-era`
- `codex/scripts/translate.py` `translate` replaces the tool name `AskUserQuestion` with "available user-question",
  which leaves the grammar of `claude/commands/work-on.md:44` and `:76` broken
- `bin/build-codex` `convert_skill` replaces `$ARGUMENTS` with a plural phrase, before "includes" at
  `claude/commands/work-on.md:176`
- `claude/commands/work-queue.md:37` says to arm a timer. The Codex text at `codex/scripts/translate.py:659` says not to
  start a shell timer
- `claude/commands/work-queue.md:563` says to install through `cg_run`
- `claude/commands/work-queue.md:79`, `:168`, and `:218` hold the sandbox, `CLAUDE.md`, and `/schedule-proposal` wording

## Repro

1. Run `bin/build-codex` and `bin/build-opencode`.
2. Read the built `work-on` and `work-queue` in each output, and search them for the quoted phrases.

Expected: each sentence is true on that platform and reads as English. Actual: the phrases above are there.

## Fix

Each item needs wording chosen for that platform.

- `/migrate-era` in Codex is a design call. Either the Codex bundle ships `migrate-era`, or a keyed rewrite tells a
  Codex run what to do with an old-era project without it
- The grammar needs one keyed rewrite per sentence, ahead of the generic replacements. Rewording the source sentence so
  that any replacement reads well is the other option
- The timer, `cg_run`, sandbox, instruction-file, and slash-command items need a call on what each platform can do.
  Each is then a keyed rewrite in `codex/scripts/translate.py` or a `rewrite_spans` entry in `bin/build-opencode`

A check could follow each fix, since a token list cannot see these: assert the built command does not hold the old
phrase.
