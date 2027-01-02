import { readEntry } from './entry'
import type { Entry } from './entry'
import { PROGRESS_KINDS } from './run-progress/index'

// A session's runs, keyed by kind name.
export type Runs = Readonly<Record<string, Entry>>

export type Location = { directory: string }

// A server part that is still loading answers no call for a moment. The waits double up to the
// longest one, and then the next event is what asks again.
const FIRST_WAIT_MS = 250
const LONGEST_WAIT_MS = 4000
const RETRIES = 8

const NONE: Runs = {}

// The runs a `runs` reply holds. The server part may be of another version, so a kind it cannot read
// is absent, and so is a reply of another shape.
export function readRuns(reply: unknown): Runs {
  const found = (reply as { runs?: unknown } | null | undefined)?.runs
  if (typeof found !== 'object' || found === null) return NONE

  const runs: Record<string, Entry> = {}
  for (const kind of PROGRESS_KINDS) {
    const entry = readEntry(kind, (found as Record<string, unknown>)[kind.name])
    if (entry !== undefined) runs[kind.name] = entry
  }
  return runs
}

// An RPC failure is a plain object with a message, and not an Error.
export function messageOf(error: unknown): string {
  const message = (error as { message?: unknown } | undefined)?.message
  return typeof message === 'string' && message !== '' ? message : 'no reason given'
}

type View = { location: Location; runs: Runs; failure?: string; watchers: number; asked: number; applied: number }

// The runs of each watched session, as the server part last gave them.
export function createRunView(deps: {
  fetch: (sessionID: string, location: Location) => Promise<unknown>
  wait: (ms: number) => Promise<void>
  onChange: () => void
}) {
  const views = new Map<string, View>()

  // Each call takes a ticket, and a reply counts only when none of a later ticket has been applied.
  // A change made after a read is announced, and asks again, so nothing is lost with a dropped one.
  async function ask(sessionID: string, view: View, retries: number): Promise<void> {
    const ticket = ++view.asked
    let runs = NONE
    let isNotReady = false
    let failure: string | undefined
    try {
      runs = readRuns(await deps.fetch(sessionID, view.location))
    } catch (error) {
      failure = messageOf(error)
      isNotReady = (error as { type?: unknown } | undefined)?.type === 'rpc.unavailable'
    }
    if (views.get(sessionID) !== view || ticket <= view.applied) return
    view.applied = ticket
    view.runs = runs
    view.failure = failure
    deps.onChange()

    if (isNotReady && retries < RETRIES) void again(sessionID, view, ticket, retries)
  }

  // A newer call, the last unwatch, and disposal each end the chain.
  async function again(sessionID: string, view: View, ticket: number, retries: number): Promise<void> {
    await deps.wait(Math.min(FIRST_WAIT_MS * 2 ** retries, LONGEST_WAIT_MS))
    if (views.get(sessionID) === view && view.asked === ticket) await ask(sessionID, view, retries + 1)
  }

  // Ask again for one watched session. Any other session is asked when something watches it.
  async function refresh(sessionID: string): Promise<void> {
    const view = views.get(sessionID)
    if (view !== undefined) await ask(sessionID, view, 0)
  }

  // Keep a session's runs until the returned function is called. Every watcher shares them.
  function watch(sessionID: string, location: Location): () => void {
    let view = views.get(sessionID)
    if (view === undefined) {
      view = { location, runs: NONE, watchers: 0, asked: 0, applied: 0 }
      views.set(sessionID, view)
      void ask(sessionID, view, 0)
    } else if (view.location.directory !== location.directory) {
      view.location = location
      void ask(sessionID, view, 0)
    }
    view.watchers += 1

    const watched = view
    return () => {
      watched.watchers -= 1
      if (watched.watchers === 0 && views.get(sessionID) === watched) views.delete(sessionID)
    }
  }

  return {
    watch,
    refresh,
    refreshAll: () => {
      for (const sessionID of views.keys()) void refresh(sessionID)
    },
    runsOf: (sessionID: string): Runs => views.get(sessionID)?.runs ?? NONE,
    failureOf: (sessionID: string): string | undefined => views.get(sessionID)?.failure,
    dispose: () => views.clear(),
  }
}
