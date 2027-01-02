// The TUI part through its real entry point, drawn by a headless renderer. A fake stands for
// OpenCode, so these cannot prove how OpenCode itself calls the plugin.
import { afterEach, expect, test } from 'bun:test'

import { COLORS, createTui, entry, landingState, queueState, sweepState } from './tui-host'
import type { Message, Tui } from './tui-host'

const CLEAR = 'coding-standards.progress.queue.clear'
const QUEUE_PANEL = 'coding-standards.progress.work-queue'

let open: Tui | undefined
afterEach(() => {
  open?.stop()
  open = undefined
})

function tui(options?: Parameters<typeof createTui>[0]): Tui {
  return (open = createTui(options))
}

// A root session with one run of each kind named, viewed.
async function attached(runs: Record<string, unknown>, options?: Parameters<typeof createTui>[0]) {
  const host = tui(options)
  host.session('root', { seen: true })
  host.stored.set('root', runs)
  await host.start()
  await host.show('root')
  return host
}

const queueRun = () => ({ 'work-queue': entry(queueState('implementing')) })

// An assistant message holding the given tool calls.
const message = (id: string, ...calls: [id: string, name: string, input: object, at: number, status?: string][]): Message => ({
  id,
  type: 'assistant',
  content: calls.map(([call, name, input, created, status = 'completed']) => ({
    type: 'tool',
    id: call,
    name,
    state: { status, input },
    time: { created },
  })),
})

// A child that went to work during the run, with its tool calls.
function child(host: Tui, id: string, ...messages: Message[]) {
  host.session(id, { parentID: 'root', agent: 'general', title: `${id} work` })
  host.history(id, messages)
}

test('a TUI that attaches mid-run draws the current state', async () => {
  const host = await attached(queueRun())
  expect(host.text()).toContain('work-queue')
  expect(host.text()).toContain('implementing · 0/1 done')
  expect(host.text()).toContain('●first')
  expect(host.calls[0]).toEqual({ method: 'runs', input: { sessionID: 'root' }, location: { directory: '/work' } })
})

test('a session with no run draws no band', async () => {
  const host = await attached({})
  expect(host.rows()).toEqual([])
})

test('a changed event draws the new state', async () => {
  const host = await attached(queueRun())
  host.stored.set('root', { 'work-queue': entry(queueState('reviewing')) })
  await host.changed('root')
  expect(host.text()).toContain('reviewing')
})

for (const type of ['rpc.coding-standards.progress.reloaded', 'server.connected']) {
  test(`${type} fetches again`, async () => {
    const host = await attached({})
    host.stored.set('root', queueRun())
    await host.emit({ type, data: {} })
    expect(host.text()).toContain('implementing')
  })
}

test('an event that cannot be read is ignored, and the next one still lands', async () => {
  const host = await attached(queueRun())
  host.stored.set('root', { 'work-queue': entry(queueState('reviewing')) })

  await host.emit({ type: 'rpc.coding-standards.progress.changed' })
  await host.emit({ type: 'rpc.coding-standards.progress.changed', data: { sessionID: 7 } })
  // The handler throws on this one, which must not end the listening.
  await host.emit({ type: 'session.tool.called' })
  expect(host.text()).toContain('implementing')

  await host.changed('root')
  expect(host.text()).toContain('reviewing')
})

test('an entry that cannot be read is absent, and the other kinds stand', async () => {
  const host = await attached({ 'work-queue': { version: 99 }, 'bug-sweep': entry(sweepState('triaging')) })
  expect(host.text()).not.toContain('work-queue')
  expect(host.text()).toContain('bug-sweep')
})

test('a rejected call leaves the session with no runs', async () => {
  const host = await attached(queueRun())
  host.faults.set('runs', { type: 'rpc.internal', message: 'boom' })
  await host.changed('root')
  expect(host.rows()).toEqual([])
})

