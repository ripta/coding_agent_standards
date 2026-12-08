# `memory.py sweep` reports a memory linked from a hub file as having no index line

**Status:** fixed 2026-12-08

**Fixed:** 2026-12-08. The user chose a `hub_` filename prefix as the hub marker. `memory.py sweep` now reads each
`hub_*.md` that `MEMORY.md` links, one level deep. A memory with a line in such a hub counts as indexed, and its tier is
checked against that line. A hub is no longer swept as a memory. `retier` and `trash` edit hub lines as well as
`MEMORY.md`, and `trash` refuses a hub. `claude/rules/memory.md` "Format" describes hubs. An existing hub needs a
one-time rename to `hub_<topic>.md`, with its link in `MEMORY.md` updated, before the sweep reads it.

**Confirmed:** 2026-11-30. A scratch `--root` with a hub reproduces it (see Repro). Reproduced again 2026-12-08 on a
scratch root with synthetic files.

**Estimate:** medium; one non-trivial design decision. The hub marker is the open call (see "Estimate notes").

## Observed

A memory directory can keep `MEMORY.md` short by moving related lines into a hub file. `MEMORY.md` lists the hub, and
the hub lists the memories it groups. The sweep reports every memory linked only from a hub as
`<file>: no MEMORY.md line`. One directory with three hubs produced 45 of these problems in a single sweep. They bury
the real problems, and the trial log counts them.

The sweep also cannot read a memory's tier from a hub line, so the index-tier check does not cover hub-linked memories.

## Cause

`sweep_directory` in `claude/scripts/memory.py` builds its set of indexed files from `MEMORY.md` alone, through
`parse_index`. It never reads a file that `MEMORY.md` links to. `rules/memory.md` "Format" describes only the
`MEMORY.md` line, and says nothing about hubs.

## Repro

1. Make `<root>/p/memory/` with three files.
   - `MEMORY.md` holds `- [Hub](hub.md) — (fact; hub) hub`.
   - `hub.md` holds `- [Fact](fact.md) — a fact`.
   - `fact.md` is a fact memory with `Tier`, `Home`, and `Scope` lines.
2. Run `python3 claude/scripts/memory.py sweep --root <root>`.

Expected: no problems. Actual: `["fact.md: no MEMORY.md line"]`.

## Fix

The user chose on 2026-11-30 to teach the script about hubs, rather than move hub lines back into `MEMORY.md`. Moving
them back would push a large index past the load cap.

- A memory linked from a file that `MEMORY.md` lists counts as indexed. Read links one level deep only.
- The index-tier check reads that memory's tier prefix from its hub line.
- `rules/memory.md` "Format" says that a hub may hold index lines, in the same format, and that the index line for a
  hub-linked memory lives in the hub.
- Design call: whether a hub needs its own marker, such as a `hub_` name prefix or a frontmatter key, or whether any
  linked file counts. A marker keeps a link in an ordinary memory's body from counting as an index line.

## Workarounds

`/memory-sweep` triage writes tier prefixes on hub lines. Until the fix lands, the hub-linked memories still show up as
`no MEMORY.md line` problems, and the sweep report reads past them.

## Estimate notes

Re-run 2026-12-08 against the current tree. The repro still prints `fact.md: no MEMORY.md line`. It also shows two
effects the report does not mention.

- `hub.md` is itself assessed as a memory. It has no `Tier` line, so the sweep reports it as `legacy` and
  `untiered_new`. A hub should be excluded from memory assessment, which needs a way to tell it from a memory.
- `retier` and `trash` in `claude/scripts/memory.py` edit only `MEMORY.md`. A hub-linked memory that is retiered keeps
  a stale tier on its hub line. A trashed one leaves a dangling hub line. Both functions need to find the hub line
  too, or the new tier check reports drift that the tools just caused.

Files the fix would touch: `claude/scripts/memory.py` (`parse_index` or a new hub reader, `sweep_directory`, `retier`,
`trash`), `claude/scripts/test_memory.py`, and `claude/rules/memory.md` "Format".

Regression test: a new test in `claude/scripts/test_memory.py`, using the `root` fixture and the `_memory` and
`_lesson` helpers. It builds a `MEMORY.md` with a hub line, and a hub file with a line for a fact memory. It asserts no
`no MEMORY.md line` problem and no `legacy` entry for the hub. It also asserts a tier mismatch reported from the hub
line. It fails
on the current code for the reason the bug gives.

Non-trivial decision: what marks a hub. Candidates are a `hub_` filename prefix, a frontmatter key, the `hub` word the
`MEMORY.md` line already carries in its hook, or no marker. Each is equally correct and robust. Each changes what the
user's existing hubs must look like, and the file format is observable. The bug's Fix section lists it as a design
call, and this run agrees.
