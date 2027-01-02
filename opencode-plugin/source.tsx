// What the band, the panel, and the commands read, over the TUI's session store and the server part.
//
// This file holds no JSX. It is TSX because OpenCode supplies its own solid-js to a plugin's TSX
// files only, and a .ts file that imports it fails to load.
import type { Plugin } from '@opencode/plugin/tui'
import { createEffect, createMemo, createSignal, onCleanup, untrack } from 'solid-js'

import type { Entry } from './entry'
import { panelLines } from './detail'
import { carrierOf, stackLines } from './lines'
import type { Line } from './lines'
import { PLUGIN_ID, Progress } from './rpc'
import { PROGRESS_KINDS } from './run-progress/index'
import { createRunView, readRuns } from './run-view'
import type { Location, Runs } from './run-view'
import { createChildren, createHistories, subagentsOf } from './subagents'
import type { Span, Subagent } from './subagents'

const CHANGED = `rpc.${PLUGIN_ID}.changed`
const RELOADED = `rpc.${PLUGIN_ID}.reloaded`
const PAGE = 200

// Where a session's runs are kept: its root session, and the location that answers for it.
export type Target = { root: string; location: Location }

type SessionEvent = Parameters<Parameters<Plugin.Context['data']['listen']>[0]>[0]['details']

// The runs of a session as they are shown, in the order their bands stack.
function shownOf(runs: Runs) {
  return PROGRESS_KINDS.flatMap(kind => {
    const entry: Entry | undefined = runs[kind.name]
    if (entry === undefined) return []
    const isRunning = kind.isRunning(entry.state)
    const { updatedAt } = entry.state as { updatedAt: number }
    // A run still going has no end yet, and an ended one closes at its last report.
    const span: Span = { from: entry.startedAt, to: isRunning ? Infinity : updatedAt }
    return [{ kind, entry, isRunning, span }]
  })
}

