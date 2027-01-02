import type { On, RenderElement } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

import type { Run } from '../types'
import { describeCall } from '../hooks/progress'
import { startsNewRun } from '../hooks/run-progress/kind'
import { workQueueProgress } from '../hooks/run-progress/work-queue'
import {
  headline, inFlightLines, isQueueRunning, PANE, parseRun, visibleChips, workQueueBand,
} from '../hooks/work-queue-progress'

const PLUGIN = 'coding-standards'
const TOOL = `mcp__${PLUGIN}__work_queue_status`
const SURFACES = ['terminal', 'desktop'] as const

const SNAPSHOT = {
  rows: [
    {
      id: 'PX-4 M1-M3',
      title: 'Queue core',
      milestones: [
        { id: 'PX-4 M1', status: 'DONE', commit: 'abc1234' },
        { id: 'PX-4 M2', status: 'IN PROGRESS' },
        { id: 'PX-4 M3', status: 'QUEUED' },
      ],
    },
    { id: 'PX-6 M1', held: 'depends on PX-5', milestones: [{ id: 'PX-6 M1', status: 'HELD' }] },
  ],
  current: { milestone: 'PX-4 M2', step: 'implementing' },
}

function band(bodyColumns = 100, maxRows = 6) {
  return {
    plugin: PLUGIN,
    component: 'AbovePrompt',
    viewport: { columns: bodyColumns, rows: 40 },
    props: {
      hasSurvey: false,
      isCollapsed: false,
      isWorking: true,
      maxRows,
      bodyColumns,
      scroll: { offset: 0, bodyRows: maxRows },
      view: {},
    },
  } as const
}

// The engine beneath the plugin: its own band, so a test sees the
// fall-through, and a clock.
//
// The band asks every plugin that hooks it for a row of its own, the test included. Matching on
// the plugin keeps the stub beneath this plugin's row instead of drawing a row beside it.
function engine(on: On) {
  on('ui.render', { plugin: PLUGIN }, ($, e) => {
    const { Text } = $.ui.resolve(e)
    return h(Text, { key: 'engine-band' }, 'engine band') as RenderElement
  })
  return mock.clock(on)
}

function run(over: Partial<Run> = {}): Run {
  return { rows: [], updatedAt: 0, ...over }
}

test('headline names the step and the tallies', async () => {
  const r = run({
    rows: [
      { id: 'PX-4 M1-M2', milestones: [{ id: 'PX-4 M1', status: 'DONE' }, { id: 'PX-4 M2', status: 'IN PROGRESS' }] },
      { id: 'PX-6 M1', held: 'waits', milestones: [{ id: 'PX-6 M1', status: 'HELD' }] },
    ],
    current: { milestone: 'PX-4 M2', step: 'reviewing' },
  })
  expect(headline(r)).toBe('PX-4 M2 reviewing · 1/3 done · 1 held')
  expect(headline({ ...r, current: { step: 'finished' } })).toBe('finished · 1/3 done · 1 held')
})

const TWO_ROWS = {
  rows: [
    {
      id: 'PX-4 M1-M2',
      milestones: [{ id: 'PX-4 M1', status: 'DONE', commit: 'abc1234' }, { id: 'PX-4 M2', status: 'IN PROGRESS' }],
      current: { milestone: 'PX-4 M2', step: 'reviewing' },
    },
    {
      id: 'PX-6 M1',
      milestones: [{ id: 'PX-6 M1', status: 'IN PROGRESS' }],
      current: { milestone: 'PX-6 M1', step: 'integrating' },
    },
  ],
}

test('headline counts the rows in flight and the lines name each one', async () => {
  const r = run(TWO_ROWS as Partial<Run>)
  expect(headline(r)).toBe('2 in flight · 1/3 done')
  expect(inFlightLines(r)).toEqual(['PX-4 M2 reviewing', 'PX-6 M1 integrating'])

  const done = run({ ...(TWO_ROWS as Partial<Run>), current: { step: 'finished' } })
  expect(headline(done)).toBe('finished · 1/3 done')
  expect(inFlightLines(done)).toEqual([])

  const oneLeft = run({
    rows: [
      { ...(TWO_ROWS.rows[0] as Run['rows'][number]), current: { step: 'finished' } },
      TWO_ROWS.rows[1] as Run['rows'][number],
    ],
  })
  expect(headline(oneLeft)).toBe('PX-6 M1 integrating · 1/3 done')
  expect(inFlightLines(oneLeft)).toEqual([])
})

