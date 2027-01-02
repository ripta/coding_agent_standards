// A fake of the parts of OpenCode that the server part calls. It drives the real entry point, and
// fakes nothing of the plugin itself.
import { cpSync, mkdirSync, readdirSync } from 'node:fs'
import { join, resolve } from 'node:path'

const ROOT = resolve(import.meta.dir, '..')

// OpenCode evaluates the plugin once for each location, so each copy here has module variables of
// its own. One shared import would let a module-level lock pass for one on `globalThis`.
//
// The copies live under node_modules, where packages still resolve and git does not look.
const KEPT_OUT = new Set(['node_modules', 'tests'])

async function loadCopy(n: number): Promise<any> {
  const copy = join(ROOT, 'node_modules', '.instances', String(n))
  mkdirSync(copy, { recursive: true })
  // The copy is inside the directory it is taken from, which a copy of the whole directory refuses.
  for (const entry of readdirSync(ROOT)) {
    if (!KEPT_OUT.has(entry)) cpSync(join(ROOT, entry), join(copy, entry), { recursive: true, dereference: true, force: true })
  }
  return (await import(join(copy, 'server.ts'))).default
}

export const COPIES = [await loadCopy(0), await loadCopy(1)]

type Op = 'session.get' | 'storage.get' | 'storage.set' | 'storage.remove' | 'storage.scan' | 'rpc.emit'
type Session = { id: string; parentID?: string; fork?: string }
export type Emitted = { name: string; data: Record<string, unknown> }
export type Called = { error?: string; content?: string }

type Gate = { op: Op; key?: string; reached: () => void; released: Promise<void> }
type Fault = { op: Op; key?: string; error: Error }

// Every fake operation settles through promises alone, so one turn of the event loop lets all of
// them that can make progress do so. A read of a run file is real I/O, which this does not cover.
export function settle(): Promise<void> {
  return new Promise(done => setImmediate(done))
}

function assertJSON(value: unknown, at: string): void {
  if (value === null || typeof value === 'string' || typeof value === 'boolean') return
  if (typeof value === 'number' && Number.isFinite(value)) return
  if (Array.isArray(value)) return value.forEach((v, i) => assertJSON(v, `${at}[${i}]`))
  if (typeof value === 'object') {
    for (const [k, v] of Object.entries(value as object)) assertJSON(v, `${at}.${k}`)
    return
  }
  throw new Error(`not JSON at ${at}: ${String(value)}`)
}

// The events of one subscription. `push` resolves once the subscriber has handled the event.
function feed() {
  const queue: { event: unknown; handled: () => void }[] = []
  let wake = () => {}
  return {
    push(event: unknown): Promise<void> {
      return new Promise(handled => {
        queue.push({ event, handled })
        wake()
      })
    },
    async *events(signal: AbortSignal) {
      signal.addEventListener('abort', () => wake())
      while (!signal.aborted) {
        const next = queue.shift()
        if (next === undefined) {
          await new Promise<void>(done => (wake = done))
          continue
        }
        yield next.event
        next.handled()
      }
    },
  }
}

let hosts = 0