export function createSource(ctx: Plugin.Context, wait: (ms: number) => Promise<void>) {
  const rpc = ctx.client.rpc(Progress)

  // The view, the histories, and the child lists are plain maps. These tell Solid they changed.
  const [changes, setChanges] = createSignal(0)
  const [connections, setConnections] = createSignal(0)
  const changed = () => void setChanges(n => n + 1)
  // A component can outlive the plugin's cleanup, and must read nothing after it.
  let isDisposed = false

  const fetch = (sessionID: string, location: Location) => rpc.runs({ sessionID }, { location })
  const view = createRunView({ fetch, wait, onChange: changed })

  const histories = createHistories({
    // The server takes no order beside a cursor, which carries it.
    page: (sessionID, cursor) =>
      ctx.client.message.list({
        sessionID,
        type: 'assistant',
        limit: PAGE,
        ...(cursor === undefined ? { order: 'desc' as const } : { cursor }),
      }),
    message: (sessionID, messageID) => ctx.client.session.message.get({ sessionID, messageID }),
    onChange: changed,
  })

  const children = createChildren({
    list: async (root, isCurrent) => {
      const found = []
      let cursor: string | undefined
      do {
        const page = await ctx.client.session.list(
          cursor === undefined ? { parentID: root, limit: PAGE } : { cursor, limit: PAGE })
        found.push(...page.data)
        cursor = page.data.length > 0 ? (page.cursor.next ?? undefined) : undefined
      } while (cursor !== undefined && isCurrent())
      return found
    },
    onChange: changed,
  })

  // The target of a viewed session, or the session to read before it can be told. The store's walk
  // to the root stops at a session it has not read.
  function locate(sessionID: string): Target | { missing: string } {
    const root = ctx.data.session.root(sessionID)
    const info = ctx.data.session.get(root)
    if (info === undefined) return { missing: root }
    return { root, location: { directory: info.location.directory } }
  }

  async function resolve(sessionID: string): Promise<Target | undefined> {
    const read = new Set<string>()
    for (;;) {
      const found = locate(sessionID)
      if (!('missing' in found)) return found
      if (read.has(found.missing)) return undefined
      read.add(found.missing)
      await ctx.data.session.sync(found.missing)
    }
  }

  // The root's direct children, from the store and from the listing. The store misses what happened
  // while the TUI was away, and a listing is as old as its call, so the later time at work stands.
  function childSessions(root: string) {
    const listed = new Map(children.of(root).map(s => [s.id, s]))
    const ids = new Set([...ctx.data.session.family(root), ...listed.keys()])
    return [...ids].flatMap(id => {
      const held = ctx.data.session.get(id)
      const snapshot = listed.get(id)
      const info = held ?? snapshot
      if (info?.parentID !== root) return []
      const busy = Math.max(held?.time.busy ?? 0, snapshot?.time.busy ?? 0) || undefined
      return [{ id, agent: info.agent, title: info.title, time: { created: info.time.created, busy } }]
    })
  }

  const isRunning = (child: { id: string }) => ctx.data.session.status(child.id) === 'running'

  function subagents(root: string, span: Span): Subagent[] {
    return subagentsOf(span, childSessions(root), isRunning).map(info => ({
      id: info.id,
      type: info.agent ?? 'agent',
      description: info.title ?? '',
      isRunning: isRunning(info),
      ...histories.of(info.id),
    }))
  }

  // One viewed session, for the component that draws it. Its runs are watched for as long as the
  // component lives.
  function follow(sessionID: () => string) {
    const located = createMemo(() => locate(sessionID()))
    createEffect(() => {
      const found = located()
      // A read that failed is tried again once the server is back.
      connections()
      if (isDisposed) return
      if ('missing' in found) untrack(() => void ctx.data.session.sync(found.missing).catch(() => {}))
    })

    const key = createMemo(() => {
      const found = located()
      return 'missing' in found ? '' : JSON.stringify(found)
    })
    const target = (): Target | undefined => (key() === '' ? undefined : (JSON.parse(key()) as Target))
    createEffect(() => {
      const found = target()
      if (found !== undefined) untrack(() => onCleanup(view.watch(found.root, found.location)))
    })

    const runs = createMemo(() => {
      changes()
      const found = target()
      return found === undefined ? { root: '', shown: [] } : { root: found.root, shown: shownOf(view.runsOf(found.root)) }
    })

    // Find the run's subagents, and read what each has done.
    createEffect(() => {
      const { root, shown } = runs()
      if (shown.length === 0 || isDisposed) return
      untrack(() => children.watch(root))
      const all = childSessions(root)
      const ids = new Set(shown.flatMap(run => subagentsOf(run.span, all, isRunning).map(c => c.id)))

      // Read into the store, which then keeps it current, each child that is shown or at work. One at
      // work may have gone back since it was listed, which only reading it shows.
      const unread = all.filter(c => (ids.has(c.id) || isRunning(c)) && ctx.data.session.get(c.id) === undefined)
      untrack(() => {
        for (const { id } of unread) void ctx.data.session.sync(id).catch(() => {})
        for (const id of ids) histories.ensure(id)
      })
    })

    return {
      // The band of every run, with the latest running subagent of the run that carries it.
      band(width: number, height: number): Line[] {
        const { root, shown } = runs()
        const carrier = carrierOf(shown)
        const worker = carrier === undefined
          ? undefined
          : subagents(root, carrier.span).filter(s => s.isRunning).at(-1)
        const stacked = shown.map(run => ({ band: run.kind.band(run.entry.state), isRunning: run.isRunning }))
        return stackLines(stacked, width, height, worker)
      },
      // Why the last read of the session's runs failed, when it did.
      failure(): string | undefined {
        return view.failureOf(runs().root)
      },
      // One kind's detail, or nothing when the session holds no run of it.
      panel(kindName: string): Line[] {
        const { root, shown } = runs()
        const run = shown.find(r => r.kind.name === kindName)
        return run === undefined ? [] : panelLines(kindName, run.entry.state, subagents(root, run.span))
      },
    }
  }

  function handle(event: SessionEvent): void {
    if (event.type === CHANGED) {
      const sessionID = (event.data as { sessionID?: unknown } | undefined)?.sessionID
      if (typeof sessionID === 'string') void view.refresh(sessionID)
      return
    }
    if (event.type === RELOADED) return view.refreshAll()

    switch (event.type) {
      // Events sent while the TUI was not connected are lost. What was read of the children is dropped,
      // and the mounted views read again what they show.
      case 'server.connected':
        setConnections(n => n + 1)
        view.refreshAll()
        children.reset()
        histories.clear()
        return changed()
      case 'session.tool.called':
      case 'session.tool.failed': {
        const { sessionID, assistantMessageID, id } = event.data
        void histories.called(sessionID, assistantMessageID, id, event.created)
        return
      }
      case 'session.revert.committed':
        return histories.reset(event.data.sessionID)
      case 'session.deleted':
        histories.forget(event.data.sessionID)
        children.forget(event.data.sessionID)
        return changed()
    }
  }

  return {
    follow,
    resolve,
    handle,
    runs: async (target: Target) => readRuns(await fetch(target.root, target.location)),
    dismiss: async (target: Target, kind: string) => {
      await rpc.dismiss({ sessionID: target.root, kind }, { location: target.location })
      void view.refresh(target.root)
    },
    dispose: () => {
      isDisposed = true
      view.dispose()
      histories.dispose()
      children.dispose()
    },
  }
}

export type Source = ReturnType<typeof createSource>