test('the band, the panel, and clear work from a subagent of a subagent', async () => {
  const host = tui()
  host.session('root', { seen: false })
  host.session('middle', { parentID: 'root' })
  host.session('leaf', { parentID: 'middle', seen: true })
  host.stored.set('root', queueRun())
  await host.start()
  await host.show('leaf')
  expect(host.text()).toContain('implementing')

  await host.slash('queue')
  expect(host.panelName()).toBe(QUEUE_PANEL)
  expect(host.text()).toContain('● first')

  await host.slash('queue', 'clear')
  expect(host.panelName()).toBeUndefined()
  expect(host.stored.get('root')).toEqual({})
  expect(host.rows()).toEqual([])

  // Every call names the root and the root's location.
  expect(host.calls.map(c => c.method)).toContain('dismiss')
  for (const call of host.calls) {
    expect(call.input.sessionID).toBe('root')
    expect(call.location).toEqual({ directory: '/work' })
  }
})

test('no call is made until the root session is read', async () => {
  const host = tui()
  host.session('root')
  host.session('leaf', { parentID: 'root', seen: true })
  host.stored.set('root', queueRun())
  host.faults.set('session.sync', new Error('offline'))
  await host.start()
  await host.show('leaf')
  expect(host.calls).toEqual([])

  host.faults.clear()
  await host.emit({ type: 'server.connected', data: {} })
  expect(host.text()).toContain('implementing')
})

test('each kind has a slash command and a clear command in the palette', async () => {
  const host = await attached({})
  const commands = host.commands()
  expect(commands.filter(c => c.slash).map(c => [c.slash!.name, c.slash!.arguments])).toEqual(
    [['queue', true], ['landing', true], ['sweep', true]])
  expect(commands.filter(c => c.palette).map(c => c.id)).toEqual([
    'coding-standards.progress.queue', 'coding-standards.progress.queue.clear',
    'coding-standards.progress.landing', 'coding-standards.progress.landing.clear',
    'coding-standards.progress.sweep', 'coding-standards.progress.sweep.clear',
  ])
  expect(host.layers.map(layer => layer().mode)).toEqual(['global'])
})

const PANELS = [
  ['queue', 'work-queue', queueState('implementing'), ['implementing · 0/1 done', 'row', '● first']],
  ['landing', 'land-branch', landingState('waiting'), ['● docs #7 · open', 'lands after: core', 'waits on a check']],
  ['sweep', 'bug-sweep', sweepState('triaging'), ['○ crash · pending']],
] as const

for (const [command, name, state, shown] of PANELS) {
  test(`/${command} opens its panel, and /${command} clear dismisses the run`, async () => {
    const host = await attached({ [name]: entry(state) })
    await host.run(`coding-standards.progress.${command}`)
    for (const text of shown) expect(host.text()).toContain(text)
    expect(host.text()).toContain('esc closes')

    await host.slash(command, ' clear ')
    expect(host.panelName()).toBeUndefined()
    expect(host.stored.get('root')).toEqual({})
    expect(host.toasts.at(-1)!.variant).toBe('success')
  })
}

test('escape closes the panel', async () => {
  const host = await attached(queueRun())
  await host.slash('queue')
  await host.escape()
  expect(host.panelName()).toBeUndefined()
  expect(host.text()).toContain('implementing')
})

test('a command outside a session says why nothing opened', async () => {
  const host = tui()
  await host.start()
  await host.slash('queue')
  await host.slash('sweep', 'clear')
  expect(host.toasts).toEqual([
    { variant: 'warning', message: 'Open a session first. The work queue panel shows the run of the open session.' },
    { variant: 'warning', message: 'Open a session first. Clearing dismisses the run of the open session.' },
  ])
  expect(host.calls).toEqual([])
})

test('opening a run that never reported says so', async () => {
  const host = await attached({})
  await host.slash('landing')
  expect(host.panelName()).toBeUndefined()
  expect(host.toasts.at(-1)!.message).toBe('No /land-branch run has reported progress in this session.')
})

test('opening when the run cannot be read does not claim there is none', async () => {
  const host = await attached(queueRun())
  host.faults.set('runs', { type: 'rpc.internal', message: 'boom' })
  await host.slash('queue')
  expect(host.toasts.at(-1)).toEqual({ variant: 'error', message: 'The /work-queue run could not be read: boom' })
})

