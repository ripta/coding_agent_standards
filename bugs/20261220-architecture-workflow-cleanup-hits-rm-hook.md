# architecture-exploration's assemble agent is told to delete its scratch directory, which the rm hook denies

**Status:** open

**Validation:** not confirmed. Read from the code. Not run, because it needs a workflow-mode run on a large repo.

## Observed

Not yet seen in a run. In workflow mode, a successful assembly may still leave `.architecture-parts/` behind. The
skill then reports the run as unfinished, though `ARCHITECTURE.md` was written in full.

## Cause

The Assemble phase brief in `claude/skills/architecture-exploration/workflow.js:923-925` tells the agent to "remove
the scratch directory `${partsDir}` entirely" once every output is non-empty. The natural command for that is
`rm -rf`.

The plugin registers `claude/hooks/block-rm-rf.sh` as a PreToolUse hook on Bash and the cg run tools
(`claude/hooks/hooks.json:64`). It denies any `rm` with both a recursive and a force flag.

When the hook denies the delete, the agent reports `scratchRemoved: false`. `workflow.js:988` then returns
`partsDir`. `SKILL.md:425-426` reads a non-null `partsDir` as "Assembly did not finish", and `SKILL.md:432-433` says
a scratch directory left behind means the run did not finish.

Two facts are unchecked. First, whether plugin hooks fire inside Workflow agents. Second, whether the agent falls back
to deleting each file with `rm` and then the directory with `rmdir`, which the hook's own reason suggests.

## Repro

1. Run `/architecture-exploration` on a repo with more than about 200 files, so it picks workflow mode, and approve
   workflow mode.
2. After it finishes, check for `.architecture-parts/` at the scope root, and read the skill's final report.

Expected: the directory is gone, and the report does not call the run unfinished.

Suspected actual: the directory remains, and the report names `partsDir` as an unfinished assembly.

## Fix

Design calls:

- Who removes the scratch directory: the assemble agent with per-file `rm` and `rmdir`, named in its brief; or the
  caller in `SKILL.md`, after it checks the outputs; or nobody, with the directory left for the user and the skill's
  "did not finish" reading tied to `scratchRemoved` and output sizes instead of the directory's presence
- Whether the brief names the delete command, so the agent does not reach for `rm -rf` first
