import { expect, test } from 'bun:test'

import { DETAIL } from '../detail'
import { PROGRESS_KINDS } from '../run-progress/index'
import { describeCall, subagentsOf } from '../subagents'

const child = (id: string, created: number, busy?: number) => ({ id, time: { created, busy } })

test('a run lists the children started or sent back within it, oldest work first, eight at most', () => {
  const children = [
    child('before', 5, 9),
    child('revived', 5, 40),
    child('inside', 20),
    child('after', 60),
    child('left-again', 30, 70),
  ]
  expect(subagentsOf({ from: 10, to: 50 }, children, () => false).map(c => c.id)).toEqual(['inside', 'left-again', 'revived'])

  const many = Array.from({ length: 10 }, (_, i) => child(`c${i}`, 100 - i))
  expect(subagentsOf({ from: 0, to: Infinity }, many, () => false).map(c => c.id)).toEqual(
    ['c7', 'c6', 'c5', 'c4', 'c3', 'c2', 'c1', 'c0'])
})

test('running children are never cut, and take their places from the finished ones', () => {
  const many = Array.from({ length: 12 }, (_, i) => child(`c${i}`, i + 1))
  const listed = (running: string[]) =>
    subagentsOf({ from: 0, to: Infinity }, many, c => running.includes(c.id)).map(c => c.id)
  expect(listed(['c0'])).toEqual(['c0', 'c5', 'c6', 'c7', 'c8', 'c9', 'c10', 'c11'])
  expect(listed(many.slice(0, 9).map(c => c.id))).toEqual(many.slice(0, 9).map(c => c.id))
})

test('a call is described by what it touched', () => {
  expect(describeCall('read', { path: '/a/b/notes.md' })).toBe('read notes.md')
  expect(describeCall('read', { path: 'src/main.ts' })).toBe('read main.ts')
  expect(describeCall('shell', { command: 'cat a/b\nmake ci' })).toBe('shell cat a/b make ci')
  expect(describeCall('grep', { pattern: 'x'.repeat(41) })).toBe(`grep ${'x'.repeat(39)}…`)
  expect(describeCall('subagent', { description: 'review the diff' })).toBe('subagent review the diff')
  expect(describeCall('todowrite', { todos: [] })).toBe('todowrite')
})

test('every run kind has a panel', () => {
  expect(Object.keys(DETAIL).sort()).toEqual(PROGRESS_KINDS.map(k => k.name).sort())
})
