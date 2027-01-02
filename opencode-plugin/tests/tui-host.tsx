// A fake of the parts of OpenCode that the TUI part calls, with a headless renderer. It drives the
// real entry point, and fakes nothing of the plugin itself.
import { RGBA } from '@opentui/core'
import { testRender } from '@opentui/solid'
import { createSignal, onCleanup, Show } from 'solid-js'

import plugin from '../tui'

export const COLORS = {
  base: RGBA.fromInts(200, 200, 200),
  muted: RGBA.fromInts(100, 100, 100),
  info: RGBA.fromInts(10, 20, 250),
  success: RGBA.fromInts(10, 250, 20),
  warning: RGBA.fromInts(250, 200, 10),
  error: RGBA.fromInts(250, 10, 20),
}

export type Session = {
  id: string
  parentID?: string
  agent?: string
  title?: string
  time: { created: number; busy?: number }
  location: { directory: string }
}
export type Message = { id: string; type: 'assistant'; content: Record<string, unknown>[] }

type Layer = () => {
  mode?: string
  enabled?: boolean
  commands?: {
    id?: string
    title?: string
    palette?: boolean
    bind?: string
    slash?: { name: string; arguments?: boolean }
    run: (input?: string) => unknown
  }[]
}

// Every fake operation settles through promises alone, so one turn of the event loop lets all of
// them that can make progress do so.
export function settle(): Promise<void> {
  return new Promise(done => setImmediate(done))
}

export function entry(state: Record<string, unknown>, startedAt = 1000) {
  return { version: 1, startedAt, state: { updatedAt: startedAt, ...state } }
}

export const queueState = (step: string, ids = ['first']) => ({
  rows: [{ id: 'row', milestones: ids.map(id => ({ id, status: 'IN PROGRESS' })) }],
  current: { step },
})
export const sweepState = (step: string) => ({ bugs: [{ id: 'crash', status: 'pending' }], current: { step }, knownRed: 0 })
export const landingState = (step: string) => ({
  batches: [{ name: 'docs', status: 'open', pr: 7, after: ['core'] }],
  notes: { docs: 'waits on a check' },
  current: { step },
})

