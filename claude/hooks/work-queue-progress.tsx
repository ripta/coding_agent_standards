import type { ElementTable, RenderElement, ThemeKey } from 'claude-code'

import type { Current, Milestone, MilestoneStatus, Row, Run, Step, Worker } from '../types'
import { ACCENT, fitChips } from './progress-band'
import type { Band } from './progress-band'
import type { RunKind } from './progress-kind'

export const TOOL = 'work_queue_status'
export const PANE = 'work-queue'
const NAME = 'work-queue'

const STATUSES: readonly MilestoneStatus[] = ['QUEUED', 'IN PROGRESS', 'DONE', 'DROPPED', 'HELD', 'BLOCKED']
const STEPS: readonly Step[] = [
  'implementing', 'reviewing', 'fixing', 'committing', 'integrating', 'row-review', 'final-review',
  'finished',
]

const GLYPH: Record<MilestoneStatus, string> = {
  QUEUED: '○',
  'IN PROGRESS': '●',
  DONE: '✓',
  DROPPED: '–',
  HELD: '⏸',
  BLOCKED: '✗',
}
const DIM: ReadonlySet<MilestoneStatus> = new Set(['QUEUED', 'DROPPED', 'HELD'])
const COLOR: Partial<Record<MilestoneStatus, ThemeKey>> = {
  'IN PROGRESS': ACCENT,
  DONE: 'success',
  BLOCKED: 'error',
}

const CURRENT_SCHEMA = {
  type: 'object',
  description: 'What the coordinator is doing now',
  properties: {
    milestone: { type: 'string', description: 'Milestone being worked, e.g. "PROJ-004 M3"' },
    step: { type: 'string', enum: STEPS },
  },
  required: ['step'],
}

const INPUT_SCHEMA = {
  type: 'object',
  properties: {
    rows: {
      type: 'array',
      description: 'Every queue row in the run, in run order',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string', description: 'Milestone range, e.g. "PROJ-004 M3-M5"' },
          title: { type: 'string' },
          held: { type: 'string', description: 'Why the row is held, when it is' },
          blocked: { type: 'string', description: 'Why the row is blocked, when it is' },
          current: {
            ...CURRENT_SCHEMA,
            description: 'What the coordinator is doing for this row. Mark it finished, or omit it, when done',
          },
          milestones: {
            type: 'array',
            items: {
              type: 'object',
              properties: {
                id: { type: 'string', description: 'Milestone ID, e.g. "PROJ-004 M3"' },
                title: { type: 'string' },
                status: { type: 'string', enum: STATUSES },
                commit: { type: 'string', description: 'Short SHA once committed' },
              },
              required: ['id', 'status'],
            },
          },
        },
        required: ['id', 'milestones'],
      },
    },
    current: {
      ...CURRENT_SCHEMA,
      description: 'What the coordinator is doing now. Rows with their own current take precedence',
    },
  },
  required: ['rows'],
}

const DESCRIPTION = [
  'Report /work-queue run progress so the person can see it above the prompt.',
  'Send the whole queue every time. Each call replaces the previous snapshot.',
  'Call it after the plan is approved, and whenever a milestone status or the current step changes.',
  'Set current on each row in flight. A row\'s current wins over the run\'s.',
  'Mark a row\'s current "finished", or leave it out, once that row is done.',
  'With one row in flight, current on the run or on the row reads the same.',
  'Send step "finished" on the run\'s current when the run is done.',
  'Only the /work-queue coordinator may call it. Calls from a subagent are denied.',
].join(' ')

export function parseRun(input: Record<string, unknown>, now: number): Run | string {
  if (!Array.isArray(input.rows)) return 'rows must be an array'
  const rows: Row[] = []
  for (const raw of input.rows as unknown[]) {
    const p = raw as Partial<Row>
    if (typeof p?.id !== 'string' || !Array.isArray(p.milestones)) {
      return 'each row needs an id and a milestones array'
    }
    const milestones: Milestone[] = []
    for (const m of p.milestones as Partial<Milestone>[]) {
      if (typeof m?.id !== 'string' || !STATUSES.includes(m.status as MilestoneStatus)) {
        return `milestone ${String(m?.id)} needs an id and a status of ${STATUSES.join(', ')}`
      }
      milestones.push({ id: m.id, title: m.title, status: m.status as MilestoneStatus, commit: m.commit })
    }
    if (p.current != null && !STEPS.includes(p.current.step)) {
      return `row ${p.id}: current.step must be one of ${STEPS.join(', ')}`
    }
    rows.push({
      id: p.id,
      title: p.title,
      held: p.held,
      blocked: p.blocked,
      milestones,
      current: p.current ?? undefined,
    })
  }
  const cur = (input.current ?? undefined) as Run['current']
  if (cur !== undefined && !STEPS.includes(cur.step)) {
    return `current.step must be one of ${STEPS.join(', ')}`
  }
  return { rows, current: cur, updatedAt: now }
}

export function milestonesOf(r: Run): Milestone[] {
  return r.rows.flatMap(p => p.milestones)
}

export function countOf(r: Run, status: MilestoneStatus): number {
  return milestonesOf(r).filter(m => m.status === status).length
}

