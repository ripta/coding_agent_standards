import { afterAll, describe, expect, test } from 'bun:test'
import { relative } from 'node:path'

import { LANDING, runFiles, shell } from './fixtures'
import { createHost } from './host'

const files = runFiles()
afterAll(files.remove)

const statusOf = (entry: unknown) => (entry as any)?.state.batches[0].status
const stepOf = (entry: unknown) => (entry as any)?.state.current?.step

async function following(name: string) {
  const host = createHost()
  const opencode = await host.instance(files.dir)
  const root = host.session('root')
  const path = files.write(name, 'open')
  await opencode.call(root, LANDING, { run_file: path, current: { step: 'waiting' } })
  return { host, opencode, root, path, key: `run/${root}/land-branch` }
}

test('a change to the run file reaches the state on any later tool call, with no status call', async () => {
  const { host, opencode, root, key } = await following('change.json')
  files.write('change.json', 'merged')
  host.emitted.length = 0

  expect(await opencode.call(root, 'read', { filePath: '/elsewhere' })).toEqual({ content: 'ran' })
  expect(statusOf(host.store.get(key))).toBe('merged')
  expect(stepOf(host.store.get(key))).toBe('waiting')
  expect(host.emitted).toEqual([{ name: 'changed', data: { sessionID: root } }])
})

test('a subagent call refreshes the run file of the root session, however deep it is', async () => {
  const { host, opencode, root, key } = await following('nested.json')
  const child = host.session('child', { parent: root })
  const grandchild = host.session('grandchild', { parent: child })

  for (const [id, status] of [[child, 'merged'], [grandchild, 'stopped']] as const) {
    files.write('nested.json', status)
    await opencode.call(id, 'shell', { command: 'ls' })
    expect(statusOf(host.store.get(key))).toBe(status)
  }
  expect(host.store.size).toBe(1)
})

test('a land_batch.py call starts following the run file it names, with no report first', async () => {
  const host = createHost()
  const opencode = await host.instance(files.dir)
  const root = host.session('root')
  const path = files.write('resumed.json', 'open')

  await opencode.call(root, 'shell', shell(path))
  expect(statusOf(host.store.get(`run/${root}/land-branch`))).toBe('open')
})

test('a relative run file is read from the location directory', async () => {
  const host = createHost()
  const opencode = await host.instance(files.dir)
  const root = host.session('root')
  const path = files.write('relative.json', 'open')

  await opencode.call(root, 'shell', shell(relative(files.dir, path)))
  expect(host.store.get(`run/${root}/land-branch`)).toMatchObject({ state: { runFile: 'relative.json' } })
})

describe('a failure in the after-tool hook', () => {
  const RESULT = { content: 'the output' }

  for (const op of ['session.get', 'storage.get', 'storage.set', 'rpc.emit'] as const) {
    test(`in ${op} leaves the tool its result`, async () => {
      const { host, opencode, root, path } = await following(`fail-${op}.json`)
      files.write(`fail-${op}.json`, 'merged')
      host.fail(op)

      expect(await opencode.call(root, 'shell', shell(path), RESULT)).toEqual(RESULT)
    })
  }

  test('from odd input or a missing run file leaves the tool its result', async () => {
    const { host, opencode, root, key } = await following('gone.json')
    const before = structuredClone(host.store.get(key))

    for (const input of [null, 'text', shell(`${files.dir}/no-such-file.json`)]) {
      expect(await opencode.call(root, 'shell', input, RESULT)).toEqual(RESULT)
    }
    expect(host.store.get(key)).toEqual(before)
  })
})

test('a status call does not refresh the run file', async () => {
  const { host, opencode, root, key } = await following('own.json')
  files.write('own.json', 'merged')

  await opencode.call(root, 'work_queue_status', { rows: [] })
  expect(statusOf(host.store.get(key))).toBe('open')
})

test('a report keeps the batches it last read once its run file is gone', async () => {
  const { host, opencode, root, path, key } = await following('last.json')

  files.delete(path)

  expect(await opencode.call(root, LANDING, { run_file: path, current: { step: 'finished' } })).toEqual({
    content: 'Recorded 1 batches.',
  })
  expect(stepOf(host.store.get(key))).toBe('finished')
})
