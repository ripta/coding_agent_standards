# ExitPlanMode asks the user to approve a plan that was never written

**Status:** open

**Component:** Claude Code harness (`ExitPlanMode`, and the order of tool calls in one response).

**Reproduces on:** Claude Code 2.1.353.

## Observed

A `/work-queue` run finished planning and sent two scripts in one response. The first wrote the plan file. The second
called `ExitPlanMode`. The write was refused, and the exit still ran. The user was asked to approve a plan that did not
exist.

This happened in two runs on the same day. One user approval went through on an empty plan, and the tool's result held
`plan: null`. That run noticed, entered plan mode again, and asked a second time.

## Cause

Three behaviors combine:

- Auto mode refuses a write to a protected path, such as one under `.claude/`, unless the script holds only tool calls
  with literal values. Plan files live under `~/.claude/plans/`. Both scripts built the plan in a variable first. The
  refusal applies in plan mode too, when the session started in auto mode.
- Tool calls sent in one response all run. A failed one does not cancel the next, and the session sees no result until
  all of them end.
- `ExitPlanMode` does not check that the plan file exists.

## Repro

1. Start an interactive session with `claude --permission-mode plan`.
2. Ask it to call `ExitPlanMode` right away, with no plan file written.

Expected: the call fails and says the plan file is missing. Actual: the user gets the approval prompt. A `PreToolUse`
hook on the call sees an empty `tool_input`. Once the file exists, `tool_input` holds `plan` and `planFilePath`.

Print mode, `claude -p`, cannot show it. It has no `ExitPlanMode` tool.

## Fix

The fix is upstream: `ExitPlanMode` should fail when the plan file is missing or empty.

## Workarounds

- `claude/hooks/block-exit-without-plan.py` denies the call when the plan file is missing or blank. Remove it, its test,
  its entry in `claude/hooks/hooks.json`, and its bullet in `claude/hooks/README.md` once this is fixed.
- `/work-queue`, `/work-on`, and `/migrate-era` say to write the plan as literal text, and to exit in a later response
  once the write succeeds. Keep that text after the fix. It also covers a failed rewrite that leaves an older plan on
  disk, which neither the hook nor an upstream check for a missing file would catch.
