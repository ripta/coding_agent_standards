import type { On, RenderElement } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

import type { Sweep } from '../types'
import { bugSweepProgress } from '../hooks/run-progress/bug-sweep'
import { startsNewRun } from '../hooks/run-progress/kind'
import { parseSweep, sweepBand, sweepHeadline, SWEEP_PANE } from '../hooks/bug-sweep-progress'

const PLUGIN = 'coding-standards'
const TOOL = `mcp__${PLUGIN}__bug_sweep_status`
const QUEUE_TOOL = `mcp__${PLUGIN}__work_queue_status`
const LANDING_TOOL = `mcp__${PLUGIN}__land_branch_status`
const SURFACES = ['terminal', 'desktop'] as const

const REPORT = {
  bugs: [
    { id: 'parser-crash', status: 'fixed', commit: 'Fix the parser crash on empty input' },
    { id: 'slow-index', status: 'needs-design' },
    { id: 'flaky-watch', status: 'in-progress' },
    { id: 'stale-cache', status: 'pending' },
  ],
  current: { bug: 'flaky-watch', step: 'fixing' },
  known_red: 2,
}

function band(bodyColumns = 100, maxRows = 9) {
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

// The engine beneath the plugin: its own band, a clock, and the calls a slash command makes.
function engine(on: On) {
  on('ui.render', { plugin: PLUGIN }, ($, e) => {
    const { Text } = $.ui.resolve(e)
    return h(Text, { key: 'engine-band' }, 'engine band') as RenderElement
  })
  on('ui.close', () => ({ value: undefined }) as never)
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('tool.call', () => ({ result: 'ok' }))
  on('agent.spawn', () => ({ model: 'sonnet', agentId: 'agent-1' }))
  mock.clock(on)
}

function sweep(over: Partial<Sweep> = {}): Sweep {
  return { bugs: [], knownRed: 0, updatedAt: 0, ...over }
}

const SPAWN = {
  tool_use_id: 'tu-1',
  prompt: 'Triage flaky-watch',
  description: 'Triage flaky-watch',
  subagentType: 'general-purpose',
  provider: { plugin: 'coding-standards', tier: 'user' },
  parentModel: 'opus',
  background: false,
  fork: false,
}

test('the headline names the step and counts what each bug came to', async () => {
  const s = parseSweep(REPORT, 0) as Sweep
  expect(sweepHeadline(s)).toBe('flaky-watch fixing · 2/4 done · 1 fixed · 1 for you · 2 known red')

  const ended = sweep({
    bugs: [
      { id: 'a', status: 'closed' },
      { id: 'b', status: 'rolled-back' },
      { id: 'c', status: 'blocked' },
      { id: 'd', status: 'by-design-candidate' },
      { id: 'e', status: 'inconclusive' },
      { id: 'f', status: 'purpose-unknown' },
      { id: 'g', status: 'unreachable' },
      { id: 'h', status: 'harm-unknown' },
    ],
    current: { bug: 'c', step: 'stopped' },
  })
  expect(sweepHeadline(ended)).toBe('stopped · 8/8 done · 1 closed · 5 for you · 1 rolled back · 1 blocked')
})

test('the band keeps the bug being worked in view, else the next one to work', async () => {
  const bugs = [
    { id: 'a', status: 'fixed' as const },
    { id: 'b', status: 'pending' as const },
    { id: 'c', status: 'pending' as const },
  ]
  expect(sweepBand(sweep({ bugs })).focus).toBe(1)
  expect(sweepBand(sweep({ bugs, current: { bug: 'c', step: 'triaging' } })).focus).toBe(2)
})

test('a report draws the band, each status with a glyph of its own', async ($, on) => {
  engine(on)
  const ran = await $.tool.call({ tool: TOOL, ...REPORT })
  expect(ran.deny).toBeUndefined()

  for (const surface of SURFACES) {
    const ui = await $.ui.mount({ ...band(), surface })
    expect(await ui.find({ type: 'Text', text: 'engine band' })).toBeUndefined()
    expect(await ui.find({ type: 'Text', text: ' bug-sweep ' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: '✓parser-crash' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: '◆slow-index' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: '●flaky-watch' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: '○stale-cache' })).toBeDefined()
    await ui.unmount()
  }
})

test('every outcome a triage can end on is accepted, with a glyph no other status uses', async () => {
  const statuses = [
    'pending', 'in-progress', 'fixed', 'closed', 'already-closed', 'needs-design', 'by-design-candidate',
    'purpose-unknown', 'unreachable', 'harm-unknown', 'inconclusive', 'rolled-back', 'blocked',
  ]
  const s = parseSweep({ bugs: statuses.map(status => ({ id: status, status })) }, 0)
  expect(typeof s).toBe('object')
  expect(new Set(sweepBand(s as Sweep).chips.map(c => c.glyph)).size).toBe(statuses.length)
})

test('a bad report is refused', async ($, on) => {
  engine(on)
  const refused = async (input: Record<string, unknown>) => {
    const ran = await $.tool.call({ tool: TOOL, ...input } as never)
    return typeof ran.deny === 'string' || ran.isError === true
  }
  expect(await refused({ bugs: [{ id: 'a', status: 'NOPE' }] })).toBe(true)
  expect(await refused({ bugs: [], current: { step: 'napping' } })).toBe(true)
  expect(await refused({ bugs: [], known_red: -1 })).toBe(true)
  expect(await refused({ current: { step: 'triaging' } })).toBe(true)
  expect(await refused({ bugs: [], agentId: 'agent-1' })).toBe(true)
})

test('three runs stack three bands, and the first still going carries the subagent', async ($, on) => {
  engine(on)
  await $.tool.call({
    tool: QUEUE_TOOL,
    rows: [{ id: 'PX-4 M1', milestones: [{ id: 'PX-4 M1', status: 'DONE' }] }],
    current: { step: 'finished' },
  })
  await $.tool.call({ tool: LANDING_TOOL, batches: [{ name: 'docs', status: 'merged' }], current: { step: 'finished' } })
  await $.tool.call({ tool: TOOL, ...REPORT })
  await $.agent.spawn(SPAWN as never)
  await $.tool.call({ tool: 'Read', file_path: '/x/watch.go', agentId: 'agent-1' } as never)

  const ui = await $.ui.mount({ ...band(), surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: ' work-queue ' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: ' land-branch ' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: ' bug-sweep ' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /general-purpose · Triage flaky-watch · 1 tools · Read watch\.go/ }))
    .toBeDefined()
  await ui.unmount()
})

