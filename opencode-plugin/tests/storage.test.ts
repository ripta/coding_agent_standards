import { afterAll, afterEach, expect, setSystemTime, test } from 'bun:test'

import { LANDING, QUEUE, SWEEP, landingReport, queueReport, runFiles, shell, sweepReport } from './fixtures'
import { createHost, settle } from './host'
import type { Instance } from './host'

const files = runFiles()
afterAll(files.remove)
afterEach(() => {
  setSystemTime()
})

const runsOf = async (opencode: Instance, sessionID: string) =>
  ((await opencode.rpc('runs', { sessionID })) as { runs: Record<string, any> }).runs

// Each step is a report at its own time, beside the first-report time it should leave.
const TIMES: [string, string, [Record<string, unknown>, number][]][] = [
  ['work-queue', QUEUE, [
    [queueReport('implementing'), 1000],
    [queueReport('reviewing'), 1000],
    [queueReport('finished'), 1000],
    [queueReport('finished'), 1000],
    [queueReport('implementing'), 5000],
  ]],
  ['bug-sweep', SWEEP, [
    [sweepReport('fixing'), 1000],
    [sweepReport('stopped'), 1000],
    [sweepReport('baseline'), 3000],
  ]],
  ['land-branch', LANDING, [
    [landingReport('opening'), 1000],
    [landingReport('stopped'), 1000],
    [landingReport('opening'), 3000],
  ]],
]

for (const [name, tool, steps] of TIMES) {
  test(`a ${name} run is timed from its first report, and anew once it has ended`, async () => {
    const host = createHost()
    const opencode = await host.instance()
    const root = host.session('root')

    for (const [i, [report, startedAt]] of steps.entries()) {
      setSystemTime(new Date(1000 * (i + 1)))
      await opencode.call(root, tool, report)
      const entry = (await runsOf(opencode, root))[name]
      expect({ i, startedAt: entry.startedAt }).toEqual({ i, startedAt })
      expect(entry.state.updatedAt).toBe(1000 * (i + 1))
    }
  })
}

test('a landing followed from its run file is timed from then, and anew on another run file', async () => {
  const host = createHost()
  const opencode = await host.instance(files.dir)
  const root = host.session('root')
  const first = files.write('first.json', 'open')
  const startedAt = async () => (await runsOf(opencode, root))['land-branch'].startedAt

  setSystemTime(new Date(1000))
  await opencode.call(root, 'shell', shell(first))
  expect(await startedAt()).toBe(1000)

  setSystemTime(new Date(2000))
  files.write('first.json', 'merged')
  await opencode.call(root, LANDING, { run_file: first, current: { step: 'waiting' } })
  expect(await startedAt()).toBe(1000)

  setSystemTime(new Date(3000))
  await opencode.call(root, 'shell', shell(files.write('second.json', 'open')))
  expect(await startedAt()).toBe(3000)
})

const UNREADABLE: [string, unknown][] = [
  ['junk', 'junk'],
  ['another version', { version: 2, startedAt: 1, state: { bugs: [], knownRed: 0, updatedAt: 1 } }],
  ['no first-report time', { version: 1, state: { bugs: [], knownRed: 0, updatedAt: 1 } }],
  ['a state that does not restore', { version: 1, startedAt: 1, state: { bugs: 'none', updatedAt: 1 } }],
]

for (const [what, value] of UNREADABLE) {
  test(`a stored entry holding ${what} counts as absent, and the next report replaces it`, async () => {
    const host = createHost()
    const opencode = await host.instance()
    const root = host.session('root')
    host.store.set(`run/${root}/bug-sweep`, value)
    expect(await runsOf(opencode, root)).toEqual({})

    setSystemTime(new Date(9000))
    await opencode.call(root, SWEEP, sweepReport('fixing'))
    expect((await runsOf(opencode, root))['bug-sweep']).toMatchObject({ version: 1, startedAt: 9000 })
  })
}

test('the runs method returns each readable run of one session, and dismiss removes one', async () => {
  const host = createHost()
  const opencode = await host.instance()
  expect(host.emitted).toEqual([{ name: 'reloaded', data: {} }])
  const root = host.session('root')
  const other = host.session('other')
  await opencode.call(root, QUEUE, queueReport('implementing'))
  await opencode.call(root, SWEEP, sweepReport('fixing'))
  await opencode.call(other, SWEEP, sweepReport('fixing'))
  expect(Object.keys(await runsOf(opencode, root))).toEqual(['work-queue', 'bug-sweep'])

  host.emitted.length = 0
  expect(await opencode.rpc('dismiss', { sessionID: root, kind: 'work-queue' })).toEqual({})
  expect(Object.keys(await runsOf(opencode, root))).toEqual(['bug-sweep'])
  expect(host.emitted).toEqual([{ name: 'changed', data: { sessionID: root } }])
})

test('a dismissal that cannot remove the run, or names no kind, rejects', async () => {
  const host = createHost()
  const opencode = await host.instance()
  const root = host.session('root')
  await opencode.call(root, SWEEP, sweepReport('fixing'))
  host.fail('storage.remove')

  await expect(opencode.rpc('dismiss', { sessionID: root, kind: 'bug-sweep' })).rejects.toThrow('storage.remove failed')
  await expect(opencode.rpc('dismiss', { sessionID: root, kind: 'tasks' })).rejects.toThrow('unknown run kind tasks')
  expect(host.store.size).toBe(1)
})

test('a deleted session loses its runs, and a failed removal does not end the watch', async () => {
  const host = createHost()
  const opencode = await host.instance()
  const ids = ['first', 'second', 'kept'].map(name => host.session(name)) as [string, string, string]
  for (const id of ids) {
    await opencode.call(id, QUEUE, queueReport('implementing'))
    await opencode.call(id, SWEEP, sweepReport('fixing'))
  }
  const [first, second, kept] = ids
  host.fail('storage.remove', `run/${first}/work-queue`)

  await host.remove(first)
  await host.remove(second)
  await settle()
  expect([...host.store.keys()].sort()).toEqual(
    [`run/${first}/work-queue`, `run/${kept}/bug-sweep`, `run/${kept}/work-queue`].sort(),
  )
})

test('loading the plugin removes the runs of sessions that are gone, and no others', async () => {
  const host = createHost()
  host.pageSize = 2
  const live = host.session('live')
  const unsure = host.session('unsure')
  const entry = { version: 1, startedAt: 1, state: { bugs: [], knownRed: 0, updatedAt: 1 } }
  for (const key of [
    'run/gone_a/bug-sweep', 'run/gone_a/work-queue', `run/${live}/bug-sweep`, `run/${unsure}/bug-sweep`,
    'run/gone_b/bug-sweep', 'run/gone_b/a-later-kind', 'other/key',
  ]) {
    host.store.set(key, entry)
  }
  host.fail('session.get', unsure)

  await host.instance()
  await settle()
  expect([...host.store.keys()].sort()).toEqual(['other/key', `run/${live}/bug-sweep`, `run/${unsure}/bug-sweep`].sort())
})

test('a failed sweep or event does not stop the plugin from loading', async () => {
  const host = createHost()
  host.fail('storage.scan')
  host.fail('rpc.emit')
  const opencode = await host.instance()
  await settle()
  expect(opencode.tools.size).toBe(3)
})
