import type { ElementTable, RenderElement, ThemeKey } from 'claude-code'

import type { BugStatus, Sweep, SweepStep, SweptBug, Worker } from '../types'
import { ACCENT } from './progress-band'
import type { Band } from './progress-band'
import type { RunKind } from './progress-kind'

export const SWEEP_TOOL = 'bug_sweep_status'
export const SWEEP_PANE = 'bug-sweep'
const NAME = 'bug-sweep'

const STATUSES: readonly BugStatus[] = [
  'pending', 'in-progress', 'fixed', 'closed', 'already-closed', 'needs-design', 'by-design-candidate',
  'purpose-unknown', 'unreachable', 'harm-unknown', 'inconclusive', 'rolled-back', 'blocked',
]
const STEPS: readonly SweepStep[] = [
  'baseline', 'approving', 'triaging', 'critiquing', 'fixing', 'checking', 'attributing', 'finished', 'stopped',
]
const ENDED: ReadonlySet<SweepStep> = new Set(['finished', 'stopped'])
const OPEN: ReadonlySet<BugStatus> = new Set(['pending', 'in-progress'])
// The bugs left for a person: a design call, a by-design or purpose question, or a result to look at again. A bug
// that nobody seems to reach, or that harms nobody a source names, is left too.
const FOR_PERSON: ReadonlySet<BugStatus> = new Set([
  'needs-design', 'by-design-candidate', 'purpose-unknown', 'unreachable', 'harm-unknown', 'inconclusive',
])

// Each status has a glyph of its own, so the color never carries it alone.
const GLYPH: Record<BugStatus, string> = {
  pending: '○',
  'in-progress': '●',
  fixed: '✓',
  closed: '∅',
  'already-closed': '–',
  'needs-design': '◆',
  'by-design-candidate': '◇',
  'purpose-unknown': '◈',
  unreachable: '⊘',
  'harm-unknown': '≈',
  inconclusive: '?',
  'rolled-back': '↺',
  blocked: '✗',
}
const COLOR: Partial<Record<BugStatus, ThemeKey>> = {
  'in-progress': ACCENT,
  fixed: 'success',
  closed: 'success',
  'needs-design': 'warning',
  'by-design-candidate': 'warning',
  'purpose-unknown': 'warning',
  unreachable: 'warning',
  'harm-unknown': 'warning',
  'rolled-back': 'error',
  blocked: 'error',
}
const DIM: ReadonlySet<BugStatus> = new Set(['pending', 'already-closed'])

const INPUT_SCHEMA = {
  type: 'object',
  properties: {
    bugs: {
      type: 'array',
      description: 'Every bug on the run list, in run order',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string', description: 'A short name for the bug, such as its file name without the date and .md' },
          status: { type: 'string', enum: STATUSES },
          commit: { type: 'string', description: 'The commit subject, or the stash name of a rolled-back fix' },
          note: { type: 'string', description: 'A few words the person should see, such as why the run stopped on it' },
        },
        required: ['id', 'status'],
      },
    },
    current: {
      type: 'object',
      description: 'What the coordinator is doing now',
      properties: {
        bug: { type: 'string', description: 'The bug being worked, when the step is about one bug' },
        step: { type: 'string', enum: STEPS },
      },
      required: ['step'],
    },
    known_red: { type: 'number', description: 'How many known-red tests the run file lists' },
  },
  required: ['bugs'],
}

const DESCRIPTION = [
  'Report /bug-sweep run progress so the person can see it above the prompt.',
  'Send the whole list every time. Each call replaces the previous snapshot.',
  'Call it once the run list is written, and whenever a bug\'s status, the step, or the known-red count changes.',
  'Send step "finished" when every bug is visited, and "stopped" when the run stops early.',
  'Only the /bug-sweep coordinator may call it. Calls from a subagent are denied.',
].join(' ')

