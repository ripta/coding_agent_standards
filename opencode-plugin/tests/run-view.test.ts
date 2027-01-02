// The order of replies and the retries, with each call and each wait answered by hand.
import { expect, test } from 'bun:test'

import { createRunView, readRuns } from '../run-view'
import { entry, queueState, settle } from './tui-host'

const NOT_READY = { type: 'rpc.unavailable', message: 'loading' }
const reply = (step: string) => ({ runs: { 'work-queue': entry(queueState(step)) } })

function harness() {
  const calls: { sessionID: string; answer: (value: unknown) => void; fail: (error: unknown) => void }[] = []
  const waits: { ms: number; end: () => void }[] = []
  let changes = 0
  const view = createRunView({
    fetch: sessionID => new Promise((answer, fail) => calls.push({ sessionID, answer, fail })),
    wait: ms => new Promise(end => waits.push({ ms, end: () => end() })),
    onChange: () => void changes++,
  })
  const step = (sessionID = 'root') =>
    (view.runsOf(sessionID)['work-queue']?.state as { current: { step: string } } | undefined)?.current.step
  return { view, calls, waits, step, changes: () => changes }
}

const HERE = { directory: '/work' }

test('an older reply that arrives last changes nothing', async () => {
  const h = harness()
  h.view.watch('root', HERE)
  void h.view.refresh('root')
  h.calls[1]!.answer(reply('reviewing'))
  await settle()
  h.calls[0]!.answer(reply('implementing'))
  await settle()
  expect(h.step()).toBe('reviewing')
  expect(h.changes()).toBe(1)
})

test('an older failure that arrives last keeps the newer runs, and starts no retry', async () => {
  const h = harness()
  h.view.watch('root', HERE)
  void h.view.refresh('root')
  h.calls[1]!.answer(reply('reviewing'))
  await settle()
  h.calls[0]!.fail(NOT_READY)
  await settle()
  expect(h.step()).toBe('reviewing')
  expect(h.waits).toEqual([])
})

test('a server part that is not ready is asked again, with longer waits, eight times', async () => {
  const h = harness()
  h.view.watch('root', HERE)
  for (let i = 0; i < 9; i++) {
    h.calls[i]!.fail(NOT_READY)
    await settle()
    h.waits[i]?.end()
    await settle()
  }
  expect(h.waits.map(w => w.ms)).toEqual([250, 500, 1000, 2000, 4000, 4000, 4000, 4000])
  expect(h.calls.length).toBe(9)

  // The next event starts the chain again.
  void h.view.refresh('root')
  h.calls[9]!.fail(NOT_READY)
  await settle()
  expect(h.waits.at(-1)!.ms).toBe(250)
})

test('a retry that gets through shows the runs', async () => {
  const h = harness()
  h.view.watch('root', HERE)
  h.calls[0]!.fail(NOT_READY)
  await settle()
  h.waits[0]!.end()
  await settle()
  h.calls[1]!.answer(reply('fixing'))
  await settle()
  expect(h.step()).toBe('fixing')
})

test('any other failure is not retried', async () => {
  const h = harness()
  h.view.watch('root', HERE)
  h.calls[0]!.fail({ type: 'rpc.internal', message: 'boom' })
  await settle()
  expect(h.waits).toEqual([])
})

for (const [what, cancel] of [
  ['a newer call', (h: ReturnType<typeof harness>, _stop: () => void) => void h.view.refresh('root')],
  ['the last unwatch', (_h: ReturnType<typeof harness>, stop: () => void) => stop()],
  ['disposal', (h: ReturnType<typeof harness>, _stop: () => void) => h.view.dispose()],
] as const) {
  test(`${what} ends a retry chain`, async () => {
    const h = harness()
    const stop = h.view.watch('root', HERE)
    h.calls[0]!.fail(NOT_READY)
    await settle()
    cancel(h, stop)
    const asked = h.calls.length
    h.waits[0]!.end()
    await settle()
    expect(h.calls.length).toBe(asked)
  })
}

test('watchers of one session share its runs until the last leaves', async () => {
  const h = harness()
  const band = h.view.watch('root', HERE)
  const panel = h.view.watch('root', HERE)
  expect(h.calls.length).toBe(1)
  h.calls[0]!.answer(reply('implementing'))
  await settle()

  band()
  expect(h.step()).toBe('implementing')
  panel()
  expect(h.step()).toBeUndefined()
  await h.view.refresh('root')
  expect(h.calls.length).toBe(1)
})

test('a session that moved is asked again at its new location', async () => {
  const h = harness()
  h.view.watch('root', HERE)
  h.view.watch('root', { directory: '/elsewhere' })
  expect(h.calls.length).toBe(2)
})

test('a reply of another shape holds no runs', () => {
  for (const value of [undefined, null, 7, 'x', {}, { runs: 7 }, { runs: null }]) {
    expect(readRuns(value)).toEqual({})
  }
  expect(Object.keys(readRuns({ runs: { unknown: entry({}), ...reply('implementing').runs } }))).toEqual(['work-queue'])
})