test('a run is running until its own step is finished', async () => {
  expect(isQueueRunning(run(TWO_ROWS as Partial<Run>))).toBe(true)
  expect(isQueueRunning(run({ ...(TWO_ROWS as Partial<Run>), current: { step: 'finished' } }))).toBe(false)
})

function longRows(): Run {
  const row = (proj: string, at: number, step: 'reviewing' | 'integrating') => {
    const milestones = Array.from({ length: 15 }, (_, i) => ({
      id: `${proj} M${i + 1}`,
      status: i < at ? ('DONE' as const) : i === at ? ('IN PROGRESS' as const) : ('QUEUED' as const),
    }))
    return { id: `${proj} M1-M15`, milestones, current: { milestone: `${proj} M${at + 1}`, step } }
  }
  return run({ rows: [row('PX-4', 7, 'reviewing'), row('PX-6', 7, 'integrating')] })
}

test('a narrow band keeps both rows in flight in view', async ($, on) => {
  engine(on)
  await $.tool.call({ tool: TOOL, ...longRows() } as never)

  const r = longRows()
  const { chips, before, after, gaps } = visibleChips(r, 40)
  expect(chips.some(m => m.id === 'PX-4 M8')).toBe(true)
  expect(chips.some(m => m.id === 'PX-6 M8')).toBe(true)
  expect(before + chips.length + after + gaps.reduce((n, g) => n + g, 0)).toBe(30)

  for (const surface of SURFACES) {
    const ui = await $.ui.mount({ ...band(40), surface })
    expect(await ui.find({ type: 'Text', text: '●PX-4 M8' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: '●PX-6 M8' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: 'PX-4 M8 reviewing' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: 'PX-6 M8 integrating' })).toBeDefined()
    await ui.unmount()
  }
})

test('the band anchors each row at its current milestone, else its first one in progress', async () => {
  const r = longRows()
  const first = r.rows[0] as Run['rows'][number]
  const second = r.rows[1] as Run['rows'][number]
  expect(workQueueBand(r).focus).toEqual([7, 22])

  first.current = { milestone: 'PX-4 M3', step: 'fixing' }
  expect(workQueueBand(r).focus).toEqual([2, 22])

  second.current = { step: 'fixing' }
  expect(workQueueBand(r).focus).toEqual([2, 22])
})

test('a dropped milestone counts toward no tally and is never next', async () => {
  const r = run({
    rows: [{
      id: 'PX-4 M1-M3',
      milestones: [
        { id: 'PX-4 M1', status: 'DONE' },
        { id: 'PX-4 M2', status: 'DROPPED' },
        { id: 'PX-4 M3', status: 'QUEUED' },
      ],
    }],
  })
  expect(headline(r)).toBe('1/2 done · 1 dropped')
  const milestones = Array.from({ length: 30 }, (_, i) => ({
    id: `PX-7 M${i + 1}`,
    status: i < 20 ? ('DROPPED' as const) : ('QUEUED' as const),
  }))
  const { chips } = visibleChips(run({ rows: [{ id: 'PX-7 M1-M30', milestones }] }), 40)
  expect(chips.some(m => m.id === 'PX-7 M21')).toBe(true)

  const allDropped = run({ rows: [{ id: 'PX-8 M1', milestones: [{ id: 'PX-8 M1', status: 'DROPPED' }] }] })
  expect(headline(allDropped)).toBe('0/0 done · 1 dropped')

  const before = Array.from({ length: 30 }, (_, i) => ({
    id: `PX-9 M${i + 1}`,
    status: i < 25 ? ('DROPPED' as const) : i === 25 ? ('IN PROGRESS' as const) : ('QUEUED' as const),
  }))
  const shown = visibleChips(run({ rows: [{ id: 'PX-9 M1-M30', milestones: before }] }), 40).chips
  expect(shown.some(m => m.id === 'PX-9 M26')).toBe(true)
})

test('chips that do not fit keep the current milestone in view', async () => {
  const milestones = Array.from({ length: 30 }, (_, i) => ({
    id: `PX-7 M${i + 1}`,
    status: i < 20 ? ('DONE' as const) : i === 20 ? ('IN PROGRESS' as const) : ('QUEUED' as const),
  }))
  const { chips, before, after } = visibleChips(run({ rows: [{ id: 'PX-7 M1-M30', milestones }] }), 60)
  expect(chips.some(m => m.id === 'PX-7 M21')).toBe(true)
  expect(before > 0).toBe(true)
  expect(after > 0).toBe(true)
  expect(before + chips.length + after).toBe(30)
})

