# The memory rules disagree on who may delete a memory

**Status:** open

**Purpose:** a memory deletion cannot be undone, so the rule keeps it behind the user's approval, per `rules/memory.md`
"Contradictions".

**Reach:** a session whose user asks for a memory to move to its home outside a sweep.

**Harm:** the session either breaks a rule it was given, or leaves the memory in place. A leftover memory repeats a
lesson that now has another home, and the two can drift apart. Neither has been seen to happen.

## Observed

Two rules give different answers:

- `rules/memory.md` "Contradictions" says "Only `/memory-sweep` deletes, after the user approves"
- `practices/memory-sweep-rules.md` "Homes and Promotion" says a promotion "moves the lesson to that home, then deletes
  the memory". It says the promotion needs "the user's approval in the sweep, or their own request"

## Cause

`claude/rules/memory.md:66` names the command that may delete. `claude/practices/memory-sweep-rules.md:19` also
has a promotion that the user asked for delete the memory.

## Repro

Read both sections, then ask a session to move one memory into a project's `CLAUDE.md`.

- Expected: one answer on whether the session may delete the memory afterward
- Actual: one rule forbids it, and the other requires it

## Fix

One design call:

- Let a promotion the user asked for delete its memory, and say so in "Contradictions". The deletion should then use the
  sweep's trash directory, so it can be undone
- Keep deletion with the sweep alone. A promotion outside a sweep then leaves the memory for the next sweep to remove
