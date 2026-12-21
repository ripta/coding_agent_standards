# architecture-exploration's workflow mode can misreport whether assembly finished

**Status:** open

**Validation:** not confirmed. Read from the code, and `rm-rf.py` was run on sample payloads. No workflow-mode run was
made, so the symptoms are not observed.

## Observed

Not yet seen in a run. Workflow mode reads "did assembly finish" from the assemble agent's own report, which can be
wrong in both directions:

- A complete `ARCHITECTURE.md` can be reported as unfinished.
- An output that came out empty can be reported as written.

## Cause

The script returns `partsDir: assembled.scratchRemoved ? null : partsDir`, and `wrote: true` whenever the assemble
agent returned at all (`claude/skills/architecture-exploration/workflow.js:983-988`). `SKILL.md:425-426` reads a
non-null `partsDir` as "Assembly did not finish". `SKILL.md:432-433` says a scratch directory left behind means the run
did not finish. Three paths lead to a wrong report.

First, the delete can be denied. The assemble brief at `workflow.js:923-925` says to "remove the scratch directory
`${partsDir}` entirely", and names no command. The plugin's PreToolUse hook `claude/hooks/block-rm-rf.sh`, registered
for Bash at `claude/hooks/hooks.json:56-64`, denies `rm` with both a recursive and a force flag. Its reason says to use
`unlink` and `rmdir`, "or ask the user to delete it". A workflow agent has no user to ask.

Other recursive deletes pass
the hook: `rm -r`, `find -delete`, and `shutil.rmtree`. So an agent that retries may still succeed. Which it does is
not determinable from the code. The Claude Code docs say plugin hooks run inside subagents. They do not mention
Workflow agents.

Second, `scratchRemoved` is optional in the assemble schema (`workflow.js:953`, only `files` is required). An agent
that leaves it out yields `undefined`, which also returns a non-null `partsDir`.

Third, a partial assembly reports `wrote: true`. When any output is empty, the brief keeps the scratch directory, but
the script still returns `wrote: true` with that file at `bytes: 0`. `SKILL.md` has no check for a zero-byte output.

`workflow.test.mjs:99` always stubs `scratchRemoved: true`. No test covers `false`, a missing value, or a zero-byte
output.

## Repro

1. Run `/architecture-exploration` on a repo with more than about 200 files, so it picks workflow mode, and approve
   workflow mode.
2. After it finishes, check for `.architecture-parts/` at the scope root, the sizes of the written files, and the
   skill's final report.

Expected: the report calls the run finished exactly when every output is non-empty.

Suspected actual: a denied or skipped delete makes a finished run read as unfinished. An empty output reads as written.

## Fix

The script should derive the outcome from facts it can check, not from the agent's word: `wrote` from every output's
byte count, and whether parts survive from that same result. A test should cover each of the three paths.

Design calls:

- Who removes the scratch directory: the assemble agent with a named command that the hook allows, such as `rm -r`;
  the caller in `SKILL.md` after it checks the outputs; or nobody, with the directory left for the user
- Whether the scratch directory needs a `.gitignore` line or a home outside the repo. It sits at the scope root, inside
  the user's repo, so a surviving directory shows up untracked, and a broad `git add` would commit it
