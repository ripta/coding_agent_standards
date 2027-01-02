# The sweep log never records which memories a sweep expired or promoted

**Status:** fixed 2027-01-01

**Fixed:** 2027-01-01, by logging each action as it happens, the first option under "Fix". `memory.py trash` and
`memory.py retier` take a required `--reason`, and `memory.py note` records a hold or a keep. Each appends one line to
the sweep log with the date, the action, the reason, and the memory's directory and file names. The reason comes from a
fixed list, so no line holds a memory's text. The log opens before the action changes anything, so an unwritable log
stops the action.

`memory.py evidence` reports each sweep's record and writes nothing. A trashed file with no log line shows with the
reason `unknown`. For a sweep that ran before the fix, what expired, was promoted, held, kept, or retiered reads as
null. Those sweeps cannot be rebuilt in full.

A path given relative to the memory directory filed the trashed memory under no directory name. The same change fixes
that.

`memory-sweep-rules.md` now has every promotion remove its memory with `memory.py trash`, which logs it. A demotion
made by hand outside `/memory-sweep` still logs nothing.

An older plugin snapshot logs no actions. When it trashes a memory without recording a sweep, the next newer sweep still
reads as logged, and only the `unknown` trash entry shows the gap.

The old relative-path defect could file a trashed memory under the date alone. `evidence` lists such a file with an
unknown directory.

**Confirmed:** 2026-12-21, by reading `memory.py` and `memory-sweep.md`. See Cause.

## Observed

The memory lifecycle's trial review needs a record of each sweep: the instance counts, the untiered-new count, and what
expired or was promoted. `memory.py sweep --record` logs the first two. Nothing logs the last two.

After a sweep, the only record of what was promoted, held, kept, or trashed is the final message of the session that ran
`/memory-sweep`. That message is gone when the session ends. The trial review then cannot say how many observations
expired or how many lessons reached their home.

The trash directory is partial evidence at best. It holds every trashed memory under the sweep's date. It does not say
why each one was trashed. An expiry, a promotion, and a plain deletion all end with the same `trash` call.

The log's counts are also taken after the answers are applied. An `expired` or `ready_promote` count in it is what was
left over, not what the sweep acted on.

## Cause

- `sweep` in `claude/scripts/memory.py` appends only `{"date", "summary"}` to the sweep log when `record` is set. The
  summary holds status counts, `untiered_new`, `instances`, and `problems`.
- `trash` in the same file takes a path and a date. It records no reason, and writes nothing to the sweep log.
- `retier` writes nothing to the sweep log either.
- `claude/commands/memory-sweep.md` section "Report" lists what was retiered, promoted, held, kept, and trashed only in
  the command's final message. It runs `memory.py sweep --record` once every answer is applied.

## Repro

1. Make a scratch `--root` with one memory directory that holds an expired observation.
2. Run `python3 claude/scripts/memory.py trash <file>` on it, as the command does for an approved expiry.
3. Run `python3 claude/scripts/memory.py sweep --root <root> --record`.
4. Read the last line of the sweep log.

Expected: the line says one memory expired, and names it. Actual: the line holds only the date and the status counts,
and the trashed memory appears nowhere in it.

Point the script's state paths at a scratch directory first, so the repro does not append to the real log or move the
real last-sweep date.

## Fix

The fix needs a design call, so it is not applied here. The options:

1. **Log each action.** `trash` and `retier` take a reason, such as `expired`, `promoted`, `deleted`, or `contradicted`,
   and each appends one line to the sweep log with the date, the file, the directory, and the reason. A hold and a keep
   get a line too, through a new subcommand. The log then answers the trial review's question by itself. This is the
   complete option. It changes the script's interface and the command's steps.
2. **Log the actions at the end.** `sweep --record` takes the list of actions the command applied, as a file or as
   flags, and writes it into that sweep's log line. The script's other subcommands stay as they are. An action is lost
   when the session ends before the last step runs.
3. **Record the reason in the trash only.** `trash` writes a small sidecar file with the reason beside the trashed
   memory. Expiries and promotions can then be counted from the trash directory. Holds and keeps stay unrecorded.

Either way, a second design call is what a log line may hold. A memory's file name can name private context, and the
log sits outside every repo. The line should carry the file name and the reason, and never the memory's text.

The sweeps that already ran cannot be rebuilt in full. Their dated trash directories show what was trashed, and not why.

## Workarounds

Until the fix lands, copy the "what was retiered, promoted, held, kept, and trashed" list from each sweep's final
message into the trial's record by hand, before the session ends.
