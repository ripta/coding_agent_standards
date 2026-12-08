import { expect, test } from 'claude-code/testing'
import type { Engine, TestBody } from 'claude-code/testing'

type On = Parameters<TestBody>[1]

import { PANE } from '../hooks/register'
import { RESTART_NOTICE } from '../hooks/pane'
import * as cap from './captured'
import * as old from './oldcg'
import * as t from './trailers'

type Answer = cap.Captured | 'missing'
type Answerer = (argv: readonly string[]) => Answer

const ROOT = '/work/app'

const PANE_INPUT = {
  plugin: 'cg-rules',
  component: 'Pane',
  requestId: PANE,
  surface: 'terminal',
  viewport: { columns: 120, rows: 40 },
  props: {
    title: 'cg rules',
    isFocused: true,
    bodyColumns: 110,
    placement: 'inline',
    scroll: { offset: 0, bodyRows: 30 },
    view: {},
  },
} as const

// Stands for the engine and for cg. Every `cg` the mod runs lands in `calls`.
function boot(on: On, answer: Answerer) {
  const calls: string[][] = []
  const opened: string[] = []

  on('command.register', () => ({ value: { command: 'cg-rules' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('ui.open', (_, e) => {
    opened.push(e.id)

    return { value: { isPlaced: true } }
  })
  on('process.run', (_, e) => {
    calls.push([...e.argv])
    const got = answer(e.argv)
    if (got === 'missing') return { deny: 'spawn cg ENOENT' }

    return {
      value: {
        exitCode: got.code,
        stdout: typeof got.stdout === 'string' ? got.stdout : JSON.stringify(got.stdout),
        stderr: got.stderr,
        isStdoutTruncated: false,
        isStderrTruncated: false,
      },
    }
  })

  return { calls, opened }
}

function byVerb(table: Record<string, Answer | Answer[]>): Answerer {
  const seen: Record<string, number> = {}

  return argv => {
    const verb = argv[2] ?? ''
    const entry = table[verb]
    if (entry === undefined) return cap.lsFull
    if (!Array.isArray(entry)) return entry

    const at = seen[verb] ?? 0
    seen[verb] = at + 1

    return entry[Math.min(at, entry.length - 1)] ?? cap.lsFull
  }
}

const rmCalls = (calls: string[][]) => calls.filter(argv => argv[2] === 'rm')
const addCalls = (calls: string[][]) => calls.filter(argv => argv[2] === 'add')

async function open($: Engine) {
  await $.session.start({ cwd: ROOT, surface: 'terminal', isInteractive: true })
  await $.command.run({
    command: 'cg-rules',
    args: '',
    origin: { kind: 'plugin', name: 'test' },
    presentation: { isFullscreen: false, columns: 120 },
  })

  return $.ui.mount(PANE_INPUT)
}

test('the command opens the pane and lists rules by layer and section', async ($, on) => {
  const { calls, opened } = boot(on, byVerb({}))
  const ui = await open($)

  expect(opened).toEqual([PANE])
  expect(calls[0]).toEqual(['cg', 'rule', 'ls', '-o', 'json', '--project-root', ROOT])

  expect(await ui.find({ type: 'Text', text: 'built-in (read-only)' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'global' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'project' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /prefix: git status/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /prefix: sh$/ })).toBeDefined()

  await ui.unmount()
})

test('a file rule has a remove control and a built-in does not', async ($, on) => {
  const { calls } = boot(on, byVerb({ rm: cap.rmRemoved }))
  const ui = await open($)

  expect(await ui.find({ key: 'rm-builtin-deny-0' })).toBeUndefined()
  expect(await ui.find({ key: 'rm-global-allow-0' })).toBeDefined()

  await ui.press({ key: 'rm-project-allow-0' })
  expect(rmCalls(calls)).toEqual([
    [
      'cg', 'rule', 'rm', 'allow', '--kind', 'prefix',
      '-o', 'json', '--project-root', ROOT, '--', 'git', 'status',
    ],
  ])
  await ui.unmount()
})

test('removing from the global layer passes --global', async ($, on) => {
  const { calls } = boot(on, byVerb({ rm: cap.rmRemoved }))
  const ui = await open($)

  await ui.press({ key: 'rm-global-allow-0' })
  expect(rmCalls(calls)[0]).toContain('--global')
  await ui.unmount()
})

test('an add from the form builds the argv and leaves a restart notice that stays', async ($, on) => {
  const { calls } = boot(on, byVerb({ add: [cap.addAdded, cap.addUnchanged] }))
  const ui = await open($)

  expect(await ui.find({ type: 'Text', text: RESTART_NOTICE })).toBeUndefined()

  await ui.select({ key: 'form-section', value: 'deny' })
  await ui.input({ key: 'form-text', text: 'go test', kind: 'change' })
  await ui.input({ key: 'form-message', text: 'use make test', kind: 'change' })
  await ui.press({ key: 'add-rule' })

  expect(addCalls(calls)[0]).toEqual([
    'cg', 'rule', 'add', 'deny', '--kind', 'prefix', '--message', 'use make test',
    '-o', 'json', '--project-root', ROOT, '--', 'go', 'test',
  ])
  expect(await ui.find({ type: 'Text', text: RESTART_NOTICE })).toBeDefined()

  await ui.input({ key: 'form-text', text: 'go test', kind: 'change' })
  await ui.press({ key: 'add-rule' })
  expect(await ui.find({ type: 'Text', text: /Already present/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: RESTART_NOTICE })).toBeDefined()

  await ui.unmount()
})

test('a rule with a field cg rejects shows the reason', async ($, on) => {
  boot(on, byVerb({ add: cap.addInvalid }))
  const ui = await open($)

  await ui.input({ key: 'form-text', text: 'ls', kind: 'change' })
  await ui.press({ key: 'add-rule' })

  expect(await ui.find({ type: 'Text', text: 'cg rejected the rule' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /message is not valid on an allow rule/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: RESTART_NOTICE })).toBeUndefined()
  await ui.unmount()
})

test('an empty form is refused before cg runs', async ($, on) => {
  const { calls } = boot(on, byVerb({}))
  const ui = await open($)

  await ui.press({ key: 'add-rule' })
  expect(addCalls(calls)).toHaveLength(0)
  expect(await ui.find({ type: 'Text', text: /Enter the command tokens/ })).toBeDefined()
  await ui.unmount()
})

test('a conflict offers replace, and replace passes --replace', async ($, on) => {
  const { calls } = boot(on, byVerb({ add: [cap.addConflict, cap.addReplaced] }))
  const ui = await open($)

  await ui.select({ key: 'form-section', value: 'deny' })
  await ui.input({ key: 'form-text', text: 'go test', kind: 'change' })
  await ui.input({ key: 'form-message', text: 'other', kind: 'change' })
  await ui.press({ key: 'add-rule' })

  expect(await ui.find({ type: 'Text', text: 'The rule already exists with other fields' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Existing: .*use make test/ })).toBeDefined()
  expect(await ui.find({ key: 'replace' })).toBeDefined()

  await ui.press({ key: 'replace' })
  expect(addCalls(calls)[1]).toContain('--replace')
  expect(await ui.find({ key: 'replace' })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: RESTART_NOTICE })).toBeDefined()
  await ui.unmount()
})

test('keeping the existing rule drops the held replace', async ($, on) => {
  const { calls } = boot(on, byVerb({ add: cap.addConflict }))
  const ui = await open($)

  await ui.input({ key: 'form-text', text: 'go test', kind: 'change' })
  await ui.press({ key: 'add-rule' })
  await ui.press({ key: 'keep' })

  expect(await ui.find({ key: 'replace' })).toBeUndefined()
  expect(addCalls(calls)).toHaveLength(1)
  await ui.unmount()
})

test('not_found names where the rule is', async ($, on) => {
  boot(on, byVerb({ rm: cap.rmBuiltin }))
  const ui = await open($)

  await ui.press({ key: 'rm-project-allow-0' })
  expect(await ui.find({ type: 'Text', text: 'No such rule' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /the built-in deny set/ })).toBeDefined()
  await ui.unmount()
})

test('warnings show beside the result', async ($, on) => {
  boot(on, byVerb({ add: cap.addWarning }))
  const ui = await open($)

  await ui.input({ key: 'form-text', text: 'nice -n', kind: 'change' })
  await ui.press({ key: 'add-rule' })
  expect(await ui.find({ type: 'Text', text: /warning: .*ends on a bare flag/ })).toBeDefined()
  await ui.unmount()
})

test('a declined cg_run is listed and one click denies it in the project', async ($, on) => {
  const { calls } = boot(on, byVerb({ add: cap.addAdded }))
  on('tool.call', () => ({ isError: true, result: t.DECLINED_ONE, text: t.DECLINED_ONE }))

  const ui = await open($)
  expect(await ui.find({ type: 'Text', text: /No declined/ })).toBeDefined()

  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['echo', 'hi'] })
  expect(await ui.find({ type: 'Text', text: 'echo hi' })).toBeDefined()

  await ui.press({ key: 'deny-0' })
  expect(addCalls(calls)[0]).toEqual([
    'cg', 'rule', 'add', 'deny', '--kind', 'exact',
    '-o', 'json', '--project-root', ROOT, '--', 'echo', 'hi',
  ])
  expect(await ui.find({ type: 'Text', text: /^echo hi$/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /No declined/ })).toBeDefined()
  await ui.unmount()
})