test('tool calls are described briefly', async () => {
  expect(describeCall('Edit', { file_path: '/a/b/foo.go' })).toBe('Edit foo.go')
  expect(describeCall('Bash', { command: 'make test' })).toBe('Bash make test')
  expect(describeCall('Agent', {})).toBe('Agent')
})

test('no run leaves the band to the engine', async ($, on) => {
  engine(on)
  for (const surface of SURFACES) {
    const ui = await $.ui.mount({ ...band(), surface })
    expect(await ui.find({ type: 'Text', text: 'engine band' })).toBeDefined()
    await ui.unmount()
  }
})

test('a snapshot draws the band', async ($, on) => {
  engine(on)
  const ran = await $.tool.call({ tool: TOOL, ...SNAPSHOT })
  expect(ran.deny).toBeUndefined()

  for (const surface of SURFACES) {
    const ui = await $.ui.mount({ ...band(), surface })
    expect(await ui.find({ type: 'Text', text: 'engine band' })).toBeUndefined()
    expect(await ui.find({ type: 'Text', text: 'PX-4 M2 implementing · 1/4 done · 1 held' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: '✓PX-4 M1' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: '⏸PX-6 M1' })).toBeDefined()
    await ui.unmount()
  }
})

test('two rows in flight draw one band naming both', async ($, on) => {
  engine(on)
  const ran = await $.tool.call({ tool: TOOL, ...TWO_ROWS })
  expect(ran.deny).toBeUndefined()

  for (const surface of SURFACES) {
    const ui = await $.ui.mount({ ...band(), surface })
    expect(await ui.find({ type: 'Text', text: '2 in flight · 1/3 done' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: 'PX-4 M2 reviewing' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: 'PX-6 M1 integrating' })).toBeDefined()
    await ui.unmount()
  }
})

test('a bad step on a row is refused, naming the row', async () => {
  const rows = [{ id: 'PX-4 M1', milestones: [{ id: 'PX-4 M1', status: 'IN PROGRESS' }], current: { step: 'nope' } }]
  const parsed = parseRun({ rows }, 0)
  expect(typeof parsed === 'string' && parsed.startsWith('row PX-4 M1: current.step must be one of')).toBe(true)
  expect(parseRun({ rows: [], current: { step: 'nope' } }, 0)).toMatch(/^current\.step must be one of/)
})

test('a null current is the same as none', async () => {
  const rows = [{ id: 'PX-4 M1', milestones: [{ id: 'PX-4 M1', status: 'IN PROGRESS' }], current: null }]
  const parsed = parseRun({ rows, current: null }, 5)
  expect(typeof parsed).toBe('object')
  expect((parsed as Run).current).toBeUndefined()
  expect((parsed as Run).rows[0]?.current).toBeUndefined()
})

test('a bad snapshot is refused', async ($, on) => {
  engine(on)
  const ran = await $.tool.call({ tool: TOOL, rows: [{ id: 'PX-4 M1', milestones: [{ id: 'PX-4 M1', status: 'NOPE' }] }] })
  expect(typeof ran.deny === 'string' || ran.isError === true).toBe(true)
  const old = await $.tool.call({ tool: TOOL, phases: [{ id: '59', milestones: [] }] } as never)
  expect(typeof old.deny === 'string' || old.isError === true).toBe(true)
})

test('the band follows the active subagent', async ($, on) => {
  engine(on)
  on('agent.spawn', () => ({ model: 'sonnet', agentId: 'agent-1' }))
  on('tool.call', () => ({ result: 'ok' }))
  on('turn.complete', ($, e) => ({ text: e.answer }) as never)

  await $.tool.call({ tool: TOOL, ...SNAPSHOT })
  await $.agent.spawn({
    tool_use_id: 'tu-1',
    prompt: 'Implement PX-4 M2',
    description: 'Implement PX-4 M2',
    subagentType: 'coding-standards:implementer',
    provider: { plugin: 'coding-standards', tier: 'user' },
    parentModel: 'opus',
    background: false,
    fork: false,
  } as never)
  await $.tool.call({ tool: 'Edit', file_path: '/x/foo.go', old_string: 'a', new_string: 'b', agentId: 'agent-1' } as never)
  await $.tool.call({ tool: 'Edit', file_path: '/x/bar.go', old_string: 'a', new_string: 'b', agentId: 'agent-1' } as never)

  const ui = await $.ui.mount({ ...band(), surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: 'implementer · Implement PX-4 M2 · 2 tools · Edit bar.go' })).toBeDefined()
  await ui.unmount()

  await $.turn.complete({ agentId: 'agent-1', answer: 'done', durationMs: 1, isAborted: false, turnId: 't', reason: 'end_turn' } as never)
  const after = await $.ui.mount({ ...band(), surface: 'terminal' })
  expect(await after.find({ type: 'Text', text: /implementer/ })).toBeUndefined()
  await after.unmount()
})