function isActive(c: Current | undefined): c is Current {
  return c !== undefined && c.step !== 'finished'
}

// Each row in flight, in row order. A run that names no row's step falls back to its own `current`.
export function inFlight(r: Run): Current[] {
  if (r.current?.step === 'finished') return []
  const rowSteps = r.rows.flatMap(p => (isActive(p.current) ? [p.current] : []))
  if (rowSteps.length > 0) return rowSteps
  return r.current !== undefined ? [r.current] : []
}

function describeStep(c: Current): string {
  return c.milestone ? `${c.milestone} ${c.step}` : c.step
}

// One line for each row in flight, when there are several. A single row is in the headline.
export function inFlightLines(r: Run): string[] {
  const now = inFlight(r)
  return now.length > 1 ? now.map(describeStep) : []
}

// The headline: what runs now, then the tallies worth a glance.
export function headline(r: Run): string {
  const all = milestonesOf(r)
  const parts: string[] = []
  if (r.current?.step === 'finished') {
    parts.push('finished')
  } else {
    const now = inFlight(r)
    if (now.length === 1) parts.push(describeStep(now[0] as Current))
    if (now.length > 1) parts.push(`${now.length} in flight`)
  }
  // A dropped milestone is never work to do, so it counts toward neither side of the tally.
  const dropped = countOf(r, 'DROPPED')
  parts.push(`${countOf(r, 'DONE')}/${all.length - dropped} done`)
  if (dropped > 0) parts.push(`${dropped} dropped`)
  const held = r.rows.filter(p => p.held).length
  const blocked = r.rows.filter(p => p.blocked).length
  if (held > 0) parts.push(`${held} held`)
  if (blocked > 0) parts.push(`${blocked} blocked`)
  return parts.join(' · ')
}

// The chips that fit in `columns`, kept around each row in flight.
export function visibleChips(r: Run, columns: number) {
  return fitChips(milestonesOf(r), focusOf(r), columns)
}

// One anchor for each row in flight: the milestone its `current` names, else its first one in
// progress. The one-row form anchors on the first milestone in progress, as it always has.
function focusOf(r: Run): number[] {
  const all = milestonesOf(r)
  const anchors: number[] = []
  let offset = 0
  for (const p of r.rows) {
    const at = isActive(p.current)
      ? p.milestones.findIndex(m => m.id === p.current?.milestone)
      : -2
    const fallback = p.milestones.findIndex(m => m.status === 'IN PROGRESS')
    const found = at >= 0 ? at : at === -1 ? fallback : -1
    if (found >= 0) anchors.push(offset + found)
    offset += p.milestones.length
  }
  if (anchors.length > 0) return anchors

  const first = all.findIndex(m => m.status === 'IN PROGRESS')
  return [first >= 0 ? first : Math.max(0, all.findIndex(m => m.status === 'QUEUED'))]
}

export function isQueueRunning(r: Run): boolean {
  return r.current?.step !== 'finished'
}

export function workQueueBand(r: Run, worker?: Worker): Band {
  return {
    label: NAME,
    headline: headline(r),
    chips: milestonesOf(r).map(m => ({
      id: m.id,
      glyph: GLYPH[m.status],
      color: COLOR[m.status],
      isDim: DIM.has(m.status),
      isBold: m.status === 'IN PROGRESS',
    })),
    focus: focusOf(r),
    lines: inFlightLines(r),
    worker,
  }
}

function drawPane(r: Run, ui: Pick<ElementTable, 'Box' | 'Text'>): RenderElement {
  const { Box, Text } = ui
  return (
    <Box flexDirection="column">
      <Text bold>{headline(r)}</Text>
      {r.rows.map(p => (
        <Box key={`row-${p.id}`} flexDirection="column" marginTop={1}>
          <Text bold color={ACCENT} wrap="truncate-end">
            {p.id}{p.title ? ` · ${p.title}` : ''}{isActive(p.current) ? ` · ${p.current.step}` : ''}
          </Text>
          {p.held && <Text dimColor wrap="wrap">⏸ held: {p.held}</Text>}
          {p.blocked && <Text color="error" wrap="wrap">✗ blocked: {p.blocked}</Text>}
          {p.milestones.map(m => (
            <Text
              key={`row-${m.id}`}
              color={COLOR[m.status]}
              dimColor={DIM.has(m.status)}
              wrap="truncate-end"
            >
              {GLYPH[m.status]} {m.id}{m.commit ? ` ${m.commit}` : ''}{m.title ? ` ${m.title}` : ''}
            </Text>
          ))}
        </Box>
      ))}
    </Box>
  ) as RenderElement
}

export const workQueue: RunKind<Run> = {
  name: NAME,
  subject: '/work-queue run',
  tool: TOOL,
  toolDescription: DESCRIPTION,
  inputSchema: INPUT_SCHEMA,
  command: 'queue',
  pane: PANE,
  paneTitle: 'Work queue',
  report: (input, last, now) => parseRun(input, now),
  recorded: r => `Recorded ${milestonesOf(r).length} milestones in ${r.rows.length} rows.`,
  isRunning: isQueueRunning,
  band: workQueueBand,
  drawPane,
}