test('the deny layer can be switched to global before the click', async ($, on) => {
  const { calls } = boot(on, byVerb({ add: cap.addGlobal }))
  on('tool.call', () => ({ isError: true, result: t.DECLINED_ONE, text: t.DECLINED_ONE }))

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['echo', 'hi'] })
  await ui.select({ key: 'deny-layer', value: 'global' })
  await ui.press({ key: 'deny-0' })

  expect(addCalls(calls)[0]).toContain('--global')
  await ui.unmount()
})

test('a failed one-click deny keeps the entry', async ($, on) => {
  boot(on, byVerb({ add: cap.addInvalid }))
  on('tool.call', () => ({ isError: true, result: t.DECLINED_ONE, text: t.DECLINED_ONE }))

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['echo', 'hi'] })
  await ui.press({ key: 'deny-0' })

  expect(await ui.find({ type: 'Text', text: 'echo hi' })).toBeDefined()
  await ui.unmount()
})

test('cg_run_many records every declined command, newest first', async ($, on) => {
  boot(on, byVerb({}))
  const answers = [t.DECLINED_ONE, t.DECLINED_POOL_SEVERAL]
  on('tool.call', () => {
    const text = answers.shift() ?? ''

    return { isError: true, result: text, text }
  })

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['echo', 'hi'] })
  await $.tool.call({ tool: 'mcp__cg__cg_run_many', commands: [] })

  const rows = await ui.findAll({ type: 'Text', text: /^(echo hi|echo a|true c)$/ })
  expect(rows.map(row => row.text)).toEqual(['echo a', 'true c', 'echo hi'])
  await ui.unmount()
})

