// The order of child listings, with each one answered by hand.
import { expect, test } from 'bun:test'

import { createChildren } from '../subagents'
import { settle } from './tui-host'

test('a listing older than a failed one is never accepted', async () => {
  type Listed = { id: string }[]
  const calls: { answer: (found: Listed) => void; fail: (error: Error) => void }[] = []
  const children = createChildren({
    list: () => new Promise<Listed>((answer, fail) => calls.push({ answer, fail })),
    onChange: () => {},
  })
  children.watch('root')
  children.reset()
  children.watch('root')
  calls[1]!.fail(new Error('boom'))
  await settle()

  children.watch('root')
  calls[0]!.answer([{ id: 'stale' }])
  await settle()
  expect(children.of('root')).toEqual([])

  calls[2]!.answer([{ id: 'fresh' }])
  await settle()
  expect(children.of('root')).toEqual([{ id: 'fresh' }])
})
