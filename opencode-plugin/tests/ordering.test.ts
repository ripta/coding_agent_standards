// Two instances over one store, as two locations load the plugin. One holds an operation while the
// other is given every chance to get ahead of it.
import { afterAll, expect, test } from 'bun:test'

import { LANDING, runFiles, shell } from './fixtures'
import { createHost, settle } from './host'

const files = runFiles()
afterAll(files.remove)

const stepOf = (entry: unknown) => (entry as any)?.state.current?.step

async function pair() {
  const host = createHost()
  const first = await host.instance(files.dir)
  const second = await host.instance(files.dir)
  const root = host.session('root')
  expect(first.plugin).not.toBe(second.plugin)
  return { host, first, second, root, key: `run/${root}/land-branch` }
}

for (const op of ['session.get', 'storage.set'] as const) {
  test(`the later of two reports stands when the earlier is held in ${op}`, async () => {
    const { host, first, second, root, key } = await pair()
    const held = host.hold(op, op === 'session.get' ? root : key)

    const older = first.call(root, LANDING, { batches: [], current: { step: 'opening' } })
    await held.reached
    const newer = second.call(root, LANDING, { batches: [], current: { step: 'waiting' } })
    await settle()
    held.release()
    await Promise.all([older, newer])

    expect(stepOf(host.store.get(key))).toBe('waiting')
  })
}

test('a refresh in progress never puts an old step over a newer report', async () => {
  const { host, first, second, root, key } = await pair()
  const path = files.write('newer.json', 'open')
  await first.call(root, LANDING, { run_file: path, current: { step: 'opening' } })
  files.write('newer.json', 'merged')
  const held = host.hold('storage.set', key)

  const refresh = first.call(root, 'shell', { command: 'ls' })
  await held.reached
  // This report names no run file, so nothing in it outlasts `settle`.
  const report = second.call(root, LANDING, { batches: [], current: { step: 'waiting' } })
  await settle()
  held.release()
  await Promise.all([refresh, report])

  expect(stepOf(host.store.get(key))).toBe('waiting')
})

test('a dismissal during a refresh leaves the run dismissed', async () => {
  const { host, first, second, root, key } = await pair()
  const path = files.write('dismissed.json', 'open')
  await first.call(root, LANDING, { run_file: path })
  files.write('dismissed.json', 'merged')
  const held = host.hold('storage.get', key)

  const refresh = first.call(root, 'shell', shell(path))
  await held.reached
  const dismissal = second.rpc('dismiss', { sessionID: root, kind: 'land-branch' })
  await settle()
  held.release()
  await Promise.all([refresh, dismissal])

  expect(host.store.has(key)).toBe(false)
})

// The refresh names the run file, so it would start following the run again had it gone ahead.
test('a refresh still looking up its root does not bring a dismissed run back', async () => {
  const { host, first, second, root, key } = await pair()
  const path = files.write('late.json', 'open')
  await first.call(root, LANDING, { run_file: path })
  const held = host.hold('session.get', root)

  const refresh = first.call(root, 'shell', shell(path))
  await held.reached
  await second.rpc('dismiss', { sessionID: root, kind: 'land-branch' })
  held.release()
  await refresh
  expect(host.store.has(key)).toBe(false)

  await first.call(root, LANDING, { run_file: path })
  expect(host.store.has(key)).toBe(true)
})

test('a deletion during a refresh leaves nothing behind', async () => {
  const { host, first, root, key } = await pair()
  const path = files.write('deleted.json', 'open')
  await first.call(root, LANDING, { run_file: path })
  files.write('deleted.json', 'merged')
  const held = host.hold('storage.get', key)

  const refresh = first.call(root, 'shell', shell(path))
  await held.reached
  const removal = host.remove(root)
  await settle()
  held.release()
  await Promise.all([refresh, removal])

  expect(host.store.size).toBe(0)
})