export function parseSweep(input: Record<string, unknown>, now: number): Sweep | string {
  if (!Array.isArray(input.bugs)) return 'bugs must be an array'
  const bugs: SweptBug[] = []
  for (const raw of input.bugs as unknown[]) {
    const p = raw as Partial<SweptBug>
    if (typeof p?.id !== 'string' || !STATUSES.includes(p.status as BugStatus)) {
      return `bug ${String(p?.id)} needs an id and a status of ${STATUSES.join(', ')}`
    }
    bugs.push({
      id: p.id,
      status: p.status as BugStatus,
      commit: typeof p.commit === 'string' ? p.commit : undefined,
      note: typeof p.note === 'string' ? p.note : undefined,
    })
  }

  const cur = (input.current ?? undefined) as Sweep['current']
  if (cur !== undefined && !STEPS.includes(cur.step)) return `current.step must be one of ${STEPS.join(', ')}`
  const knownRed = input.known_red ?? 0
  if (typeof knownRed !== 'number' || !Number.isInteger(knownRed) || knownRed < 0) {
    return 'known_red must be a count'
  }
  return { bugs, current: cur, knownRed, updatedAt: now }
}

export function isSweeping(s: Sweep): boolean {
  return !(s.current !== undefined && ENDED.has(s.current.step))
}

// The headline: what runs now, then the tallies worth a glance.
export function sweepHeadline(s: Sweep): string {
  const count = (status: BugStatus) => s.bugs.filter(b => b.status === status).length
  const parts: string[] = []
  const cur = s.current
  if (cur !== undefined) parts.push(cur.bug && !ENDED.has(cur.step) ? `${cur.bug} ${cur.step}` : cur.step)
  parts.push(`${s.bugs.filter(b => !OPEN.has(b.status)).length}/${s.bugs.length} done`)
  if (count('fixed') > 0) parts.push(`${count('fixed')} fixed`)
  if (count('closed') > 0) parts.push(`${count('closed')} closed`)
  const forPerson = s.bugs.filter(b => FOR_PERSON.has(b.status)).length
  if (forPerson > 0) parts.push(`${forPerson} for you`)
  if (count('rolled-back') > 0) parts.push(`${count('rolled-back')} rolled back`)
  if (count('blocked') > 0) parts.push(`${count('blocked')} blocked`)
  if (s.knownRed > 0) parts.push(`${s.knownRed} known red`)
  return parts.join(' · ')
}

export function sweepBand(s: Sweep, worker?: Worker): Band {
  // The bug the coordinator named is the one to keep in view, else the next one to work.
  let focus = s.bugs.findIndex(b => b.id === s.current?.bug)
  if (focus < 0) focus = s.bugs.findIndex(b => b.status === 'in-progress')
  if (focus < 0) focus = Math.max(0, s.bugs.findIndex(b => b.status === 'pending'))

  return {
    label: NAME,
    headline: sweepHeadline(s),
    chips: s.bugs.map(b => ({
      id: b.id,
      glyph: GLYPH[b.status],
      color: COLOR[b.status],
      isDim: DIM.has(b.status),
      isBold: b.status === 'in-progress',
    })),
    focus,
    worker,
  }
}

function drawPane(s: Sweep, ui: Pick<ElementTable, 'Box' | 'Text'>): RenderElement {
  const { Box, Text } = ui
  return (
    <Box flexDirection="column">
      <Text bold>{sweepHeadline(s)}</Text>
      {s.bugs.length === 0 && <Text dimColor>No bugs on the list.</Text>}
      {s.bugs.map(b => (
        <Box key={`bug-${b.id}`} flexDirection="column" marginTop={1}>
          <Text color={COLOR[b.status]} dimColor={DIM.has(b.status)} wrap="truncate-end">
            {GLYPH[b.status]} {b.id} · {b.status}
          </Text>
          {b.commit !== undefined && <Text dimColor wrap="truncate-end">{b.commit}</Text>}
          {b.note !== undefined && <Text wrap="wrap">{b.note}</Text>}
        </Box>
      ))}
    </Box>
  ) as RenderElement
}

export const bugSweep: RunKind<Sweep> = {
  name: NAME,
  subject: '/bug-sweep run',
  tool: SWEEP_TOOL,
  toolDescription: DESCRIPTION,
  inputSchema: INPUT_SCHEMA,
  command: 'sweep',
  pane: SWEEP_PANE,
  paneTitle: 'Bug sweep',
  report: (input, last, now) => parseSweep(input, now),
  recorded: s => `Recorded ${s.bugs.length} bugs.`,
  isRunning: isSweeping,
  band: sweepBand,
  drawPane,
}