test('clear removes a stored entry that nothing draws', async () => {
  const host = await attached({ 'work-queue': { version: 99 } })
  await host.run(CLEAR)
  expect(host.stored.get('root')).toEqual({})
})

test('a clear the server rejects says the run was not dismissed, and keeps the band', async () => {
  const host = await attached(queueRun())
  host.faults.set('dismiss', { type: 'rpc.internal', message: 'storage failed' })
  await host.run(CLEAR)
  expect(host.toasts).toEqual([{ variant: 'error', message: 'The /work-queue run was not dismissed: storage failed' }])
  expect(host.text()).toContain('implementing')
})

test('the band colors its parts from the theme', async () => {
  const host = await attached({
    'work-queue': entry({
      rows: [{
        id: 'row',
        milestones: [
          { id: 'done', status: 'DONE' },
          { id: 'stuck', status: 'BLOCKED' },
          { id: 'later', status: 'QUEUED' },
          { id: 'now', status: 'IN PROGRESS' },
        ],
      }],
    }),
  })
  expect(host.colorOf('work-queue')).toBe(String(COLORS.info))
  expect(host.colorOf('✓done')).toBe(String(COLORS.success))
  expect(host.colorOf('✗stuck')).toBe(String(COLORS.error))
  expect(host.colorOf('○later')).toBe(String(COLORS.muted))
  expect(host.colorOf('●now')).toBe(String(COLORS.info))
})

// Three runs that could use nine rows between them: two rows in flight, and a running subagent.
const ALL_RUNS = () => ({
  'work-queue': entry({
    rows: ['first', 'second'].map(id => ({
      id,
      milestones: [{ id, status: 'IN PROGRESS' }],
      current: { milestone: id, step: 'implementing' },
    })),
  }),
  'land-branch': entry(landingState('waiting')),
  'bug-sweep': entry(sweepState('triaging')),
})

for (const [height, cap] of [[8, 2], [12, 3], [24, 6], [60, 8]] as const) {
  test(`three bands on ${height} rows take at most ${cap}`, async () => {
    const host = await attached(ALL_RUNS(), { height })
    child(host, 'reader')
    host.setRunning('reader')
    await host.emit({ type: 'server.connected', data: {} })
    expect(host.rows().length).toBe(cap)
    expect(host.text()).toContain('work-queue')
    expect(host.text()).toContain('land-branch')
  })
}

test('the band follows the terminal size, and cuts long lines rather than wrapping them', async () => {
  const ids = Array.from({ length: 30 }, (_, i) => `milestone-${i}`)
  const state = { ...queueState('implementing', ids), current: { milestone: 'one\nand more', step: 'implementing' } }
  const host = await attached({ 'work-queue': entry(state) }, { width: 80, height: 24 })
  expect(host.rows().length).toBe(2)

  await host.resize(30, 24)
  expect(host.rows().length).toBe(2)
  expect(host.rows()[1]).toContain('+')
  expect(Math.max(...host.rows().map(r => r.length))).toBeLessThanOrEqual(30)
})

test('a control character in a run never reaches the screen', async () => {
  const state = { bugs: [{ id: 'a\u001b[2Jb\nc', status: 'pending' }], knownRed: 0 }
  const host = await attached({ 'bug-sweep': entry(state) })
  expect(host.text()).toContain('○a [2Jb c')
})

test('only children started or sent back during the run are listed', async () => {
  const host = tui()
  host.session('root', { seen: true })
  host.session('before', { parentID: 'root', title: 'before', time: { created: 500, busy: 600 } })
  host.session('revived', { parentID: 'root', title: 'revived', time: { created: 500, busy: 1500 } })
  host.session('during', { parentID: 'root', title: 'during', time: { created: 1200 } })
  host.session('after', { parentID: 'root', title: 'after', time: { created: 5000 } })
  host.session('grandchild', { parentID: 'during', title: 'grandchild', time: { created: 1200 } })
  host.stored.set('root', {
    'work-queue': { version: 1, startedAt: 1000, state: { updatedAt: 3000, rows: [], current: { step: 'finished' } } },
  })
  await host.start()
  await host.show('root')
  await host.slash('queue')

  expect(host.text()).toContain('agent · revived')
  expect(host.text()).toContain('agent · during')
  for (const title of ['before', 'after', 'grandchild']) expect(host.text()).not.toContain(`agent · ${title}`)
})

