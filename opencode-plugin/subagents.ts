// The subagents of a run, drawn from the coordinator's direct child sessions.

// A subagent as the band and panel show it. The count is left out until the whole history is read.
export type Subagent = {
  id: string
  type: string
  description: string
  isRunning: boolean
  toolCalls?: number
  lastTool?: string
}

// The stretch of time a run covers, in milliseconds.
export type Span = { from: number; to: number }

export type Child = { id: string; time: { created: number; busy?: number } }

// The band and panel name this many recent subagents. Every running one is named, even past this many.
const LISTED = 8

// When a child last started or went back to work within the run, if it did.
function workedAt(span: Span, child: Child): number | undefined {
  const times = [child.time.created, child.time.busy].filter(
    (t): t is number => t !== undefined && t >= span.from && t <= span.to)
  return times.length > 0 ? Math.max(...times) : undefined
}

// The children that were started, or sent back to work, during the run, oldest first. The running
// ones take their places first, and the latest finished ones fill the rest.
export function subagentsOf<T extends Child>(span: Span, children: T[], isRunning: (child: T) => boolean): T[] {
  const members = children
    .flatMap(child => {
      const at = workedAt(span, child)
      return at === undefined ? [] : [{ child, at, isRunning: isRunning(child) }]
    })
    .sort((a, b) => a.at - b.at)

  const finished = members.filter(m => !m.isRunning)
  const room = Math.max(0, LISTED - (members.length - finished.length))
  const dropped = new Set(finished.slice(0, Math.max(0, finished.length - room)))
  return members.filter(m => !dropped.has(m)).map(m => m.child)
}

// A few words on what a tool call touched.
export function describeCall(tool: string, input: Record<string, unknown>): string {
  const pick = input.path ?? input.command ?? input.pattern ?? input.description
  if (typeof pick !== 'string') return tool
  const brief = pick === input.path ? (pick.split('/').pop() ?? pick) : pick.replace(/\s+/g, ' ')
  return `${tool} ${brief.length > 40 ? `${brief.slice(0, 39)}…` : brief}`
}

// A tool call as a child's message holds it.
type Part = {
  type: string
  id?: string
  name?: string
  state?: { status: string; input?: unknown }
  time?: { created: number }
}
type Message = { id: string; type: string; content?: readonly Part[] }

export type Page = { data: readonly Message[]; cursor: { next?: string | null } }

type Call = { at: number; description?: string }

type History = {
  calls: Map<string, Call>
  isWhole: boolean
  isReading: boolean
  // Counts the resets, so that a read one overtook can tell.
  generation: number
}