test('a refusal for another reason adds nothing to the declined list', async ($, on) => {
  boot(on, byVerb({}))
  on('tool.call', () => ({ isError: true, result: t.LOOKALIKE_ABOVE, text: t.LOOKALIKE_ABOVE }))

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['rm', '-rf', 'x'] })

  expect(await ui.find({ type: 'Text', text: /No declined/ })).toBeDefined()
  await ui.unmount()
})

test('a successful call whose output ends in a trailer line is not read', async ($, on) => {
  boot(on, byVerb({}))
  on('tool.call', () => ({ result: t.DECLINED_ONE, text: t.DECLINED_ONE }))

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['cat', 'notes'] })

  expect(await ui.find({ type: 'Text', text: /No declined/ })).toBeDefined()
  await ui.unmount()
})

test('a tool that is not a cg run tool is not read', async ($, on) => {
  boot(on, byVerb({}))
  on('tool.call', () => ({ isError: true, result: t.DECLINED_ONE, text: t.DECLINED_ONE }))

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_list' })

  expect(await ui.find({ type: 'Text', text: /No declined/ })).toBeDefined()
  await ui.unmount()
})

test('an unknown reason shows as unclassified', async ($, on) => {
  boot(on, byVerb({}))
  on('tool.call', () => ({
    isError: true,
    result: t.TRAILER_UNKNOWN_REASON,
    text: t.TRAILER_UNKNOWN_REASON,
  }))

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['git', 'push'] })

  expect(await ui.find({ type: 'Text', text: /Refusals not listed.*: quota\./ })).toBeDefined()
  await ui.unmount()
})