test('the band names the latest running subagent with its count and last tool', async () => {
  const host = await attached(queueRun())
  child(host, 'reader', message('m1', ['c1', 'read', { path: '/a/b/notes.md' }, 2100]),
    message('m2', ['c2', 'shell', { command: 'make ci' }, 2200], ['c3', 'write', {}, 2300, 'streaming']))
  host.setRunning('reader')
  await host.emit({ type: 'server.connected', data: {} })

  expect(host.rows().at(-1)).toBe('↳ general · reader work · 2 tools · shell make ci')
  // The first page, the second, and the empty one that ends the history.
  expect(host.pages.map(p => [p.cursor, p.order, p.type])).toContainEqual([undefined, 'desc', 'assistant'])
  expect(host.pages.map(p => [p.cursor, p.order, p.type])).toContainEqual(['2', undefined, 'assistant'])
})

test('the count is left out until the whole history is read', async () => {
  const host = await attached(queueRun())
  let release = () => {}
  host.beforePage = (_id, page) => (page === 1 ? new Promise<void>(done => (release = done)) : Promise.resolve())
  child(host, 'reader', message('m1', ['c1', 'read', { path: 'one' }, 2100]),
    message('m2', ['c2', 'read', { path: 'two' }, 2200]))
  host.setRunning('reader')
  await host.emit({ type: 'server.connected', data: {} })
  expect(host.rows().at(-1)).toBe('↳ general · reader work · read two')

  // A call made while the history is being paged, which the pages will not hold.
  host.history('reader', [message('m1', ['c1', 'read', { path: 'one' }, 2100]),
    message('m2', ['c2', 'read', { path: 'two' }, 2200]), message('m3', ['c4', 'grep', { pattern: 'x' }, 2400])])
  await host.emit({
    type: 'session.tool.called',
    created: 2400,
    data: { sessionID: 'reader', assistantMessageID: 'm3', id: 'c4' },
  })
  expect(host.rows().at(-1)).toBe('↳ general · reader work · grep x')

  release()
  await host.flush()
  expect(host.rows().at(-1)).toBe('↳ general · reader work · 3 tools · grep x')
})

test('a history read that fails shows no count, and is read again on the next event', async () => {
  const host = await attached(queueRun())
  child(host, 'reader', message('m1', ['c1', 'read', { path: 'one' }, 2100]))
  host.setRunning('reader')
  host.faults.set('message.list:reader', new Error('boom'))
  await host.emit({ type: 'server.connected', data: {} })
  expect(host.rows().at(-1)).toBe('↳ general · reader work')

  host.faults.clear()
  await host.changed('root')
  expect(host.rows().at(-1)).toBe('↳ general · reader work · 1 tools · read one')
})

for (const type of ['server.connected', 'session.revert.committed']) {
  test(`${type} reads a child's history over`, async () => {
    const host = await attached(queueRun())
    child(host, 'reader', message('m1', ['c1', 'read', { path: 'one' }, 2100]),
      message('m2', ['c2', 'read', { path: 'two' }, 2200]))
    host.setRunning('reader')
    await host.emit({ type: 'server.connected', data: {} })
    expect(host.rows().at(-1)).toContain('2 tools')

    host.history('reader', [message('m1', ['c1', 'read', { path: 'one' }, 2100])])
    await host.emit({ type, data: { sessionID: 'reader' } })
    expect(host.rows().at(-1)).toBe('↳ general · reader work · 1 tools · read one')
  })
}

