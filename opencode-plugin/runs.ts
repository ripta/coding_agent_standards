import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'

import type { Plugin } from '@opencode/plugin'

import { ENTRY_VERSION, readEntry } from './entry'
import type { Entry } from './entry'
import { isDismissedSince, mark, serialize, stampDismissed } from './locks'
import { PROGRESS_KINDS } from './run-progress/index'
import { startsNewRun, subagentDenial } from './run-progress/kind'
import type { FileRead, StoredKind } from './run-progress/kind'

const PREFIX = 'run/'
const SWEEP_PAGE = 100

type Kind = StoredKind<unknown>
type Context = Plugin.Context
type SessionID = Parameters<Context['session']['get']>[0]['sessionID']
type Stored = Parameters<Context['storage']['set']>[1]

function keyOf(sessionID: string, kind: Kind): string {
  return `${PREFIX}${sessionID}/${kind.name}`
}

// OpenCode's store and RPC replies take JSON only, and a parsed state has fields that are undefined.
function asJSON<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

// The error a status call ends in when the plugin cannot do its part. The run must not stop for it.
function carryOn(kind: Kind, what: string): Error {
  return new Error(
    `${kind.tool}: ${what}, so nothing was recorded. This affects only the progress display. Carry on without it.`,
  )
}

// The runs of each session, over OpenCode's plugin storage. Every write and removal of one session
// and kind goes through one lock.
export function createRuns(
  ctx: Pick<Context, 'location' | 'session' | 'storage'>,
  changed: (sessionID: string) => Promise<void>,
) {
  const getSession = (sessionID: string) => ctx.session.get({ sessionID: sessionID as SessionID })

  // A report stands once it is stored. A TUI that misses the event catches up on the next one.
  const notify = (sessionID: string) => changed(sessionID).catch(() => {})

  async function load(kind: Kind, sessionID: string): Promise<Entry | undefined> {
    return readEntry(kind, await ctx.storage.get(keyOf(sessionID, kind)))
  }

  async function save(kind: Kind, sessionID: string, last: Entry | undefined, state: unknown): Promise<void> {
    const startedAt = last === undefined || startsNewRun(kind, last.state, state) ? Date.now() : last.startedAt
    const entry: Entry = { version: ENTRY_VERSION, startedAt, state }
    await ctx.storage.set(keyOf(sessionID, kind), asJSON(entry) as unknown as Stored)
    await notify(sessionID)
  }

  // A relative path is read from the location's directory. The state keeps the path as it was given.
  function read(path: string): Promise<FileRead> {
    return readFile(resolve(ctx.location.directory, path), 'utf8').then(
      text => ({ path, text }),
      () => ({ path, text: null }),
    )
  }

  // The state a status call reports. The reply is the tool's result, and a throw is its error.
  //
  // The lock is taken as the call arrives, so of two reports the later call wins.
  function report(kind: Kind, input: Record<string, unknown>, sessionID: string): Promise<string> {
    return serialize(keyOf(sessionID, kind), async () => {
      const session = await getSession(sessionID).catch(() => {
        throw carryOn(kind, 'cannot look up this session')
      })
      // A forked session has no parent, so a forked coordinator still reports.
      if (session.parentID) throw new Error(subagentDenial(kind))

      const path = kind.fileOf?.(input)
      const last = await load(kind, sessionID).catch(() => {
        throw carryOn(kind, 'cannot read the stored run')
      })
      const file = path === undefined ? undefined : await read(path)
      const state = kind.report(input, last?.state, Date.now(), file)
      if (typeof state === 'string') throw new Error(`${kind.tool}: ${state}`)

      // The parsers take free text as it comes. A state that would not be read back is refused here,
      // so that no report is answered as recorded and then never shown.
      if (kind.restore(asJSON(state)) === undefined) {
        throw new Error(
          `${kind.tool}: title, held, blocked, commit, current.milestone, current.batch, and current.bug must each be a string`,
        )
      }

      await save(kind, sessionID, last, state).catch(() => {
        throw carryOn(kind, 'cannot store the run')
      })
      return kind.recorded(state)
    })
  }

  // The session at the top of a subagent's chain, which is where runs are kept.
  async function rootOf(sessionID: string): Promise<string> {
    const seen = new Set<string>()
    let id = sessionID
    for (;;) {
      const { parentID } = await getSession(id)
      if (!parentID || seen.has(parentID)) return id
      seen.add(id)
      id = parentID
    }
  }

  // After a tool call, the file each followed run reads again.
  //
  // The entry and the file are both read under the lock, so a refresh never puts an old step over a
  // newer report. A run dismissed since the call ended stays dismissed.
  async function refresh(sessionID: string, input: Record<string, unknown>): Promise<void> {
    const since = mark()
    const root = await rootOf(sessionID)

    for (const kind of PROGRESS_KINDS) {
      const { followOf, follow } = kind
      if (followOf === undefined || follow === undefined) continue
      const key = keyOf(root, kind)

      // One kind's failure leaves the others to be refreshed. The next tool call tries again.
      await serialize(key, async () => {
        if (isDismissedSince(key, since)) return
        const last = await load(kind, root)
        const path = followOf(last?.state, input)
        if (path === undefined) return
        const state = follow(last?.state, await read(path), Date.now())
        if (state !== undefined) await save(kind, root, last, state)
      }).catch(() => {})
    }
  }

  // Remove one key. Work already in line for it runs first, and a refresh that started before this
  // call writes nothing after it.
  function remove(key: string): Promise<void> {
    stampDismissed(key)
    return serialize(key, () => ctx.storage.remove(key))
  }

  async function dismiss(sessionID: string, kindName: string): Promise<void> {
    const kind = PROGRESS_KINDS.find(k => k.name === kindName)
    if (kind === undefined) throw new Error(`unknown run kind ${kindName}`)
    await remove(keyOf(sessionID, kind))
    await notify(sessionID)
  }

  // The session's runs that this version can read, keyed by kind name.
  async function list(sessionID: string): Promise<Record<string, Entry>> {
    const runs: Record<string, Entry> = {}
    for (const kind of PROGRESS_KINDS) {
      const entry = await load(kind, sessionID)
      if (entry !== undefined) runs[kind.name] = asJSON(entry)
    }
    return runs
  }

  async function forget(sessionID: string): Promise<void> {
    await Promise.all(PROGRESS_KINDS.map(kind => remove(keyOf(sessionID, kind))))
  }

  // Remove the entries of sessions that were deleted while no instance was listening. Only a session
  // that OpenCode says is gone counts. A lookup that fails any other way keeps the entries.
  async function sweep(): Promise<void> {
    const keys = new Map<string, string[]>()
    let after: string | undefined
    for (;;) {
      const page = await ctx.storage.scan({ prefix: PREFIX, limit: SWEEP_PAGE, after })
      for (const { key } of page.entries) {
        const sessionID = key.slice(PREFIX.length).split('/')[0] as string
        keys.set(sessionID, [...(keys.get(sessionID) ?? []), key])
      }
      if (page.next === undefined || page.entries.length === 0 || page.next === after) break
      after = page.next
    }

    for (const [sessionID, found] of keys) {
      const isGone = await getSession(sessionID).then(
        () => false,
        (error: { _tag?: string } | undefined) => error?._tag === 'Session.NotFoundError',
      )
      if (isGone) await Promise.all(found.map(remove))
    }
  }

  return { report, refresh, dismiss, list, forget, sweep }
}
