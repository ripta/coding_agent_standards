// OpenCode loads the server part once for each location, and each load has module variables of its
// own. The instances share one store, so what orders their writes lives on `globalThis`.
//
// This covers one server process. Two OpenCode processes on one data directory are not ordered.
type Locks = {
  // Stamps refreshes and dismissals, so that their order can be told.
  counter: number
  tails: Map<string, Promise<unknown>>
  dismissed: Map<string, number>
}

// A reloaded plugin takes over the locks of the load before it, so the name carries the shape's
// version.
const host = globalThis as { codingStandardsProgressLocksV1?: Locks }
const locks = (host.codingStandardsProgressLocksV1 ??= { counter: 0, tails: new Map(), dismissed: new Map() })

// Run `work` once every earlier work for the key has settled. The place in line is taken before this
// returns, so callers run in the order they called.
export function serialize<T>(key: string, work: () => Promise<T>): Promise<T> {
  const run = (locks.tails.get(key) ?? Promise.resolve()).then(work)
  const tail = run.then(() => {}, () => {})
  locks.tails.set(key, tail)
  void tail.then(() => {
    if (locks.tails.get(key) === tail) locks.tails.delete(key)
  })
  return run
}

export function mark(): number {
  return ++locks.counter
}

export function stampDismissed(key: string): void {
  locks.dismissed.set(key, mark())
}

export function isDismissedSince(key: string, since: number): boolean {
  return (locks.dismissed.get(key) ?? 0) > since
}
