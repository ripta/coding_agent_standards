// Tests for engine.js's DOM-free logic: deck position, the URL hash, the key map, and overview moves.
//
// engine.js is a classic script that decks inline, so it is loaded here into a bare VM context, with no document. It
// must not touch the DOM at load time, and this file would fail to load it if it did. The DOM wiring in mountDeck is
// checked by building a deck and driving it in a browser, as html.md "Checking the rendered deck" says.
//
// Run: node engine.test.mjs
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const src = fs.readFileSync(path.join(here, 'engine.js'), 'utf8')

const ctx = {}
vm.createContext(ctx)
vm.runInContext(`${src}\n;globalThis.__engine = { createPosition, parseHash, formatHash, keyAction, overviewTarget };`, ctx)
const { createPosition, parseHash, formatHash, keyAction, overviewTarget } = ctx.__engine

let failures = 0

function test(name, fn) {
  try {
    fn()
    console.log(`ok - ${name}`)
  } catch (err) {
    failures += 1
    console.log(`not ok - ${name}\n  ${err.message.replace(/\n/g, '\n  ')}`)
  }
}

const at = (pos) => `${pos.slide}:${pos.step}`

test('next shows each step, then moves to the next slide with none shown', () => {
  const pos = createPosition([0, 2, 0])
  const seen = [at(pos)]
  const changes = []

  for (let i = 0; i < 5; i++) {
    changes.push(pos.next())
    seen.push(at(pos))
  }

  assert.deepEqual(seen, ['0:0', '1:0', '1:1', '1:2', '2:0', '2:0'])
  assert.deepEqual(changes, ['slide', 'step', 'step', 'slide', null])
})

// Stepping back retraces the talk. Landing on a slide with its steps hidden would make the presenter replay them.
test('prev hides steps, then returns to the previous slide fully shown', () => {
  const pos = createPosition([3, 1])
  pos.go(1, 1)

  const seen = []
  for (let i = 0; i < 6; i++) {
    pos.prev()
    seen.push(at(pos))
  }

  assert.deepEqual(seen, ['1:0', '0:3', '0:2', '0:1', '0:0', '0:0'])
})

test('go clamps the slide and the step', () => {
  const pos = createPosition([2, 4])

  pos.go(9, 1)
  assert.equal(at(pos), '1:1')

  pos.go(-3, Infinity)
  assert.equal(at(pos), '0:2')

  pos.go(1, -5)
  assert.equal(at(pos), '1:0')
})

test('the hash names a slide 1-based and rejects anything else', () => {
  assert.equal(formatHash(0), '#1')
  assert.equal(parseHash('#1', 5), 0)
  assert.equal(parseHash('#5', 5), 4)

  for (const bad of ['', '#', '#0', '#6', '#2.1', '#abc', '#-1', null]) {
    assert.equal(parseHash(bad, 5), null, `${bad} should not parse`)
  }
})

test('keys map to deck actions outside the overview', () => {
  const cases = {
    ArrowRight: 'next', ' ': 'next', Enter: 'next', PageDown: 'next', ArrowDown: 'next',
    ArrowLeft: 'prev', Backspace: 'prev', PageUp: 'prev', ArrowUp: 'prev',
    Home: 'first', End: 'last', o: 'overview-open', O: 'overview-open', s: 'notes', f: 'fullscreen', x: null,
  }

  for (const [key, action] of Object.entries(cases)) assert.equal(keyAction(key, false), action, key)
})

// Enter and space must reach the focused thumbnail's click. Mapping them to next would advance the hidden deck.
test('inside the overview, arrows move and Enter and space pass through', () => {
  assert.equal(keyAction('ArrowDown', true), 'overview-down')
  assert.equal(keyAction('Escape', true), 'overview-close')
  assert.equal(keyAction('o', true), 'overview-close')
  assert.equal(keyAction('Enter', true), null)
  assert.equal(keyAction(' ', true), null)
  assert.equal(keyAction('s', true), null)
})

test('overview moves step by columns and stop at the ends', () => {
  assert.equal(overviewTarget(1, 'down', 3, 8), 4)
  assert.equal(overviewTarget(6, 'down', 3, 8), 7)
  assert.equal(overviewTarget(1, 'up', 3, 8), 0)
  assert.equal(overviewTarget(0, 'left', 3, 8), 0)
  assert.equal(overviewTarget(7, 'right', 3, 8), 7)
})

if (failures) {
  console.log(`\n${failures} failed`)
  process.exit(1)
}