// The subagents are shared by every run. Clearing one run must not take them from a run still shown.
test('clearing one run keeps the subagents while another run is shown', async ($, on) => {
  engine(on)
  await $.tool.call({ tool: LANDING_TOOL, batches: [{ name: 'docs', status: 'open' }], current: { step: 'waiting' } })
  await $.tool.call({ tool: TOOL, ...REPORT })
  await $.agent.spawn(SPAWN as never)

  await $.command.run({ command: 'sweep', args: 'clear' } as never)
  const kept = await $.ui.mount({ ...band(), surface: 'terminal' })
  expect(await kept.find({ type: 'Text', text: ' bug-sweep ' })).toBeUndefined()
  expect(await kept.find({ type: 'Text', text: /Triage flaky-watch/ })).toBeDefined()
  await kept.unmount()

  await $.command.run({ command: 'landing', args: 'clear' } as never)
  await $.tool.call({ tool: TOOL, ...REPORT })
  const cleared = await $.ui.mount({ ...band(), surface: 'terminal' })
  expect(await cleared.find({ type: 'Text', text: /Triage flaky-watch/ })).toBeUndefined()
  await cleared.unmount()
})

test('the pane lists each bug with its outcome, its commit, and its note', async ($, on) => {
  engine(on)
  await $.tool.call({
    tool: TOOL,
    ...REPORT,
    bugs: [...REPORT.bugs, { id: 'odd-exit', status: 'rolled-back', commit: 'bug-sweep: odd-exit', note: 'broke cli tests' }],
  })
  const ui = await $.ui.mount({
    plugin: PLUGIN,
    surface: 'terminal',
    component: 'Pane',
    requestId: SWEEP_PANE,
    viewport: { columns: 120, rows: 40 },
    props: {
      title: 'Bug sweep',
      isFocused: true,
      bodyColumns: 80,
      placement: 'inline',
      scroll: { offset: 0, bodyRows: 30 },
      view: {},
    },
  })
  expect(await ui.find({ type: 'Text', text: '✓ parser-crash · fixed' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'Fix the parser crash on empty input' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: '↺ odd-exit · rolled-back' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'broke cli tests' })).toBeDefined()
  await ui.unmount()
})

// The names come from the list of kinds, not from literals, so the validator cannot list them. This
// proves the session registers every kind's tool and command.
test('the session registers every kind\'s status tool and pane command', async ($, on) => {
  const tools: string[] = []
  const commands: string[] = []
  on('tool.register', (_, e) => {
    tools.push(e.name)
    return { value: undefined } as never
  })
  on('command.register', (_, e) => {
    commands.push(e.name)
    return { value: { command: e.name } } as never
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as never)
  expect(tools).toEqual(['work_queue_status', 'land_branch_status', 'bug_sweep_status', 'task_status'])
  expect(commands).toEqual(['queue', 'landing', 'sweep', 'progress'])
})

// What a host reads back from storage has been through JSON, and another version may have written it.
test('a stored sweep reads back as it was reported, and anything else reads as absent', async () => {
  const { restore } = bugSweepProgress
  const reported = parseSweep(REPORT, 5) as Sweep
  expect(restore(JSON.parse(JSON.stringify(reported)))).toEqual(reported)

  const bug = { id: 'parser-crash', status: 'fixed' }
  const stored = { bugs: [bug], knownRed: 0, updatedAt: 5 }
  const unreadable: [string, unknown][] = [
    ['not an object', 7],
    ['no report time', { bugs: [bug], knownRed: 0 }],
    ['no known-red count', { bugs: [bug], updatedAt: 5 }],
    ['a known-red count below zero', { ...stored, knownRed: -1 }],
    ['an unknown status', { ...stored, bugs: [{ id: 'a', status: 'shrugged' }] }],
    ['a step on no bug name', { ...stored, current: { step: 'fixing', bug: 3 } }],
  ]
  for (const [name, value] of unreadable) {
    expect({ name, restored: restore(value) }).toEqual({ name, restored: undefined })
  }
})

test('a sweep that stopped is followed by a new run, not by more of the same', async () => {
  const stopped = sweep({ current: { step: 'stopped' } })
  expect(startsNewRun(bugSweepProgress, stopped, sweep({ current: { step: 'baseline' } }))).toBe(true)
  expect(startsNewRun(bugSweepProgress, stopped, stopped)).toBe(false)
})
