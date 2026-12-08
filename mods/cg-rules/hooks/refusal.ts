import type { Argv } from '../types'

// The trailer has its own version, apart from the `cg rule` payloads.
export const REFUSAL_VERSION = 1

export const MAX_DECLINED = 50

const PREFIX = 'cg-refusal: '

const REASONS = [
  'declined',
  'deny',
  'restrict',
  'unsafe_env',
  'no_prompt',
  'sandbox',
  'sandbox_declined',
  'stale',
  'tie',
  'internal',
]

export type Refusal = {
  reason: string
  isKnown: boolean
  argv: Argv
  argvs: Argv[]
}

export type RefusalParse =
  | { kind: 'none' }
  | { kind: 'refusal'; refusal: Refusal }
  | { kind: 'unsupported_version'; version: unknown }
  | { kind: 'malformed' }

function isArgv(value: unknown): value is Argv {
  return Array.isArray(value) && value.every(one => typeof one === 'string')
}

// Reads the last line only. A rule's message can put a line with the same prefix
// above the real trailer, so searching the text for one would be wrong.
export function parseRefusal(text: string): RefusalParse {
  const last = text.trimEnd().split('\n').pop()?.trimEnd() ?? ''
  if (!last.startsWith(PREFIX)) return { kind: 'none' }

  let body: unknown
  try {
    body = JSON.parse(last.slice(PREFIX.length))
  } catch {
    return { kind: 'malformed' }
  }

  if (typeof body !== 'object' || body === null || Array.isArray(body)) {
    return { kind: 'malformed' }
  }

  const fields = body as Record<string, unknown>
  if (fields.version !== REFUSAL_VERSION) {
    return { kind: 'unsupported_version', version: fields.version }
  }

  if (typeof fields.reason !== 'string' || !isArgv(fields.argv)) return { kind: 'malformed' }

  let argvs: Argv[]
  if (fields.argvs === undefined) {
    argvs = [fields.argv]
  } else if (Array.isArray(fields.argvs) && fields.argvs.every(isArgv)) {
    argvs = fields.argvs
  } else {
    return { kind: 'malformed' }
  }

  return {
    kind: 'refusal',
    refusal: {
      reason: fields.reason,
      isKnown: REASONS.includes(fields.reason),
      argv: fields.argv,
      argvs,
    },
  }
}

function sameArgv(a: Argv, b: Argv): boolean {
  return a.length === b.length && a.every((one, at) => one === b[at])
}

// Puts a call's declined commands at the front, in command order. A command seen
// before moves up instead of repeating. Only a plain decline counts: every other
// reason names a command a deny rule cannot fix, or none at all.
export function recordDeclined(list: Argv[], refusal: Refusal, max = MAX_DECLINED): Argv[] {
  if (refusal.reason !== 'declined') return list

  const fresh = refusal.argvs.filter(
    (argv, at) => argv.length > 0 && refusal.argvs.findIndex(one => sameArgv(one, argv)) === at,
  )
  if (fresh.length === 0) return list

  const kept = list.filter(old => !fresh.some(argv => sameArgv(argv, old)))

  return [...fresh, ...kept].slice(0, max)
}

export function dropDeclined(list: Argv[], argv: Argv): Argv[] {
  return list.filter(one => !sameArgv(one, argv))
}

type ErrorLike = { text?: unknown; result?: unknown }

// The error text of a failed tool call. The types name `text` for it, the error as
// the model reads it, and say `result` holds the stored error text. Both are
// strings, and nothing else is read.
export function errorText(ran: ErrorLike): string | undefined {
  if (typeof ran.text === 'string') return ran.text
  if (typeof ran.result === 'string') return ran.result

  return undefined
}

// The size of one argv in the state, counted as its JSON text.
export const MAX_ARGV_CHARS = 8192

const MAX_REASON_CHARS = 40

export function capReason(reason: string): string {
  return reason.length <= MAX_REASON_CHARS ? reason : `${reason.slice(0, MAX_REASON_CHARS)}…`
}

// Sets aside the commands too large to keep in the state. The caller notes them.
export function splitOversize(refusal: Refusal): { refusal: Refusal; oversize: Argv[] } {
  const isBig = (argv: Argv) => JSON.stringify(argv).length > MAX_ARGV_CHARS
  const oversize = refusal.argvs.filter(isBig)
  if (oversize.length === 0) return { refusal, oversize }

  return {
    refusal: { ...refusal, argvs: refusal.argvs.filter(argv => !isBig(argv)) },
    oversize,
  }
}