export function createTui(options: { width?: number; height?: number } = {}) {
  // What the server holds, and what the TUI's store has read of it.
  const server = new Map<string, Session>()
  const histories = new Map<string, Message[]>()
  const stored = new Map<string, Record<string, unknown>>()
  const [loaded, setLoaded] = createSignal(new Map<string, Session>())
  const [running, setRunning] = createSignal(new Set<string>())
  const [viewed, setViewed] = createSignal<string>()
  const [panel, setPanel] = createSignal<{ name: string; sessionID: string }>()

  const listeners = new Set<(event: { details: unknown }) => void>()
  const claims: { append: string; render: (input: any) => any }[] = []
  const layers: Layer[] = []
  const toasts: { variant?: string; message: string }[] = []
  const calls: { method: string; input: any; location: any }[] = []
  const faults = new Map<string, unknown>()
  const pages: { sessionID: string; cursor?: string; order?: string; type?: string }[] = []
  // The root of each child listing, once per page asked for, and each session the store was told to read.
  const lists: string[] = []
  const syncs: string[] = []

  const fail = (method: string) => {
    if (faults.has(method)) throw faults.get(method)
  }

  function read(id: string): void {
    const found = server.get(id)
    if (found !== undefined) setLoaded(all => new Map(all).set(id, { ...found }))
  }

  const rootOf = (id: string): string => {
    let current = id
    let parentID = loaded().get(id)?.parentID
    while (parentID !== undefined) {
      current = parentID
      parentID = loaded().get(parentID)?.parentID
    }
    return current
  }

  const context = {
    theme: {
      text: {
        base: COLORS.base,
        muted: COLORS.muted,
        feedback: {
          info: { base: COLORS.info },
          success: { base: COLORS.success },
          warning: { base: COLORS.warning },
          error: { base: COLORS.error },
        },
      },
    },
    data: {
      listen(handler: (event: { details: unknown }) => void) {
        listeners.add(handler)
        return () => listeners.delete(handler)
      },
      session: {
        get: (id: string) => loaded().get(id),
        root: rootOf,
        family: (id: string) => {
          const root = rootOf(id)
          return [...loaded().keys()].filter(other => rootOf(other) === root)
        },
        status: (id: string) => (running().has(id) ? 'running' : 'idle'),
        invalidate: () => {},
        async sync(id: string) {
          syncs.push(id)
          fail('session.sync')
          await settle()
          read(id)
        },
      },
    },
    client: {
      rpc: () => ({
        async runs(input: { sessionID: string }, call?: { location?: unknown }) {
          calls.push({ method: 'runs', input, location: call?.location })
          fail('runs')
          return JSON.parse(JSON.stringify({ runs: stored.get(input.sessionID) ?? {} }))
        },
        async dismiss(input: { sessionID: string; kind: string }, call?: { location?: unknown }) {
          calls.push({ method: 'dismiss', input, location: call?.location })
          fail('dismiss')
          delete stored.get(input.sessionID)?.[input.kind]
          return {}
        },
      }),
      session: {
        // A page of one, so that a caller has to follow the cursor.
        async list(input: { parentID?: string; cursor?: string }) {
          fail('session.list')
          const [parent, at] = input.cursor?.split(':') ?? [input.parentID!, '0']
          lists.push(parent!)
          const found = [...server.values()].filter(s => s.parentID === parent)
          await api.beforeList(parent!, Number(at))
          const next = Number(at) + 1
          return {
            data: found.slice(Number(at), next),
            cursor: { next: Number(at) < found.length ? `${parent}:${next}` : null },
          }
        },
        message: {
          async get({ sessionID, messageID }: { sessionID: string; messageID: string }) {
            fail('message.get')
            return histories.get(sessionID)?.find(m => m.id === messageID)
          },
        },
      },
      message: {
        // Newest first, one message a page. As in OpenCode, only an empty page ends the history.
        async list(input: { sessionID: string; cursor?: string; order?: string; type?: string }) {
          pages.push(input)
          const at = Number(input.cursor ?? 0)
          // The page is taken as the call arrives, so a held reply is as old as its call.
          const data = structuredClone([...(histories.get(input.sessionID) ?? [])].reverse().slice(at, at + 1))
          await api.beforePage(input.sessionID, at)
          fail(`message.list:${input.sessionID}`)
          return { data, cursor: { next: data.length > 0 ? String(at + 1) : null } }
        },
      },
    },
    ui: {
      router: { current: () => (viewed() === undefined ? { type: 'home' } : { type: 'session', sessionID: viewed() }) },
      toast: { show: (toast: { variant?: string; message: string }) => void toasts.push(toast) },
      panel: {
        open(name: string) {
          const sessionID = viewed()
          if (sessionID === undefined) return false
          setPanel({ name, sessionID })
          return true
        },
        close: () => void setPanel(undefined),
        current: () => panel(),
      },
      slot(claim: { append: string; render: (input: any) => any }) {
        claims.push(claim)
        return () => claims.splice(claims.indexOf(claim), 1)
      },
    },
    keymap: {
      layer(layer: Layer) {
        layers.push(layer)
        onCleanup(() => layers.splice(layers.indexOf(layer), 1))
      },
    },
  }

  let cleanup: (() => void) | undefined
  let view: Awaited<ReturnType<typeof testRender>>

  const slot = (path: string) => claims.find(c => c.append === path)!

  function Screen() {
    const panelInput = {
      get name() { return panel()!.name },
      get sessionID() { return panel()!.sessionID },
      get focused() { return true },
      focus: () => {},
      close: () => void setPanel(undefined),
    }
    const bandInput = { get sessionID() { return viewed()! } }
    return (
      <box flexDirection="column" width="100%" height="100%">
        <Show when={panel() !== undefined}>
          <box flexGrow={1}>{slot('session.panel').render(panelInput)}</box>
        </Show>
        <Show when={panel() === undefined && viewed() !== undefined}>{slot('session.composer.top').render(bandInput)}</Show>
      </box>
    )
  }

  // Let replies land and the screen follow. A band measures itself after its first frame.
  async function flush(): Promise<void> {
    for (let i = 0; i < 8; i++) {
      await settle()
      await view.renderOnce()
    }
  }

  const api = {
    stored,
    toasts,
    calls,
    faults,
    pages,
    lists,
    syncs,
    // Runs before each page of a child listing is answered.
    beforeList: async (_root: string, _page: number) => {},
    // Runs before each history page is answered, so a test can act between two pages.
    beforePage: async (_sessionID: string, _page: number) => {},
    flush,
    layers,
    listeners,
    claims,

    // A session the server holds. The TUI has read it only once `seen` is set.
    session(id: string, fields: Partial<Session> & { seen?: boolean } = {}): string {
      const { seen, ...rest } = fields
      server.set(id, { id, time: { created: 2000 }, location: { directory: '/work' }, ...rest })
      if (seen) read(id)
      return id
    },
    // The server and the store both drop a deleted session.
    remove(id: string): void {
      server.delete(id)
      histories.delete(id)
      setLoaded(all => new Map([...all].filter(([other]) => other !== id)))
    },
    // A change the TUI never heard of, so its store keeps what it read.
    updateUnseen: (id: string, fields: Partial<Session>) => void server.set(id, { ...server.get(id)!, ...fields }),
    history: (id: string, messages: Message[]) => void histories.set(id, messages),
    setRunning: (...ids: string[]) => void setRunning(new Set(ids)),
    update(id: string, fields: Partial<Session>): void {
      server.set(id, { ...server.get(id)!, ...fields })
      read(id)
    },

    async start(): Promise<void> {
      cleanup = (await plugin.setup(context as never)) as () => void
      view = await testRender(() => <Screen />, { width: options.width ?? 60, height: options.height ?? 24, kittyKeyboard: true })
      view.renderer.keyInput.on('keypress', (key: { name: string }) => {
        for (const layer of [...layers]) {
          const found = layer()
          if (found.enabled === false) continue
          for (const command of found.commands ?? []) if (command.bind === key.name) command.run()
        }
      })
      await flush()
    },
    async show(sessionID: string | undefined): Promise<void> {
      setViewed(sessionID)
      await flush()
    },
    async emit(details: Record<string, unknown>): Promise<void> {
      for (const listener of listeners) listener({ details })
      await flush()
    },
    changed: (sessionID: string) =>
      api.emit({ type: 'rpc.coding-standards.progress.changed', data: { sessionID } }),

    commands: () => layers.flatMap(layer => layer().commands ?? []),
    async slash(name: string, input?: string): Promise<void> {
      api.commands().find(c => c.slash?.name === name)!.run(input)
      await flush()
    },
    async run(id: string): Promise<void> {
      api.commands().find(c => c.id === id)!.run()
      await flush()
    },
    async escape(): Promise<void> {
      // The test renderer sends the keyboard protocol's escape, which needs no timeout to parse.
      view.mockInput.pressEscape()
      await flush()
    },
    async resize(width: number, height: number): Promise<void> {
      view.resize(width, height)
      await flush()
    },
    panelName: () => panel()?.name,

    text: () => view.captureCharFrame(),
    rows: () => view.captureCharFrame().split('\n').map(r => r.trimEnd()).filter(r => r !== ''),
    // The color of the first span holding the text.
    colorOf(text: string): string {
      const span = view.captureSpans().lines.flatMap(l => l.spans).find(s => s.text.includes(text))
      if (span === undefined) throw new Error(`nothing on screen holds ${text}`)
      return String(span.fg)
    },
    // The plugin's cleanup alone, with the screen left up.
    deactivate(): void {
      cleanup?.()
      cleanup = undefined
    },
    stop(): void {
      cleanup?.()
      view.renderer.destroy()
    },
  }
  return api
}

export type Tui = ReturnType<typeof createTui>
