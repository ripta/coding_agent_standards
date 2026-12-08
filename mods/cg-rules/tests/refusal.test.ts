import { expect, test } from 'claude-code/testing'

import {
  MAX_ARGV_CHARS,
  MAX_DECLINED,
  capReason,
  dropDeclined,
  errorText,
  parseRefusal,
  recordDeclined,
  splitOversize,
} from '../hooks/refusal'
import type { Refusal } from '../hooks/refusal'
import * as t from './trailers'

function refusalOf(text: string): Refusal {
  const parsed = parseRefusal(text)
  if (parsed.kind !== 'refusal') throw new Error(`want a refusal, got ${parsed.kind}`)

  return parsed.refusal
}

test('a single decline parses', async () => {
  const refusal = refusalOf(t.DECLINED_ONE)
  expect(refusal.reason).toBe('declined')
  expect(refusal.isKnown).toBe(true)
  expect(refusal.argv).toEqual(['echo', 'hi'])
  expect(refusal.argvs).toEqual([['echo', 'hi']])
})

test('several declines keep command order, and argv is the first', async () => {
  const refusal = refusalOf(t.DECLINED_POOL_SEVERAL)
  expect(refusal.argvs).toEqual([['echo', 'a'], ['true', 'c']])
  expect(refusal.argv).toEqual(['echo', 'a'])

  expect(refusalOf(t.DECLINED_POOL_ONE).argvs).toEqual([['printf', 'b']])
})

test('only the last line is read, so a lookalike above is ignored', async () => {
  const refusal = refusalOf(t.LOOKALIKE_ABOVE)
  expect(refusal.reason).toBe('deny')
  expect(refusal.argvs).toEqual([['rm', '-rf', 'x']])

  const swapped = t.TRAILER_DENY + '\ncg-refusal: {"reason":"declined"}'
  expect(parseRefusal(swapped).kind).toBe('unsupported_version')
})

test('trailing blank lines and CRLF do not hide the trailer', async () => {
  expect(refusalOf(t.DECLINED_ONE + '\n\n').reason).toBe('declined')
  expect(refusalOf(t.DECLINED_ONE.replaceAll('\n', '\r\n') + '\r\n').reason).toBe('declined')
})

test('escapes in an argument decode to the typed command', async () => {
  const refusal = refusalOf(t.TRAILER_STALE_ESCAPES)
  expect(refusal.reason).toBe('stale')
  expect(refusal.argv).toEqual(['sh', '-c', 'a\nb "q" && c d'])
})

test('an empty argv is allowed by the contract', async () => {
  const refusal = refusalOf(t.TRAILER_INTERNAL_EMPTY)
  expect(refusal.argv).toEqual([])
  expect(refusal.argvs).toEqual([[]])
})

test('text without a trailer parses as none', async () => {
  expect(parseRefusal('cg_run refused: command matches a deny rule: x').kind).toBe('none')
  expect(parseRefusal('').kind).toBe('none')
  expect(parseRefusal('  cg-refusal: {}').kind).toBe('none')
})

test('a version other than 1 is unsupported', async () => {
  const parsed = parseRefusal(t.TRAILER_FUTURE_VERSION)
  expect(parsed.kind).toBe('unsupported_version')
  expect(parsed.kind === 'unsupported_version' && parsed.version).toBe(2)

  expect(parseRefusal('cg-refusal: {"reason":"declined","argv":[]}').kind).toBe('unsupported_version')
})

test('a trailer that is not the documented shape is malformed', async () => {
  const bad = [
    'cg-refusal: not json',
    'cg-refusal: []',
    'cg-refusal: {"version":1,"reason":"declined","argv":"echo"}',
    'cg-refusal: {"version":1,"reason":"declined","argv":["a"],"argvs":["a"]}',
    'cg-refusal: {"version":1,"reason":7,"argv":["a"]}',
  ]

  for (const line of bad) expect(parseRefusal(line).kind).toBe('malformed')
})

test('an unknown reason parses and is flagged as unknown', async () => {
  const refusal = refusalOf(t.TRAILER_UNKNOWN_REASON)
  expect(refusal.reason).toBe('quota')
  expect(refusal.isKnown).toBe(false)
})