test('a read that a revert overtook is thrown away, and the history is read over', async () => {
  const host = await attached(queueRun())
  let release = () => {}
  let isHeld = false
  host.beforePage = () => {
    if (isHeld) return Promise.resolve()
    isHeld = true
    return new Promise<void>(done => (release = done))
  }
  child(host, 'reader', message('m1', ['c1', 'read', { path: 'one' }, 2100]),
    message('m2', ['c2', 'read', { path: 'two' }, 2200]))
  host.setRunning('reader')
  await host.emit({ type: 'server.connected', data: {} })

  // The revert drops the newer message while the first page, which holds it, is still on its way.
  host.history('reader', [message('m1', ['c1', 'read', { path: 'one' }, 2100])])
  await host.emit({ type: 'session.revert.committed', data: { sessionID: 'reader' } })
  expect(host.rows().at(-1)).toBe('↳ general · reader work')

  release()
  await host.flush()
  expect(host.rows().at(-1)).toBe('↳ general · reader work · 1 tools · read one')
})

test('a child the store never held is found from the server', async () => {
  const host = tui()
  host.session('root', { seen: true })
  host.session('viewed', { parentID: 'root', title: 'viewed', seen: true })
  // Only the server knows these two.
  host.session('first', { parentID: 'root', title: 'first' })
  host.session('second', { parentID: 'root', title: 'second' })
  host.stored.set('root', queueRun())
  await host.start()
  await host.show('viewed')
  await host.slash('queue')
  for (const title of ['viewed', 'first', 'second']) expect(host.text()).toContain(`agent · ${title}`)
})

test('a running child stays listed however many newer ones have finished', async () => {
  const host = await attached(queueRun())
  host.session('slow', { parentID: 'root', title: 'slow', time: { created: 1100 }, seen: true })
  for (let i = 0; i < 8; i++) {
    host.session(`quick${i}`, { parentID: 'root', title: `quick${i}`, time: { created: 2000 + i }, seen: true })
  }
  host.setRunning('slow')
  await host.flush()
  expect(host.rows().at(-1)).toContain('agent · slow')

  await host.slash('queue')
  expect(host.text()).toContain('● agent · slow')
  // It takes one of the eight places, from the oldest finished one.
  expect(host.text()).not.toContain('agent · quick0')
  expect(host.text()).toContain('agent · quick1')
})

test('a deleted child leaves the list, and its history is not read further', async () => {
  const host = await attached(queueRun())
  let release = () => {}
  host.beforePage = () => new Promise<void>(done => (release = done))
  child(host, 'reader', message('m1', ['c1', 'read', { path: 'one' }, 2100]),
    message('m2', ['c2', 'read', { path: 'two' }, 2200]))
  host.setRunning('reader')
  await host.emit({ type: 'server.connected', data: {} })
  expect(host.text()).toContain('reader work')
  const read = host.pages.length

  host.remove('reader')
  await host.emit({ type: 'session.deleted', data: { sessionID: 'reader' } })
  release()
  await host.flush()
  expect(host.text()).not.toContain('reader work')
  expect(host.pages.length).toBe(read)
})

test('a deactivated plugin reads no further page and makes no call', async () => {
  const host = await attached(queueRun())
  const held = { pages: [] as (() => void)[], lists: [] as (() => void)[] }
  child(host, 'reader', message('m1', ['c1', 'read', { path: 'one' }, 2100]),
    message('m2', ['c2', 'read', { path: 'two' }, 2200]))
  host.session('other', { parentID: 'root' })
  // A history page and a child listing, each still on its way.
  host.beforePage = () => new Promise<void>(done => held.pages.push(done))
  await host.emit({ type: 'server.connected', data: {} })
  host.beforeList = () => new Promise<void>(done => held.lists.push(done))
  await host.emit({ type: 'server.connected', data: {} })
  const asked = () => [host.pages.length, host.lists.length, host.calls.length, host.syncs.length]
  const before = asked()
  expect(held.pages.length).toBeGreaterThan(0)
  expect(held.lists.length).toBeGreaterThan(0)

  host.deactivate()
  for (const release of [...held.pages, ...held.lists]) release()
  host.setRunning('reader')
  await host.emit({ type: 'rpc.coding-standards.progress.changed', data: { sessionID: 'root' } })
  await host.emit({ type: 'session.tool.called', created: 1, data: { sessionID: 'reader', assistantMessageID: 'm1', id: 'c1' } })
  await host.emit({ type: 'server.connected', data: {} })

  expect(asked()).toEqual(before)
  expect(host.listeners.size).toBe(0)
  expect(host.claims).toEqual([])
})

