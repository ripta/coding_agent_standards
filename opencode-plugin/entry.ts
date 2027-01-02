import type { StoredKind } from './run-progress/kind'

export const ENTRY_VERSION = 1

// One run as it is stored, and as the `runs` method returns it. `startedAt` is the time of the run's
// first report, in milliseconds.
export type Entry<S = unknown> = { version: typeof ENTRY_VERSION; startedAt: number; state: S }

// The entry a stored value holds, or undefined for one this version cannot read.
export function readEntry(kind: StoredKind<unknown>, value: unknown): Entry | undefined {
  if (typeof value !== 'object' || value === null) return undefined
  const { version, startedAt, state } = value as Record<string, unknown>
  if (version !== ENTRY_VERSION || typeof startedAt !== 'number' || !Number.isFinite(startedAt)) return undefined

  const restored = kind.restore(state)
  return restored === undefined ? undefined : { version, startedAt, state: restored }
}
