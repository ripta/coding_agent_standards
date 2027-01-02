import { expect, test } from 'bun:test'

import { rowCap, stackLines } from '../lines'
import type { Line } from '../lines'
import type { Band } from '../run-progress/band'

const band = (label: string, lines: string[] = []): Band => ({
  label,
  headline: 'headline',
  lines,
  chips: [{ id: 'chip', glyph: '●' }],
  focus: 0,
})
const textOf = (line: Line) => line.parts.map(p => p.text).join('')
const worker = { id: 'w', type: 'general', description: 'reads', isRunning: true }

test('the cap is a quarter of the terminal, between one row and eight', () => {
  expect([1, 8, 24, 31, 32, 200].map(rowCap)).toEqual([1, 2, 6, 7, 8, 8])
})

test('with more runs than rows, the ended ones drop out first, and the order stays', () => {
  const runs = [
    { band: band('one'), isRunning: false },
    { band: band('two'), isRunning: true },
    { band: band('three'), isRunning: true },
  ]
  const text = stackLines(runs, 60, 8).map(textOf)
  expect(text.length).toBe(2)
  expect(text[0]).toContain('two')
  expect(text[1]).toContain('three')
})

test('spare rows are dealt one at a time, in stack order', () => {
  const runs = [
    { band: band('one', ['a', 'b', 'c', 'd']), isRunning: true },
    { band: band('two'), isRunning: true },
  ]
  // Six rows: each gets its headline, and the spare ones alternate until the second band is full.
  const text = stackLines(runs, 60, 24, worker).map(textOf)
  expect(text.length).toBe(6)
  expect(text[0]).toContain('one')
  expect(text.slice(1, 4)).toEqual(['a', 'b', 'c'])
  expect(text[4]).toContain('two')
  expect(text[5]).toBe('●chip')
})

test('the subagent line goes to the first run still going', () => {
  const runs = [
    { band: band('one'), isRunning: false },
    { band: band('two'), isRunning: true },
  ]
  expect(stackLines(runs, 60, 60, worker).map(textOf)[4]).toBe('↳ general · reads')
})