test('a trailer version other than 1 tells the user to update', async ($, on) => {
  boot(on, byVerb({}))
  on('tool.call', () => ({
    isError: true,
    result: t.TRAILER_FUTURE_VERSION,
    text: t.TRAILER_FUTURE_VERSION,
  }))

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['git', 'push'] })

  expect(await ui.find({ type: 'Text', text: 'Version mismatch' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Update cg or the cg-rules mod/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /No declined/ })).toBeDefined()
  await ui.unmount()
})

test('cg missing from the PATH is explained in the pane', async ($, on) => {
  boot(on, () => 'missing')
  const ui = await open($)

  expect(await ui.find({ type: 'Text', text: 'cg is not available' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Install cg/ })).toBeDefined()
  await ui.unmount()
})

test('a cg with no rule command is explained in the pane', async ($, on) => {
  boot(on, () => old.oldShorthand)
  const ui = await open($)

  expect(await ui.find({ type: 'Text', text: 'The installed cg is too old' })).toBeDefined()
  await ui.unmount()
})

test('non-JSON output and exit 2 are explained in the pane', async ($, on) => {
  boot(on, () => ({ code: 0, stdout: 'hello', stderr: '' }))
  const garbled = await open($)
  expect(await garbled.find({ type: 'Text', text: 'Unreadable output from cg' })).toBeDefined()
  await garbled.unmount()
})

test('exit 2 shows what cg said', async ($, on) => {
  boot(on, () => cap.lsBadroot)
  const ui = await open($)

  expect(await ui.find({ type: 'Text', text: 'cg refused the call' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /no such file or directory/ })).toBeDefined()
  await ui.unmount()
})

function declinedAs(on: On, argvs: string[][]) {
  const line = JSON.stringify({ version: 1, reason: 'declined', argv: argvs[0], argvs })
  const text = `cg_run_many refused: declined\ncg-refusal: ${line}`
  on('tool.call', () => ({ isError: true, result: text, text }))
}

test('a mod loaded mid-session asks the session for its directory', async ($, on) => {
  const { calls } = boot(on, byVerb({}))
  on('session.cwd', () => ({ value: '/from/session' }))

  await $.command.run({
    command: 'cg-rules',
    args: '',
    origin: { kind: 'plugin', name: 'test' },
    presentation: { isFullscreen: false, columns: 120 },
  })

  expect(calls[0]).toEqual(['cg', 'rule', 'ls', '-o', 'json', '--project-root', '/from/session'])
  expect(calls.some(argv => argv[0] === 'pwd')).toBe(false)
})

test('the file each layer writes is shown before any write', async ($, on) => {
  boot(on, byVerb({}))
  const ui = await open($)

  const shown = await ui.findAll({ type: 'Text', text: /Writes to .*\/fixture\/project\/\.cg\.yaml/ })
  expect(shown).toHaveLength(2)

  await ui.select({ key: 'deny-layer', value: 'global' })
  expect(await ui.find({ type: 'Text', text: /Writes to .*\/fixture\/home\/\.config\/cg\/approve\.yaml/ })).toBeDefined()
  await ui.unmount()
})

test('an unbalanced quote in the form sends nothing', async ($, on) => {
  const { calls } = boot(on, byVerb({}))
  const ui = await open($)

  await ui.input({ key: 'form-text', text: 'echo "a b', kind: 'change' })
  await ui.press({ key: 'add-rule' })

  expect(addCalls(calls)).toHaveLength(0)
  expect(await ui.find({ type: 'Text', text: /quote/ })).toBeDefined()
  await ui.unmount()
})

