import { subagentText } from './lines'
import type { Line, Part } from './lines'
import { ACCENT } from './run-progress/band'
import type { Chip } from './run-progress/band'
import { bugChip, sweepHeadline } from './run-progress/bug-sweep'
import { batchChip, landingHeadline } from './run-progress/land-branch'
import type { Landing, Run, Sweep } from './run-progress/types'
import { headline, isActive, milestoneChip } from './run-progress/work-queue'
import type { Subagent } from './subagents'

const bold = (text: string): Line => ({ parts: [{ text, isBold: true }] })
const chipPart = (chip: Chip, text: string): Part => ({ text, color: chip.color, isDim: chip.isDim })

function queueLines(r: Run): Line[] {
  return [
    bold(headline(r)),
    ...r.rows.flatMap(row => [
      {
        gapBefore: true,
        parts: [{
          text: `${row.id}${row.title ? ` · ${row.title}` : ''}${isActive(row.current) ? ` · ${row.current.step}` : ''}`,
          color: ACCENT,
          isBold: true,
        }],
      },
      ...(row.held ? [{ wraps: true, parts: [{ text: `⏸ held: ${row.held}`, isDim: true }] }] : []),
      ...(row.blocked
        ? [{ wraps: true, parts: [{ text: `✗ blocked: ${row.blocked}`, color: 'error' as const }] }]
        : []),
      ...row.milestones.map(m => {
        const chip = milestoneChip(m)
        const text = `${chip.glyph} ${m.id}${m.commit ? ` ${m.commit}` : ''}${m.title ? ` ${m.title}` : ''}`
        return { parts: [chipPart(chip, text)] }
      }),
    ]),
  ]
}

function landingLines(l: Landing): Line[] {
  return [
    bold(landingHeadline(l)),
    ...(l.batches.length === 0 ? [{ parts: [{ text: 'No batches planned yet.', isDim: true }] }] : []),
    ...l.batches.flatMap(b => {
      const chip = batchChip(b)
      const text = `${chip.glyph} ${b.name}${b.pr !== undefined ? ` #${b.pr}` : ''} · ${b.status}`
      const note = Object.hasOwn(l.notes, b.name) ? l.notes[b.name] : undefined
      return [
        { gapBefore: true, parts: [chipPart(chip, text)] },
        ...(b.after !== undefined && b.after.length > 0
          ? [{ wraps: true, parts: [{ text: `lands after: ${b.after.join(', ')}`, isDim: true }] }]
          : []),
        ...(note !== undefined ? [{ wraps: true, parts: [{ text: note }] }] : []),
      ]
    }),
  ]
}

function sweepLines(s: Sweep): Line[] {
  return [
    bold(sweepHeadline(s)),
    ...(s.bugs.length === 0 ? [{ parts: [{ text: 'No bugs on the list.', isDim: true }] }] : []),
    ...s.bugs.flatMap(b => {
      const chip = bugChip(b)
      return [
        { gapBefore: true, parts: [chipPart(chip, `${chip.glyph} ${b.id} · ${b.status}`)] },
        ...(b.commit !== undefined ? [{ parts: [{ text: b.commit, isDim: true }] }] : []),
        ...(b.note !== undefined ? [{ wraps: true, parts: [{ text: b.note }] }] : []),
      ]
    }),
  ]
}

// Each kind's detail, keyed by its name. A kind hands a state it restored, so the type holds.
export const DETAIL: Readonly<Record<string, (state: never) => Line[]>> = {
  'work-queue': queueLines,
  'land-branch': landingLines,
  'bug-sweep': sweepLines,
}

// What the panel shows for one run: its detail, then its subagents.
export function panelLines(kindName: string, state: unknown, subagents: Subagent[]): Line[] {
  const lines = DETAIL[kindName]?.(state as never) ?? []
  if (subagents.length === 0) return lines

  return [
    ...lines,
    { gapBefore: true, parts: [{ text: 'Subagents', isBold: true }] },
    ...subagents.map(s => ({
      parts: [{ text: `${s.isRunning ? '●' : '✓'} ${subagentText(s)}`, isDim: !s.isRunning }],
    })),
  ]
}