// The tool calls of each child, from its history and the events after it.
//
// A call is keyed by its message and call IDs, so one that both the pages and an event hold counts
// once.
export function createHistories(deps: {
  page: (sessionID: string, cursor: string | undefined) => Promise<Page>
  message: (sessionID: string, messageID: string) => Promise<unknown>
  onChange: () => void
}) {
  const histories = new Map<string, History>()
  let isDisposed = false

  function add(history: History, message: Message): void {
    for (const part of message.content ?? []) {
      // A call whose input is still streaming has not been made yet.
      if (part.type !== 'tool' || part.state === undefined || part.state.status === 'streaming') continue
      const input = typeof part.state.input === 'object' && part.state.input !== null ? part.state.input : {}
      history.calls.set(`${message.id}/${part.id}`, {
        at: part.time?.created ?? 0,
        description: describeCall(String(part.name), input as Record<string, unknown>),
      })
    }
  }

  // Page the whole history, newest first. Only a page with no next cursor ends it.
  async function readPages(sessionID: string, history: History, generation: number): Promise<void> {
    let cursor: string | undefined
    do {
      const page = await deps.page(sessionID, cursor)
      if (histories.get(sessionID) !== history || history.generation !== generation) return
      for (const message of page.data) add(history, message)
      cursor = page.cursor.next ?? undefined
    } while (cursor !== undefined)
  }

  // One read for each child at a time. A read that a reset overtook starts over. A failed one leaves
  // the history incomplete, and the next `ensure` reads again.
  async function read(sessionID: string, history: History): Promise<void> {
    if (history.isReading || history.isWhole) return
    history.isReading = true
    try {
      for (;;) {
        const { generation } = history
        const isFailed = await readPages(sessionID, history, generation).then(() => false, () => true)
        if (histories.get(sessionID) !== history) return
        if (history.generation !== generation) continue
        if (isFailed) return
        history.isWhole = true
        deps.onChange()
        return
      }
    } finally {
      history.isReading = false
    }
  }

  function ensure(sessionID: string): void {
    if (isDisposed) return
    let history = histories.get(sessionID)
    if (history === undefined) {
      history = { calls: new Map(), isWhole: false, isReading: false, generation: 0 }
      histories.set(sessionID, history)
    }
    void read(sessionID, history)
  }

  // Drop what was read, and read again.
  function reset(sessionID: string): void {
    const history = histories.get(sessionID)
    if (history === undefined) return
    history.calls.clear()
    history.isWhole = false
    history.generation += 1
    deps.onChange()
    void read(sessionID, history)
  }

  // A child's tool call, as an event announces it. The event names no tool, so its message is read.
  async function called(sessionID: string, messageID: string, callID: string, at: number): Promise<void> {
    const history = histories.get(sessionID)
    if (history === undefined) return

    const key = `${messageID}/${callID}`
    if (!history.calls.has(key)) history.calls.set(key, { at })
    deps.onChange()
    void read(sessionID, history)

    const { generation } = history
    const message = await deps.message(sessionID, messageID).catch(() => undefined) as Message | undefined
    if (message === undefined || histories.get(sessionID) !== history || history.generation !== generation) return
    add(history, message)
    deps.onChange()
  }

  function of(sessionID: string): { toolCalls?: number; lastTool?: string } {
    const history = histories.get(sessionID)
    if (history === undefined) return {}
    let last: Call | undefined
    for (const call of history.calls.values()) if (last === undefined || call.at >= last.at) last = call
    return { toolCalls: history.isWhole ? history.calls.size : undefined, lastTool: last?.description }
  }

  return {
    ensure,
    reset,
    called,
    of,
    forget: (sessionID: string) => void histories.delete(sessionID),
    // Drop every history. A read in flight stops at its next page, and `ensure` reads again.
    clear: () => histories.clear(),
    dispose: () => {
      isDisposed = true
      histories.clear()
    },
  }
}

// The child sessions the server lists for each root. The TUI's own store need not hold them all, such
// as when it opened straight into one of them.
//
// A listing takes `isCurrent`, and asks for no further page once it answers false.
export function createChildren<T extends { id: string }>(deps: {
  list: (root: string, isCurrent: () => boolean) => Promise<T[]>
  onChange: () => void
}) {
  const found = new Map<string, T[]>()
  // The roots with a listing made or in flight.
  const asked = new Set<string>()
  // The ticket of each root's latest listing. It only ever grows, so an old reply never passes for a
  // new one.
  const tickets = new Map<string, number>()
  let isDisposed = false

  function take(root: string): number {
    const ticket = (tickets.get(root) ?? 0) + 1
    tickets.set(root, ticket)
    return ticket
  }

  // A failed list is forgotten, so the next `watch` asks again.
  async function ask(root: string): Promise<void> {
    const ticket = take(root)
    const isCurrent = () => !isDisposed && tickets.get(root) === ticket
    asked.add(root)
    try {
      const listed = await deps.list(root, isCurrent)
      if (!isCurrent()) return
      found.set(root, listed)
      deps.onChange()
    } catch {
      if (isCurrent()) asked.delete(root)
    }
  }

  // Drop every listing, those in flight included. The next `watch` of a root lists it again.
  function reset(): void {
    for (const root of asked) take(root)
    asked.clear()
    found.clear()
  }

  return {
    watch: (root: string) => {
      if (!isDisposed && !asked.has(root)) void ask(root)
    },
    reset,
    of: (root: string): T[] => found.get(root) ?? [],
    forget: (id: string) => {
      for (const [root, listed] of found) found.set(root, listed.filter(c => c.id !== id))
    },
    dispose: () => {
      isDisposed = true
      found.clear()
    },
  }
}