test('the replace prompt names both rules from the held request, not the form', async ($, on) => {
  const { calls } = boot(on, byVerb({ add: [cap.addConflict, cap.addReplaced] }))
  const ui = await open($)

  await ui.select({ key: 'form-section', value: 'deny' })
  await ui.input({ key: 'form-text', text: 'go test', kind: 'change' })
  await ui.input({ key: 'form-message', text: 'other', kind: 'change' })
  await ui.press({ key: 'add-rule' })

  await ui.input({ key: 'form-text', text: 'something else', kind: 'change' })
  await ui.select({ key: 'form-section', value: 'allow' })

  expect(await ui.find({ type: 'Text', text: /^Replace: .*use make test/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^With: .*message: other/ })).toBeDefined()

  await ui.press({ key: 'replace' })
  expect(addCalls(calls)[1]).toEqual([
    'cg', 'rule', 'add', 'deny', '--kind', 'prefix', '--replace', '--message', 'other',
    '-o', 'json', '--project-root', ROOT, '--', 'go', 'test',
  ])
  await ui.unmount()
})

test('a declined row shows the quoting that tells tokens apart', async ($, on) => {
  boot(on, byVerb({}))
  declinedAs(on, [['git', 'status'], ['git status'], ['echo', 'a\nb']])

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run_many', commands: [] })

  expect(await ui.find({ type: 'Text', text: /^git status$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^"git status"$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^echo "a\\nb"$/ })).toBeDefined()
  await ui.unmount()
})

test('a long declined row is cut for display and the deny still uses the whole argv', async ($, on) => {
  const { calls } = boot(on, byVerb({ add: cap.addAdded }))
  const long = 'x'.repeat(300)
  declinedAs(on, [['echo', long]])

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['echo', long] })

  const row = await ui.find({ type: 'Text', text: /^echo x+…$/ })
  expect(row).toBeDefined()
  expect((row?.text ?? '').length).toBeLessThan(200)

  await ui.press({ key: 'deny-0' })
  expect(addCalls(calls)[0]?.slice(-2)).toEqual(['echo', long])
  await ui.unmount()
})

test('an argv past the size cap is not listed and shows as a note', async ($, on) => {
  boot(on, byVerb({}))
  declinedAs(on, [['echo', 'y'.repeat(20000)], ['ls']])

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run_many', commands: [] })

  expect(await ui.find({ type: 'Text', text: /^ls$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /too large to list/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /y{50}/ })).toBeUndefined()
  await ui.unmount()
})

test('a malformed trailer reaches the unclassified notes', async ($, on) => {
  boot(on, byVerb({}))
  const text = 'cg_run refused: x\ncg-refusal: {not json'
  on('tool.call', () => ({ isError: true, result: text, text }))

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['git', 'push'] })

  expect(await ui.find({ type: 'Text', text: /unreadable cg-refusal line/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /No declined/ })).toBeDefined()
  await ui.unmount()
})

test('the advanced fields start collapsed and follow the kind and section', async ($, on) => {
  boot(on, byVerb({}))
  const ui = await open($)

  expect(await ui.find({ key: 'form-advanced' })).toBeDefined()
  expect(await ui.find({ key: 'form-envs' })).toBeUndefined()
  expect(await ui.find({ key: 'form-basename' })).toBeUndefined()

  await ui.press({ key: 'form-advanced' })
  expect(await ui.find({ key: 'form-envs' })).toBeDefined()
  expect(await ui.find({ key: 'form-sandbox' })).toBeDefined()
  expect(await ui.find({ key: 'form-basename' })).toBeUndefined()

  await ui.select({ key: 'form-kind', value: 'glob' })
  expect(await ui.find({ key: 'form-basename' })).toBeDefined()

  await ui.select({ key: 'form-section', value: 'deny' })
  expect(await ui.find({ key: 'form-envs' })).toBeUndefined()
  expect(await ui.find({ key: 'form-sandbox' })).toBeUndefined()
  expect(await ui.find({ key: 'form-basename' })).toBeDefined()
  await ui.unmount()
})

test('the form adds a global allow glob as basename with envs and a sandbox', async ($, on) => {
  const { calls } = boot(on, byVerb({ add: cap.addGlobal }))
  const ui = await open($)

  await ui.select({ key: 'form-layer', value: 'global' })
  await ui.select({ key: 'form-kind', value: 'glob' })
  await ui.press({ key: 'form-advanced' })
  await ui.select({ key: 'form-basename', value: 'yes' })
  await ui.input({ key: 'form-envs', text: 'A, B', kind: 'change' })
  await ui.input({ key: 'form-sandbox', text: 'tight', kind: 'change' })
  await ui.input({ key: 'form-text', text: 'git *', kind: 'change' })
  await ui.press({ key: 'add-rule' })

  expect(addCalls(calls)[0]).toEqual([
    'cg', 'rule', 'add', 'allow', '--kind', 'glob', '--global', '--as-basename',
    '--permit-unsafe-env', 'A', '--permit-unsafe-env', 'B', '--sandbox', 'tight',
    '-o', 'json', '--project-root', ROOT, '--', 'git *',
  ])
  await ui.unmount()
})

