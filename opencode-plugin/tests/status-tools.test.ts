import { describe, expect, test } from 'bun:test'

import { PROGRESS_KINDS } from '../run-progress/index'
import { LANDING, QUEUE, SWEEP, landingReport, queueReport, sweepReport } from './fixtures'
import { COPIES, createHost } from './host'

const TOOLS = [
  { tool: QUEUE, name: 'work-queue', report: queueReport('implementing'), recorded: 'Recorded 1 milestones in 1 rows.', subject: '/work-queue run' },
  { tool: LANDING, name: 'land-branch', report: landingReport('waiting'), recorded: 'Recorded 1 batches.', subject: '/land-branch run' },
  { tool: SWEEP, name: 'bug-sweep', report: sweepReport('fixing'), recorded: 'Recorded 1 bugs.', subject: '/bug-sweep run' },
]

test('each instance in these tests is its own evaluation of the plugin', () => {
  expect(COPIES[0]).not.toBe(COPIES[1])
})

test('the three tools are direct tools with the shared schemas and descriptions', async () => {
  const { tools } = await createHost().instance()
  expect([...tools.keys()]).toEqual([QUEUE, LANDING, SWEEP])

  for (const kind of PROGRESS_KINDS) {
    const tool = tools.get(kind.tool)
    expect(tool.options).toEqual({ codemode: false })
    expect(tool.description).toBe(kind.toolDescription)
    expect(tool.input).toEqual(kind.inputSchema)
  }
})

describe.each(TOOLS)('$tool', ({ tool, name, report, recorded, subject }) => {
  test('records a report from a root session and from a fork of one', async () => {
    const host = createHost()
    const opencode = await host.instance()
    const root = host.session('root')
    const fork = host.session('fork', { fork: root })

    for (const id of [root, fork]) {
      expect(await opencode.call(id, tool, report)).toEqual({ content: recorded })
      expect(host.store.get(`run/${id}/${name}`)).toMatchObject({ version: 1 })
      expect(host.emitted).toContainEqual({ name: 'changed', data: { sessionID: id } })
    }
  })

  test('denies a session that has a parent, at any depth', async () => {
    const host = createHost()
    const opencode = await host.instance()
    const root = host.session('root')
    const child = host.session('child', { parent: root })
    const grandchild = host.session('grandchild', { parent: child })

    for (const id of [child, grandchild]) {
      expect(await opencode.call(id, tool, report)).toEqual({ error: `Only the main session reports the ${subject}.` })
    }
    expect(host.store.size).toBe(0)
  })

  test('refuses a bad report and keeps the stored run', async () => {
    const host = createHost()
    const opencode = await host.instance()
    const root = host.session('root')
    await opencode.call(root, tool, report)
    const before = structuredClone(host.store.get(`run/${root}/${name}`))

    const bad = await opencode.call(root, tool, { ...report, current: { step: 'napping' } })
    expect(bad.error).toStartWith(`${tool}: current.step must be one of `)
    expect(host.store.get(`run/${root}/${name}`)).toEqual(before)
  })

  test('tells the model to carry on when the session or the store cannot be read', async () => {
    const host = createHost()
    const opencode = await host.instance()
    const root = host.session('root')

    for (const [op, what] of [
      ['session.get', 'cannot look up this session'],
      ['storage.get', 'cannot read the stored run'],
      ['storage.set', 'cannot store the run'],
    ] as const) {
      const restore = host.fail(op)
      expect(await opencode.call(root, tool, report)).toEqual({
        error: `${tool}: ${what}, so nothing was recorded. This affects only the progress display. Carry on without it.`,
      })
      restore()
    }
    expect(host.store.size).toBe(0)
  })
})

// The parsers copy free text as it comes, and nothing here stands in for OpenCode's schema check.
const milestone = { id: 'first', status: 'DONE' }
const row = { id: 'row', milestones: [milestone] }
const NOT_TEXT: [string, string, Record<string, unknown>][] = [
  ['title', QUEUE, { rows: [{ ...row, title: 5 }] }],
  ['held', QUEUE, { rows: [{ ...row, held: 5 }] }],
  ['blocked', QUEUE, { rows: [{ ...row, blocked: 5 }] }],
  ['title', QUEUE, { rows: [{ id: 'row', milestones: [{ ...milestone, title: 5 }] }] }],
  ['commit', QUEUE, { rows: [{ id: 'row', milestones: [{ ...milestone, commit: 5 }] }] }],
  ['current.milestone', QUEUE, { rows: [row], current: { step: 'fixing', milestone: 5 } }],
  ['current.milestone', QUEUE, { rows: [{ ...row, current: { step: 'fixing', milestone: 5 } }] }],
  ['current.batch', LANDING, { batches: [], current: { step: 'fixing', batch: 5 } }],
  ['current.bug', SWEEP, { bugs: [], current: { step: 'fixing', bug: 5 } }],
]

for (const [i, [field, tool, input]] of NOT_TEXT.entries()) {
  test(`a ${tool} report is refused when ${field} is not text (case ${i})`, async () => {
    const host = createHost()
    const opencode = await host.instance()
    const root = host.session('root')

    const called = await opencode.call(root, tool, input)
    expect(called.error).toBe(
      `${tool}: title, held, blocked, commit, current.milestone, current.batch, and current.bug must each be a string`,
    )
    expect(called.error).toContain(field)
    expect(host.store.size).toBe(0)
  })
}

test('a lost event does not undo a recorded report', async () => {
  const host = createHost()
  const opencode = await host.instance()
  const root = host.session('root')
  host.fail('rpc.emit')

  expect(await opencode.call(root, SWEEP, sweepReport('fixing'))).toEqual({ content: 'Recorded 1 bugs.' })
  expect(host.store.size).toBe(1)
})
