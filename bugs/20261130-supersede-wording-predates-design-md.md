# Three files still say an ADR is superseded when its reason no longer holds

**Status:** open

**Confirmed:** 2026-11-30, by grep against the working tree.

## Observed

`claude/project-management/design.md` defines **superseded** as an ADR replaced by a newer one that decides differently,
for a new reason. A part whose reason failed is struck, not superseded. Three files still give the older meaning:

- `claude/rules/decision-making.md:133`: "a new ADR that supersedes it when its reason no longer holds"
- `claude/project-management/design-convergence.md:130`: "superseding it when its reason no longer holds"
- `claude/agents/reviewer.md:84`: "superseded when its reason no longer holds"

An agent that follows these offers a superseding ADR where `design.md` calls for striking the part.

## Cause

The commit "Strike failed ADR parts in place and route conflicts to amendments or deviations" changed `design.md`
"Lifecycle" and "Changing an Accepted ADR". It did not update the three files that restate the rule.

## Repro

`grep -rn "reason no longer holds" claude/` lists the three lines. `design.md` line 30 and the "Changing an Accepted
ADR" section give the current meaning.

## Fix

Reword each line to match `design.md`. A principle whose reason failed is struck by an amendment. A new ADR supersedes
the old one only when a different decision replaces it, for a new reason. No design call is needed. The rule was decided
in `design.md`.
