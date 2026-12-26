import type { On, RenderElement } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'

import type { TaskList } from '../types'
import { parseTasks, taskBand, taskHeadline, TASK_PANE } from '../hooks/task-progress'

const PLUGIN = 'coding-standards'
const TOOL = `mcp__${PLUGIN}__task_status`
const QUEUE_TOOL = `mcp__${PLUGIN}__work_queue_status`
const SURFACES = ['terminal', 'desktop'] as const

const REPORT = {
  tasks: [
    { id: 'typo-fix', status: 'done', commit: 'Fix the typo in the help text' },
    { id: 'login-redirect', status: 'in-progress', title: 'Send a login back to the page it came from' },
    { id: 'flaky-test', status: 'pending' },
  ],
  current: { task: 'login-redirect', step: 'testing' },
}
const FINISHED = { tasks: [{ id: 'typo-fix', status: 'done' }, { id: 'old-flag', status: 'dropped' }] }
const QUEUE = {
  rows: [{ id: 'PX-4 M1', milestones: [{ id: 'PX-4 M1', status: 'IN PROGRESS' }] }],
  current: { step: 'implementing' },
}

const BAND = {
  plugin: PLUGIN,
  component: 'AbovePrompt',
  viewport: { columns: 100, rows: 40 },
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: true,
    maxRows: 9,
    bodyColumns: 100,
    scroll: { offset: 0, bodyRows: 9 },
    view: {},
  },
} as const

// The engine beneath the plugin: its own band, a clock, and the calls a prompt or command makes.
function engine(on: On) {
  on('ui.render', { plugin: PLUGIN }, ($, e) => {
    const { Text } = $.ui.resolve(e)
    return h(Text, { key: 'engine-band' }, 'engine band') as RenderElement
  })
  on('ui.close', () => ({ value: undefined }) as never)
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('tool.call', () => ({ result: 'ok' }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  return mock.clock(on)
}

function list(input: Record<string, unknown>): TaskList {
  const parsed = parseTasks(input, 0)
  if (typeof parsed === 'string') throw new Error(parsed)
  return parsed
}

test('the headline names the task and step, then counts what is done, dropped, and blocked', async () => {
  expect(taskHeadline(list(REPORT))).toBe('login-redirect testing · 1/3 done')
  expect(taskHeadline(list(FINISHED))).toBe('finished · 1/1 done · 1 dropped')

  const stuck = [{ id: 'a', status: 'done' }, { id: 'b', status: 'blocked' }]
  expect(taskHeadline(list({ tasks: stuck, current: { task: 'b', step: 'asking' } }))).toBe('1/2 done · 1 blocked')
})

test('the band keeps the task being worked in view, else the next one to do', async () => {
  expect(taskBand(list(REPORT)).focus).toBe(1)
  const tasks = [{ id: 'a', status: 'done' }, { id: 'b', status: 'pending' }]
  expect(taskBand(list({ tasks })).focus).toBe(1)
})

test('a report draws the band, each status with a glyph of its own', async ($, on) => {
  engine(on)
  const ran = await $.tool.call({ tool: TOOL, ...REPORT })
  expect(ran.deny).toBeUndefined()

  for (const surface of SURFACES) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect(await ui.find({ type: 'Text', text: ' tasks ' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: '✓typo-fix' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: '●login-redirect' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: '○flaky-test' })).toBeDefined()
    await ui.unmount()
  }
})

test('a bad report is refused', async ($, on) => {
  engine(on)
  const refused = async (input: Record<string, unknown>) => {
    const ran = await $.tool.call({ tool: TOOL, ...input } as never)
    return typeof ran.deny === 'string' || ran.isError === true
  }
  expect(await refused({})).toBe(true)
  expect(await refused({ tasks: [{ id: 'a', status: 'NOPE' }] })).toBe(true)
  expect(await refused({ tasks: [{ id: 'a', status: 'done' }, { id: 'a', status: 'pending' }] })).toBe(true)
  expect(await refused({ ...REPORT, current: { task: 'not-listed', step: 'fixing' } })).toBe(true)
  expect(await refused({ ...REPORT, agentId: 'agent-1' })).toBe(true)
})

async function isBandShown($: Engine): Promise<boolean> {
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  const found = await ui.find({ type: 'Text', text: ' tasks ' })
  await ui.unmount()
  return found !== undefined
}

test('the person\'s next prompt clears a finished list, and nothing else does', async ($, on) => {
  engine(on)
  const submit = (kind: string) =>
    $.prompt.submit({ text: 'next', wait: false, origin: { kind } } as never)

  await $.tool.call({ tool: TOOL, ...REPORT })
  await submit('composer')
  expect(await isBandShown($)).toBe(true)

  await $.tool.call({ tool: TOOL, tasks: [...FINISHED.tasks, { id: 'stuck', status: 'blocked' }] })
  await submit('composer')
  expect(await isBandShown($)).toBe(true)

  await $.tool.call({ tool: TOOL, ...FINISHED })
  await submit('task-notification')
  expect(await isBandShown($)).toBe(true)
  await submit('composer')
  expect(await isBandShown($)).toBe(false)
})

test('the band hides behind a run that is reporting, but not behind one that was cut short', async ($, on) => {
  const clock = engine(on)
  await $.tool.call({ tool: TOOL, ...REPORT })
  await clock.advance(1000)
  await $.tool.call({ tool: QUEUE_TOOL, ...QUEUE })
  expect(await isBandShown($)).toBe(false)

  await clock.advance(1000)
  await $.tool.call({ tool: TOOL, ...REPORT })
  expect(await isBandShown($)).toBe(true)

  await clock.advance(1000)
  await $.tool.call({ tool: QUEUE_TOOL, ...QUEUE, current: { step: 'finished' } })
  expect(await isBandShown($)).toBe(true)
})

test('the pane lists each task with its title and its commit', async ($, on) => {
  engine(on)
  await $.tool.call({ tool: TOOL, ...REPORT })
  const ui = await $.ui.mount({
    plugin: PLUGIN,
    surface: 'terminal',
    component: 'Pane',
    requestId: TASK_PANE,
    viewport: { columns: 120, rows: 40 },
    props: {
      title: 'Tasks',
      isFocused: true,
      bodyColumns: 80,
      placement: 'inline',
      scroll: { offset: 0, bodyRows: 30 },
      view: {},
    },
  })
  expect(await ui.find({ type: 'Text', text: '✓ typo-fix · done' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'Fix the typo in the help text' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'Send a login back to the page it came from' })).toBeDefined()
  await ui.unmount()
})
