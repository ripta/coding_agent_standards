# `memory.py sweep` flags every memory that legacy triage migrated as "no instances"

**Status:** fixed 2026-11-29

**Fixed:** 2026-11-29. Legacy triage now adds a `Migrated: <date>` line after `Scope`, per
`claude/commands/memory-sweep.md` and the format in `claude/rules/memory.md`. `memory.py sweep` accepts an observation
or pattern with no instances when it carries that line. Its expiry clock starts at the migration date, which an edit
cannot reset. A malformed date is a problem. A memory with no instances and no `Migrated` line is still flagged.
Regression tests are in `claude/scripts/test_memory.py`.

**Open follow-up:** memories migrated before this fix carry no `Migrated` line, so the sweep still flags them. Add
`Migrated: 2026-11-29` to the 49 memories the 2026-11-29 sweep migrated. That edits the machine's memory directories,
which `rules/memory.md` leaves to `/memory-sweep` and the user.

**Confirmed:** 2026-11-29. A scratch memory with `Tier`, `Home`, and `Scope` lines and no `## Instances` section made
`python3 claude/scripts/memory.py sweep --root <dir>` report `"problems": ["no instances"]`.

## Observed

Legacy triage in `/memory-sweep` adds `Tier`, `Home`, and `Scope` lines to a legacy memory and adds no instances. The
next sweep then reports every migrated observation as a format problem. The problem count in the sweep log rises by one
per migrated memory, and the real problems are buried among them.

## Cause

`claude/commands/memory-sweep.md` section 4 says: "Add no instances, since its expiry clock starts at `modified`."
`claude/scripts/memory.py` flags any observation or pattern with an empty `## Instances` list as `no instances`, in the
header checks near line 216. The two disagree.

## Repro

1. Take a legacy `feedback` memory with no `Tier` line.
2. Add `Tier: observation`, a `Home` line, and a `Scope` line after the frontmatter, and add no `## Instances` section.
3. Run `python3 claude/scripts/memory.py sweep --root <dir>`.

Expected: no problem for that memory. Actual: `"problems": ["no instances"]`.

## Fix

This needs a design call:

- Let the script accept an observation with no instances, and take its expiry clock from `modified`. That is what the
  command already assumes. A memory written by hand with no instances would then pass silently too.
- Mark a migrated memory with its own line, such as `Migrated: <date>`, and exempt only those. The command would add the
  line, and the expiry clock could start from it instead of `modified`, which any edit resets.
- Have legacy triage add a first instance. `rules/memory.md` says a load or a read is never an instance, so this needs a
  new instance kind or a rule change.

The 2026-11-29 entry in `memory-sweep-log.jsonl` counts these false problems. Its problem total is 50, and 49 of those
are false.