export function createHost() {
  const store = new Map<string, unknown>()
  const sessions = new Map<string, Session>()
  const feeds: ReturnType<typeof feed>[] = []
  const emitted: Emitted[] = []
  const gates: Gate[] = []
  const faults: Fault[] = []

  // The locks live on `globalThis` and outlast a host, so no two hosts share a session ID.
  const prefix = `ses_${++hosts}_`

  async function pass(op: Op, key?: string): Promise<void> {
    const matches = (x: { op: Op; key?: string }) => x.op === op && (x.key === undefined || x.key === key)
    const gate = gates.findIndex(matches)
    if (gate >= 0) {
      const [held] = gates.splice(gate, 1)
      held!.reached()
      await held!.released
    }
    const fault = faults.find(matches)
    if (fault !== undefined) throw fault.error
  }

  // Pause the next matching operation until `release`. `reached` resolves once it is there.
  function hold(op: Op, key?: string) {
    let release = () => {}
    let reached = () => {}
    const arrived = new Promise<void>(done => (reached = done))
    gates.push({ op, key, reached, released: new Promise<void>(done => (release = done)) })
    return { reached: arrived, release }
  }

  // Fail every matching operation until the returned function is called.
  function fail(op: Op, key?: string, error = new Error(`${op} failed`)) {
    const fault = { op, key, error }
    faults.push(fault)
    return () => faults.splice(faults.indexOf(fault), 1)
  }

  function session(name: string, fields: { parent?: string; fork?: string } = {}): string {
    const id = prefix + name
    sessions.set(id, { id, parentID: fields.parent, fork: fields.fork })
    return id
  }

  const storage = {
    async get(key: string) {
      await pass('storage.get', key)
      return structuredClone(store.get(key))
    },
    async set(key: string, value: unknown) {
      assertJSON(value, key)
      await pass('storage.set', key)
      store.set(key, structuredClone(value))
    },
    async remove(key: string) {
      await pass('storage.remove', key)
      store.delete(key)
    },
    // A full page names its last key as `next`, even when nothing follows it.
    async scan({ prefix: under, after, limit = 1000 }: { prefix: string; after?: string; limit?: number }) {
      await pass('storage.scan')
      const keys = [...store.keys()].filter(k => k.startsWith(under) && (after === undefined || k > after)).sort()
      const page = keys.slice(0, Math.min(limit, api.pageSize))
      const entries = page.map(key => ({ key, value: structuredClone(store.get(key)) }))
      const isFull = page.length > 0 && page.length === Math.min(limit, api.pageSize)
      return { entries, next: isFull ? page.at(-1) : undefined }
    },
  }

  // One location's load of the server part.
  async function instance(directory = import.meta.dir) {
    const plugin = COPIES[instances++ % COPIES.length]
    const tools = new Map<string, any>()
    const after: ((event: any) => unknown)[] = []
    let handlers: Record<string, (input: unknown) => Promise<unknown>> = {}
    let definition: any
    const events = feed()
    feeds.push(events)

    const context = {
      location: { directory },
      storage,
      session: {
        async get({ sessionID }: { sessionID: string }) {
          await pass('session.get', sessionID)
          const found = sessions.get(sessionID)
          if (found === undefined) throw Object.assign(new Error(''), { _tag: 'Session.NotFoundError' })
          return { ...found }
        },
      },
      rpc: {
        async register(rpc: unknown, registered: typeof handlers) {
          definition = rpc
          handlers = registered
          return {
            events: {
              async emit(name: string, data: Record<string, unknown>) {
                assertJSON(data, name)
                await pass('rpc.emit')
                emitted.push({ name, data })
              },
            },
          }
        },
      },
      tool: {
        async transform(edit: (draft: { add: (tool: any) => void }) => void) {
          edit({ add: tool => tools.set(tool.name, tool) })
        },
        async hook(name: string, run: (event: any) => unknown) {
          if (name === 'execute.after') after.push(run)
        },
      },
      event: { subscribe: ({ signal }: { signal: AbortSignal }) => events.events(signal) },
    }

    const cleanup = await plugin.setup(context)

    async function finish(sessionID: string, tool: string, input: unknown, result: Called): Promise<Called> {
      for (const run of after) {
        const status = result.error === undefined ? 'completed' : 'error'
        try {
          await run({ tool, sessionID, input, status, result })
        } catch (error) {
          return { error: (error as Error).message }
        }
      }
      return result
    }

    // A tool call as OpenCode makes it: the tool, then the after-tool hooks. A call of a tool the
    // plugin does not register stands for any other, and `result` is what it gave.
    async function call(sessionID: string, tool: string, input: unknown, result: Called = { content: 'ran' }) {
      const own = tools.get(tool)
      if (own !== undefined) {
        result = await own.execute(input, { sessionID }).then(
          (r: { content: string }) => ({ content: r.content }),
          (error: Error) => ({ error: error.message }),
        )
      }
      return finish(sessionID, tool, input, result)
    }

    return {
      plugin,
      tools,
      call,
      definition,
      // OpenCode refuses a reply that is not JSON, down to a field that holds undefined.
      async rpc(method: string, input: unknown) {
        const reply = await handlers[method]!(input)
        assertJSON(reply, method)
        return reply
      },
      cleanup,
    }
  }

  let instances = 0

  // A deleted session is gone from lookups, and every instance hears of it.
  async function remove(sessionID: string): Promise<void> {
    sessions.delete(sessionID)
    await publish({ type: 'session.deleted', data: { sessionID } })
  }

  async function publish(event: unknown): Promise<void> {
    await Promise.all(feeds.map(f => f.push(event)))
  }

  const api = {
    store,
    emitted,
    // The most keys a scan returns, whatever the caller asks for.
    pageSize: 1000,
    session,
    instance,
    remove,
    publish,
    hold,
    fail,
  }
  return api
}

export type Host = ReturnType<typeof createHost>
export type Instance = Awaited<ReturnType<Host['instance']>>