test('a missing argvs falls back to argv', async () => {
  const refusal = refusalOf('cg-refusal: {"version":1,"reason":"declined","argv":["ls"]}')
  expect(refusal.argvs).toEqual([['ls']])
})

test('declines are recorded newest first, deduped, in command order', async () => {
  const first = recordDeclined([], refusalOf(t.DECLINED_POOL_SEVERAL))
  expect(first).toEqual([['echo', 'a'], ['true', 'c']])

  const second = recordDeclined(first, refusalOf(t.DECLINED_POOL_ONE))
  expect(second).toEqual([['printf', 'b'], ['echo', 'a'], ['true', 'c']])

  const again = recordDeclined(second, refusalOf(t.DECLINED_POOL_SEVERAL))
  expect(again).toEqual([['echo', 'a'], ['true', 'c'], ['printf', 'b']])
})

test('a repeat inside one refusal lists once', async () => {
  const refusal = refusalOf(
    'cg-refusal: {"version":1,"reason":"declined","argv":["a"],"argvs":[["a"],["b"],["a"]]}',
  )
  expect(recordDeclined([], refusal)).toEqual([['a'], ['b']])
})

test('only the declined reason is recorded', async () => {
  const stale = refusalOf(t.TRAILER_STALE_ESCAPES)
  const kept = [['x']]
  expect(recordDeclined(kept, stale)).toBe(kept)
  expect(recordDeclined(kept, refusalOf(t.LOOKALIKE_ABOVE))).toBe(kept)
  expect(recordDeclined(kept, refusalOf(t.TRAILER_UNKNOWN_REASON))).toBe(kept)
})

test('an empty argv is never recorded', async () => {
  const refusal = refusalOf('cg-refusal: {"version":1,"reason":"declined","argv":[],"argvs":[[]]}')
  expect(recordDeclined([], refusal)).toEqual([])
})

test('the list is bounded and keeps the newest', async () => {
  let list: string[][] = []
  for (let n = 0; n < MAX_DECLINED + 5; n += 1) {
    const line = `cg-refusal: {"version":1,"reason":"declined","argv":["c${n}"],"argvs":[["c${n}"]]}`
    list = recordDeclined(list, refusalOf(line))
  }

  expect(list).toHaveLength(MAX_DECLINED)
  expect(list[0]).toEqual([`c${MAX_DECLINED + 4}`])
  expect(list.at(-1)).toEqual(['c5'])
})

test('a declined command is dropped by content', async () => {
  const list = [['a'], ['b', 'c']]
  expect(dropDeclined(list, ['b', 'c'])).toEqual([['a']])
  expect(dropDeclined(list, ['b'])).toEqual(list)
})

// The types name `text` for the error and say `result` holds the stored error
// text, never a typed record. Those two are the only shapes read.
test('the error text is read from text, else from a string result', async () => {
  expect(errorText({ text: 'a' })).toBe('a')
  expect(errorText({ result: 'b' })).toBe('b')
  expect(errorText({ text: 'g', result: 'h' })).toBe('g')
  expect(errorText({ result: { text: 'f' } })).toBeUndefined()
  expect(errorText({ result: [{ type: 'text', text: 'c' }] })).toBeUndefined()
  expect(errorText({})).toBeUndefined()
})

test('an argv past the size cap is set aside, not recorded', async () => {
  const big = ['echo', 'x'.repeat(MAX_ARGV_CHARS)]
  const line = `cg-refusal: ${JSON.stringify({ version: 1, reason: 'declined', argv: big, argvs: [big, ['ls']] })}`
  const refusal = refusalOf(line)

  const split = splitOversize(refusal)
  expect(split.oversize).toEqual([big])
  expect(split.refusal.argvs).toEqual([['ls']])
  expect(recordDeclined([], split.refusal)).toEqual([['ls']])
})

test('a reason is capped before it is stored', async () => {
  expect(capReason('quota')).toBe('quota')
  const shown = capReason('r'.repeat(500))
  expect(shown.length).toBeLessThan(60)
  expect(shown.endsWith('…')).toBe(true)
})