test('the pane lists rows and reasons', async ($, on) => {
  engine(on)
  await $.tool.call({ tool: TOOL, ...SNAPSHOT })
  const ui = await $.ui.mount({
    plugin: PLUGIN,
    surface: 'terminal',
    component: 'Pane',
    requestId: PANE,
    viewport: { columns: 120, rows: 40 },
    props: {
      title: 'Work queue',
      isFocused: true,
      bodyColumns: 80,
      placement: 'inline',
      scroll: { offset: 0, bodyRows: 30 },
      view: {},
    },
  })
  expect(await ui.find({ type: 'Text', text: 'PX-4 M1-M3 · Queue core' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'held: depends on PX-5' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: '✓ PX-4 M1 abc1234' })).toBeDefined()
  await ui.unmount()
})

test('the pane shows each row in flight with its step', async ($, on) => {
  engine(on)
  await $.tool.call({ tool: TOOL, ...TWO_ROWS })
  const ui = await $.ui.mount({
    plugin: PLUGIN,
    surface: 'terminal',
    component: 'Pane',
    requestId: PANE,
    viewport: { columns: 120, rows: 40 },
    props: {
      title: 'Work queue',
      isFocused: true,
      bodyColumns: 80,
      placement: 'inline',
      scroll: { offset: 0, bodyRows: 30 },
      view: {},
    },
  })
  expect(await ui.find({ type: 'Text', text: 'PX-4 M1-M2 · reviewing' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'PX-6 M1 · integrating' })).toBeDefined()
  await ui.unmount()
})

// What a host reads back from storage has been through JSON, and another version may have written it.
test('a stored run reads back as it was reported, and anything else reads as absent', async () => {
  const { restore } = workQueueProgress
  const reported = parseRun(TWO_ROWS, 5) as Run
  expect(restore(JSON.parse(JSON.stringify(reported)))).toEqual(reported)
  expect(restore({ rows: [{ id: 'a', title: null, milestones: [] }], updatedAt: 5 })?.rows.length).toBe(1)

  const milestone = { id: 'm', status: 'DONE' }
  const row = { id: 'a', milestones: [milestone] }
  const unreadable: [string, unknown][] = [
    ['not an object', 'junk'],
    ['null', null],
    ['no report time', { rows: [row] }],
    ['a report time that is not a number', { rows: [row], updatedAt: '5' }],
    ['no rows', { updatedAt: 5 }],
    ['an unknown status', { rows: [{ id: 'a', milestones: [{ id: 'm', status: 'LATER' }] }], updatedAt: 5 }],
    ['an unknown step', { rows: [row], current: { step: 'napping' }, updatedAt: 5 }],
    ['a title that is not text', { rows: [{ ...row, title: {} }], updatedAt: 5 }],
    ['a hold that is not text', { rows: [{ ...row, held: 1 }], updatedAt: 5 }],
    ['a block that is not text', { rows: [{ ...row, blocked: [] }], updatedAt: 5 }],
    ['a row step on no milestone name', { rows: [{ ...row, current: { step: 'fixing', milestone: 3 } }], updatedAt: 5 }],
    ['a run step on no milestone name', { rows: [row], current: { step: 'fixing', milestone: 3 }, updatedAt: 5 }],
    ['a milestone title that is not text', { rows: [{ id: 'a', milestones: [{ ...milestone, title: 2 }] }], updatedAt: 5 }],
    ['a commit that is not text', { rows: [{ id: 'a', milestones: [{ ...milestone, commit: {} }] }], updatedAt: 5 }],
  ]
  for (const [name, value] of unreadable) {
    expect({ name, restored: restore(value) }).toEqual({ name, restored: undefined })
  }
})

test('a new run starts with the first report, or with one going again after the last ended', async () => {
  const going = run({ current: { step: 'fixing' } })
  const ended = run({ current: { step: 'finished' } })
  const starts = (last: Run | undefined, next: Run) => startsNewRun(workQueueProgress, last, next)

  expect(starts(undefined, going)).toBe(true)
  expect(starts(going, going)).toBe(false)
  expect(starts(going, ended)).toBe(false)
  expect(starts(ended, ended)).toBe(false)
  expect(starts(ended, going)).toBe(true)
})
