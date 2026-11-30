# `memory.py sweep` reports a memory linked from a hub file as having no index line

**Status:** open

**Confirmed:** 2026-11-30. A scratch `--root` with a hub reproduces it (see Repro).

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