test('a reconnect reads again only what a mounted view shows', async () => {
  const host = tui()
  for (const root of ['away', 'cleared', 'root']) {
    host.session(root, { seen: true })
    host.session(`${root}-child`, { parentID: root, title: `${root} work`, seen: true })
    host.history(`${root}-child`, [message('m1', ['c1', 'read', { path: 'one' }, 2100])])
    host.stored.set(root, queueRun())
  }
  await host.start()
  await host.show('away')
  await host.show('cleared')
  await host.slash('queue', 'clear')
  await host.show('root')
  const [lists, pages] = [host.lists.length, host.pages.length]

  await host.emit({ type: 'server.connected', data: {} })
  expect([...new Set(host.lists.slice(lists))]).toEqual(['root'])
  expect([...new Set(host.pages.slice(pages).map(p => p.sessionID))]).toEqual(['root-child'])
})

test('a listed child that cannot be shown is not read into the store', async () => {
  const host = tui()
  host.session('root', { seen: true })
  host.session('old', { parentID: 'root', title: 'old', time: { created: 500, busy: 600 } })
  host.session('new', { parentID: 'root', title: 'new', time: { created: 1500 } })
  host.stored.set('root', queueRun())
  await host.start()
  await host.show('root')
  expect(host.syncs).toContain('new')
  expect(host.syncs).not.toContain('old')

  // It goes back to work. The store has never read it, so only its status says so.
  host.updateUnseen('old', { time: { created: 500, busy: 2500 } })
  host.setRunning('old')
  await host.flush()
  expect(host.rows().at(-1)).toContain('agent · old')
})

test('a child the store holds, sent back while disconnected, is listed after the reconnect', async () => {
  const host = await attached(queueRun())
  host.session('old', { parentID: 'root', title: 'old', time: { created: 500, busy: 600 }, seen: true })
  await host.flush()
  await host.slash('queue')
  expect(host.text()).not.toContain('agent · old')

  host.updateUnseen('old', { time: { created: 500, busy: 2500 } })
  await host.emit({ type: 'server.connected', data: {} })
  expect(host.text()).toContain('agent · old')
})

test('a child started mid-session is listed with no reconnect', async () => {
  const host = await attached(queueRun())
  host.history('late', [message('m1', ['c1', 'read', { path: 'one' }, 2100])])
  host.session('late', { parentID: 'root', agent: 'general', title: 'late work', seen: true })
  host.setRunning('late')
  await host.flush()
  expect(host.rows().at(-1)).toBe('↳ general · late work · 1 tools · read one')
})

test('a failed tool call counts too', async () => {
  const host = await attached(queueRun())
  child(host, 'reader', message('m1', ['c1', 'read', { path: 'one' }, 2100]))
  host.setRunning('reader')
  await host.emit({ type: 'server.connected', data: {} })

  host.history('reader', [message('m1', ['c1', 'read', { path: 'one' }, 2100]),
    message('m2', ['c2', 'shell', { command: 'false' }, 2200, 'error'])])
  await host.emit({
    type: 'session.tool.failed',
    created: 2200,
    data: { sessionID: 'reader', assistantMessageID: 'm2', id: 'c2' },
  })
  expect(host.rows().at(-1)).toBe('↳ general · reader work · 2 tools · shell false')
})

test('the panel of a run that cannot be read does not claim none was reported', async () => {
  const host = await attached(queueRun())
  await host.slash('queue')
  host.faults.set('runs', { type: 'rpc.internal', message: 'boom' })
  await host.changed('root')
  expect(host.text()).toContain('The /work-queue run could not be read: boom')
  expect(host.text()).not.toContain('has reported progress')
})
