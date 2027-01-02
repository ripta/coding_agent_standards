import type { ActiveWorker, Band } from './band'

// A file the host read for a kind. `text` is null when the read failed.
export type FileRead = { path: string; text: string | null }

// The host-neutral part of a run kind, which a host registers as a status tool. It is pure: it turns
// a status call into its state, and its state into a band.
export type ProgressKind<S, N extends string = string> = {
  // The skill or command that runs it, without the slash, or `tasks`. It keys the state, and labels
  // the band.
  name: N
  // What messages to the person call it, such as "/work-queue run".
  subject: string
  // The status tool the coordinator calls. Only the main session may call it, and it never prompts,
  // since it changes nothing but this display.
  tool: string
  toolDescription: string
  inputSchema: Record<string, unknown>
  // The slash command that opens the pane. `/<command> clear` hides the band.
  command: string
  pane: string
  paneTitle: string

  // The file a status call names, which the host reads before `report`.
  fileOf?: (input: Record<string, unknown>) => string | undefined
  // The state a coordinator's status call reports, or the reason to deny it. Each host must deny a
  // call from a subagent before it calls this.
  report: (input: Record<string, unknown>, last: S | undefined, now: number, file?: FileRead) => S | string
  // The status tool's reply to a report it recorded.
  recorded: (s: S) => string
  // A run that reported is still going until it says it ended.
  isRunning: (s: S) => boolean
  band: (s: S, worker?: ActiveWorker) => Band

  // After every other tool call, the file to read again, and the state it gives. `follow` answers
  // undefined when the state stands as it is.
  followOf?: (s: S | undefined, input: Record<string, unknown>) => string | undefined
  follow?: (s: S | undefined, file: FileRead, now: number) => S | undefined
}

// A kind whose state a host may keep outside its own process, and so has to check on the way back in.
export type StoredKind<S, N extends string = string> = ProgressKind<S, N> & {
  // The state read back from storage, or undefined for a value that does not hold one. Another
  // version may have written it.
  restore: (value: unknown) => S | undefined
  // Whether two states in a row report one run, for a kind that can tell. A kind without it relies
  // on a run ending before the next one starts.
  isSameRun?: (last: S, next: S) => boolean
}

// Whether `next` is the first report of a run. A host that times a run from its first report starts
// over then. A run that ended stays the same run until a state reports one going again.
export function startsNewRun<S>(kind: StoredKind<S>, last: S | undefined, next: S): boolean {
  if (last === undefined) return true
  if (!kind.isRunning(last) && kind.isRunning(next)) return true
  return kind.isSameRun !== undefined && !kind.isSameRun(last, next)
}

// The fields of a stored state, which every kind stamps with the time of its last report.
export function storedFields(value: unknown): (Record<string, unknown> & { updatedAt: number }) | undefined {
  if (typeof value !== 'object' || value === null) return undefined
  const fields = value as Record<string, unknown>
  return Number.isFinite(fields.updatedAt) ? (fields as Record<string, unknown> & { updatedAt: number }) : undefined
}

// A field a status call may leave out. The parsers keep a null one as it came.
export function isOptionalText(value: unknown): boolean {
  return value == null || typeof value === 'string'
}

// The reply to a status call from a subagent.
export function subagentDenial(kind: { subject: string }): string {
  return `Only the main session reports the ${kind.subject}.`
}