test('a replace from the form carries every advanced field', async ($, on) => {
  const { calls } = boot(on, byVerb({ add: [cap.addConflict, cap.addReplaced] }))
  const ui = await open($)

  await ui.select({ key: 'form-kind', value: 'glob' })
  await ui.press({ key: 'form-advanced' })
  await ui.select({ key: 'form-basename', value: 'yes' })
  await ui.input({ key: 'form-envs', text: 'A', kind: 'change' })
  await ui.input({ key: 'form-text', text: 'make *', kind: 'change' })
  await ui.press({ key: 'add-rule' })
  await ui.press({ key: 'replace' })

  expect(addCalls(calls)[1]).toEqual([
    'cg', 'rule', 'add', 'allow', '--kind', 'glob', '--replace', '--as-basename',
    '--permit-unsafe-env', 'A', '-o', 'json', '--project-root', ROOT, '--', 'make *',
  ])
  await ui.unmount()
})

test('an escape sequence in an argv or a rule message shows escaped, and the deny keeps the bytes', async ($, on) => {
  const { calls } = boot(on, byVerb({ add: cap.addAdded }))
  const raw = 'x\u001b[2Ky'
  declinedAs(on, [['echo', raw]])

  const ui = await open($)
  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['echo', raw] })

  expect(await ui.find({ type: 'Text', text: 'echo x\\u001b[2Ky' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /\u001b/ })).toBeUndefined()

  await ui.press({ key: 'deny-0' })
  expect(addCalls(calls)[0]?.slice(-2)).toEqual(['echo', raw])
  await ui.unmount()
})

test('a rule message with an escape sequence shows escaped', async ($, on) => {
  const bad = {
    ...(cap.lsFull.stdout as { rules: { rule: { message?: string } }[] }),
  }
  const rules = bad.rules.map((entry, at) =>
    at === 0 ? { ...entry, rule: { ...entry.rule, message: 'm\u001b[31m\u202eevil' } } : entry,
  )

  boot(on, () => ({ ...cap.lsFull, stdout: JSON.stringify({ ...bad, rules }) }))
  const ui = await open($)

  expect(await ui.find({ type: 'Text', text: /message: m\\u001b\[31m\\u202eevil/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /[\u001b\u202e]/ })).toBeUndefined()
  await ui.unmount()
})

test('an empty declined list says why it may stay empty', async ($, on) => {
  boot(on, byVerb({}))
  declinedAs(on, [['ls']])
  const ui = await open($)

  expect(await ui.find({ type: 'Text', text: /cg-refusal: line/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /restart cg mcp/ })).toBeDefined()

  await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['ls'] })
  expect(await ui.find({ type: 'Text', text: /restart cg mcp/ })).toBeUndefined()
  await ui.unmount()
})

test('a failing state write never changes the tool call result', async ($, on) => {
  boot(on, byVerb({}))
  on('tool.call', () => ({ isError: true, result: t.DECLINED_ONE, text: t.DECLINED_ONE }))

  on('state.set', () => {
    throw new Error('disk full')
  })

  const ran = await $.tool.call({ tool: 'mcp__cg__cg_run', command: ['echo', 'hi'] })
  expect(ran.isError).toBe(true)
  expect(ran.text).toBe(t.DECLINED_ONE)
})

test('an ls with another version tells the user to update', async ($, on) => {
  boot(on, () => ({
    code: 0,
    stdout: JSON.stringify({ ...(cap.lsEmpty.stdout as object), version: 2 }),
    stderr: '',
  }))
  const ui = await open($)

  expect(await ui.find({ type: 'Text', text: 'Version mismatch' })).toBeDefined()
  await ui.unmount()
})
