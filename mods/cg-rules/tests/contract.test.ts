import { expect, test } from 'claude-code/testing'

import type { Rule } from '../types'
import {
  decodeLs,
  decodeWrite,
  denyExact,
  displayArgv,
  formatArgv,
  formatRule,
  groupRules,
  readLs,
  readWrite,
  ruleArgv,
  ruleFromForm,
  safe,
  splitTokens,
} from '../hooks/contract'
import type { Run } from '../hooks/contract'
import type { Form } from '../types'
import * as cap from './captured'
import * as old from './oldcg'

const EMPTY_FORM: Form = {
  layer: 'project',
  section: 'allow',
  kind: 'prefix',
  text: '',
  message: '',
  isAdvanced: false,
  asBasename: false,
  envs: '',
  sandbox: '',
}

const text = (value: unknown) => JSON.stringify(value)

function run(stdout: string, stderr = '', exitCode = 0): Run {
  return { exitCode, stdout, stderr }
}

function asRun(c: cap.Captured): Run {
  return run(typeof c.stdout === 'string' ? c.stdout : text(c.stdout), c.stderr, c.code)
}

// Reads an argv back into a rule with the README's flag mapping, written apart
// from the builder so the two can disagree.
function ruleOfArgv(argv: string[]) {
  const dash = argv.indexOf('--')
  const flags = argv.slice(0, dash)
  const payload = argv.slice(dash + 1)
  const rule: Rule = { kind: flags[flags.indexOf('--kind') + 1] ?? '' }

  if (rule.kind === 'glob' || rule.kind === 'regex') rule.pattern = payload[0]
  else rule.tokens = payload

  flags.forEach((flag, at) => {
    if (flag === '--message') rule.message = flags[at + 1]
    if (flag === '--as-basename') rule.as_basename = true
    if (flag === '--sandbox') rule.sandbox = flags[at + 1]
    if (flag === '--permit-unsafe-env') {
      rule.permit_unsafe_envs = [...(rule.permit_unsafe_envs ?? []), flags[at + 1] ?? '']
    }
  })

  return { rule, section: flags[3], isGlobal: flags.includes('--global') }
}

test('ls decodes with and without file rules', async () => {
  const empty = decodeLs(text(cap.lsEmpty.stdout))
  expect(empty.ok).toBe(true)
  if (!empty.ok) return
  expect(empty.value.rules.every(one => one.layer === 'builtin')).toBe(true)
  expect(empty.value.files.find(one => one.layer === 'global')?.state).toBe('absent')

  const full = decodeLs(text(cap.lsFull.stdout))
  expect(full.ok).toBe(true)
  if (!full.ok) return
  expect(full.value.paths.global).toBe('/fixture/home/.config/cg/approve.yaml')
  expect(full.value.rules.filter(one => one.layer === 'project')).toHaveLength(5)
  expect(full.value.rules.filter(one => one.layer === 'global')).toHaveLength(1)
})

test('ls groups by layer then section, built-ins first', async () => {
  const full = decodeLs(text(cap.lsFull.stdout))
  if (!full.ok) throw new Error('fixture did not decode')

  const groups = groupRules(full.value.rules)
  expect(groups.map(one => one.layer)).toEqual(['builtin', 'global', 'project'])
  expect(groups[2]?.sections.map(one => one.section)).toEqual(['deny', 'allow', 'restrict'])
  expect(groups[2]?.sections[1]?.rules).toHaveLength(3)
})

test('a payload version other than 1 is refused', async () => {
  const mutate = (version: unknown) => ({ ...(cap.lsEmpty.stdout as object), version })

  for (const version of [2, 0, '1', undefined]) {
    const decoded = decodeLs(text(mutate(version)))
    expect(decoded.ok).toBe(false)
    if (decoded.ok) return
    expect(decoded.problem.code).toBe('unsupported_version')
    expect(decoded.problem.message).toMatch(/Update cg or the cg-rules mod/)
  }

  const write = decodeWrite(text({ ...(cap.addAdded.stdout as object), version: 2 }))
  expect(write.ok ? '' : write.problem.code).toBe('unsupported_version')

  const refusal = decodeWrite(text({ ...(cap.addConflict.stdout as object), version: 2 }))
  expect(refusal.ok ? '' : refusal.problem.code).toBe('unsupported_version')
})

test('unknown fields are ignored', async () => {
  const noisy = { ...(cap.addAdded.stdout as object), future: { a: 1 } }
  const decoded = decodeWrite(text(noisy))
  expect(decoded.ok).toBe(true)

  const ls = decodeLs(text({ ...(cap.lsEmpty.stdout as object), extra: [1] }))
  expect(ls.ok).toBe(true)
})

test('each write outcome decodes', async () => {
  const cases = [
    [cap.addAdded, 'added', true, 0],
    [cap.addUnchanged, 'unchanged', false, 0],
    [cap.addReplaced, 'replaced', true, 1],
    [cap.rmRemoved, 'removed', true, 1],
  ] as const

  for (const [fixture, outcome, restart, count] of cases) {
    const decoded = readWrite(asRun(fixture))
    expect(decoded.ok).toBe(true)
    if (!decoded.ok) return
    expect(decoded.value.outcome).toBe(outcome)
    expect(decoded.value.restart_required).toBe(restart)
    expect(decoded.value.count).toBe(count)
  }
})

test('warnings come through on a successful add', async () => {
  const decoded = readWrite(asRun(cap.addWarning))
  expect(decoded.ok).toBe(true)
  if (!decoded.ok) return
  expect(decoded.value.warnings).toHaveLength(1)
  expect(decoded.value.warnings[0]).toMatch(/ends on a bare flag/)
})

test('a conflict carries the existing rule', async () => {
  const decoded = readWrite(asRun(cap.addConflict))
  expect(decoded.ok).toBe(false)
  if (decoded.ok) return
  expect(decoded.problem.code).toBe('conflict')
  expect(decoded.problem.existing?.message).toBe('use make test')
})

test('not_found names where the rule is, a built-in included', async () => {
  const builtin = readWrite(asRun(cap.rmBuiltin))
  if (builtin.ok) throw new Error('want a refusal')
  expect(builtin.problem.code).toBe('not_found')
  expect(builtin.problem.elsewhere).toEqual([{ layer: 'builtin', section: 'deny' }])

  const elsewhere = readWrite(asRun(cap.rmElsewhere))
  if (elsewhere.ok) throw new Error('want a refusal')
  expect(elsewhere.problem.elsewhere).toEqual([{ layer: 'project', section: 'deny' }])

  const plain = readWrite(asRun(cap.rmNotfound))
  if (plain.ok) throw new Error('want a refusal')
  expect(plain.problem.elsewhere).toBeUndefined()
})

test('invalid carries cg message', async () => {
  const decoded = readWrite(asRun(cap.addInvalid))
  if (decoded.ok) throw new Error('want a refusal')
  expect(decoded.problem.code).toBe('invalid')
  expect(decoded.problem.message).toMatch(/message is not valid on an allow rule/)
})

// No cg run produces these two without a second process holding the lock or a
// failing disk, so the payloads follow the README's refusal object.
test('lock_timeout and failed decode, and an unknown code is unclassified', async () => {
  const refusal = (code: string) =>
    text({
      version: 1,
      error: { code, message: 'trouble' },
      layer: 'project',
      section: 'allow',
      path: '/p/.cg.yaml',
      rule: { kind: 'prefix', tokens: ['ls'] },
    })

  for (const code of ['lock_timeout', 'failed']) {
    const decoded = decodeWrite(refusal(code))
    if (decoded.ok) throw new Error('want a refusal')
    expect(decoded.problem.code).toBe(code)
    expect(decoded.problem.path).toBe('/p/.cg.yaml')
  }

  const odd = decodeWrite(refusal('quota'))
  if (odd.ok) throw new Error('want a refusal')
  expect(odd.problem.code).toBe('unclassified')
  expect(odd.problem.message).toMatch(/"quota"/)
})

test('exit 2 shows the cg message and points at lint', async () => {
  const decoded = readLs(asRun(cap.lsBadroot))
  if (decoded.ok) throw new Error('want a problem')
  expect(decoded.problem.code).toBe('usage')
  expect(decoded.problem.message).toMatch(/project root: stat/)
  expect(decoded.problem.message).toMatch(/cg lint/)
})

test('a cg with no rule command is reported as too old, whatever it trips on first', async () => {
  for (const fixture of [old.oldShorthand, old.oldLongFlag, old.oldCommand]) {
    for (const read of [readLs, readWrite]) {
      const decoded = read(asRun(fixture))
      if (decoded.ok) throw new Error('want a problem')
      expect(decoded.problem.code).toBe('old_cg')
      expect(decoded.problem.message).toMatch(/Update cg/)
    }
  }
})

test('a flag error with output on stdout is not read as an old cg', async () => {
  const decoded = readLs(run('not json', 'Error: unknown flag: --x\n', 1))
  if (decoded.ok) throw new Error('want a problem')
  expect(decoded.problem.code).toBe('not_json')
})

test('output that is not JSON is reported', async () => {
  const garbled = readWrite(run('hello there', '', 0))
  if (garbled.ok) throw new Error('want a problem')
  expect(garbled.problem.code).toBe('not_json')

  const silent = readLs(run('', 'boom\n', 1))
  if (silent.ok) throw new Error('want a problem')
  expect(silent.problem.code).toBe('not_json')
  expect(silent.problem.message).toMatch(/exit 1/)

  const array = decodeLs('[1,2]')
  expect(array.ok ? '' : array.problem.code).toBe('not_json')
})

test('a payload missing fields the mod needs is reported', async () => {
  const decoded = decodeLs(text({ version: 1, rules: [] }))
  if (decoded.ok) throw new Error('want a problem')
  expect(decoded.problem.message).toMatch(/missing fields/)
})

test('the argv follows the README mapping exactly', async () => {
  const argv = ruleArgv(
    'add',
    { layer: 'project', section: 'allow', rule: { kind: 'prefix', tokens: ['git', 'status'] } },
    '/work/app',
  )

  expect(argv).toEqual([
    'cg', 'rule', 'add', 'allow', '--kind', 'prefix',
    '-o', 'json', '--project-root', '/work/app',
    '--', 'git', 'status',
  ])
})

test('every listed file rule round-trips through add argv', async () => {
  const full = decodeLs(text(cap.lsFull.stdout))
  if (!full.ok) throw new Error('fixture did not decode')

  const listed = full.value.rules.filter(one => one.layer !== 'builtin')
  expect(listed.length).toBeGreaterThan(3)

  for (const entry of listed) {
    const layer = entry.layer === 'global' ? 'global' : 'project'
    const argv = ruleArgv('add', { layer, section: entry.section as 'allow', rule: entry.rule }, '/r')
    const back = ruleOfArgv(argv)

    expect(back.rule).toEqual(entry.rule)
    expect(back.section).toBe(entry.section)
    expect(back.isGlobal).toBe(layer === 'global')
  }
})

test('every rule field maps to its flag, in order', async () => {
  const rule: Rule = {
    kind: 'glob',
    pattern: '--weird *',
    message: 'a b',
    as_basename: true,
    permit_unsafe_envs: ['B', 'A'],
    sandbox: 'tight',
  }
  const argv = ruleArgv('add', { layer: 'global', section: 'allow', rule }, '/r', { replace: true })

  expect(argv).toEqual([
    'cg', 'rule', 'add', 'allow', '--kind', 'glob', '--global', '--replace',
    '--message', 'a b', '--as-basename', '--permit-unsafe-env', 'B',
    '--permit-unsafe-env', 'A', '--sandbox', 'tight',
    '-o', 'json', '--project-root', '/r', '--', '--weird *',
  ])
  expect(ruleOfArgv(argv).rule).toEqual(rule)
})

test('a payload token that starts with a dash stays after the separator', async () => {
  const argv = ruleArgv(
    'add',
    { layer: 'project', section: 'deny', rule: { kind: 'exact', tokens: ['rm', '-rf', '--', '/'] } },
    '/r',
  )

  expect(argv.slice(argv.indexOf('--') + 1)).toEqual(['rm', '-rf', '--', '/'])
})

test('rm passes the identity and the layer, and no metadata', async () => {
  const argv = ruleArgv(
    'rm',
    {
      layer: 'global',
      section: 'deny',
      rule: { kind: 'prefix', tokens: ['go', 'test'], message: 'use make test' },
    },
    '/r',
  )

  expect(argv).toEqual([
    'cg', 'rule', 'rm', 'deny', '--kind', 'prefix', '--global',
    '-o', 'json', '--project-root', '/r', '--', 'go', 'test',
  ])
})

test('a deny of a declined command is an exact rule of its argv', async () => {
  const target = denyExact(['git', 'push', '--force'], 'global')
  expect(target).toEqual({
    layer: 'global',
    section: 'deny',
    rule: { kind: 'exact', tokens: ['git', 'push', '--force'] },
  })

  const argv = ruleArgv('add', target, '/r')
  expect(argv.slice(0, 7)).toEqual(['cg', 'rule', 'add', 'deny', '--kind', 'exact', '--global'])
})

test('tokens split on spaces and keep quoted spans whole', async () => {
  expect(splitTokens('git  status')).toEqual(['git', 'status'])
  expect(splitTokens('go test -run "A b"')).toEqual(['go', 'test', '-run', 'A b'])
  expect(splitTokens("echo ''")).toEqual(['echo', ''])
  expect(splitTokens('   ')).toEqual([])
})

test('an unbalanced quote is an error, not a silent token', async () => {
  expect(splitTokens('echo "a b')).toBeUndefined()
  expect(splitTokens("echo 'a")).toBeUndefined()

  const form = { ...EMPTY_FORM, text: 'echo "a b' }
  const built = ruleFromForm(form)
  if (built.ok) throw new Error('want a problem')
  expect(built.problem.code).toBe('invalid')
  expect(built.problem.message).toMatch(/quote/)
})

test('an argv shows with the quoting that tells its tokens apart', async () => {
  expect(formatArgv(['git', 'status'])).toBe('git status')
  expect(formatArgv(['git status'])).toBe('"git status"')
  expect(formatArgv(['echo', 'a\nb'])).toBe('echo "a\\nb"')
  expect(formatArgv(['echo', ''])).toBe('echo ""')
})

test('a long argv is cut for display only, and marked', async () => {
  const argv = ['echo', 'x'.repeat(500)]
  const shown = displayArgv(argv, 40)
  expect(shown).toHaveLength(40)
  expect(shown.endsWith('…')).toBe(true)
  expect(displayArgv(['ls'], 40)).toBe('ls')
  expect(argv[1]).toHaveLength(500)
})

test('the form builds a rule or says what is missing', async () => {
  const base = { ...EMPTY_FORM, section: 'deny' } as const

  const none = ruleFromForm(base)
  expect(none.ok ? '' : none.problem.code).toBe('invalid')

  const prefix = ruleFromForm({ ...base, text: 'go test', message: ' use make ' })
  expect(prefix.ok && prefix.value).toEqual({ kind: 'prefix', tokens: ['go', 'test'], message: 'use make' })

  const glob = ruleFromForm({ ...base, kind: 'glob', text: ' git * ' })
  expect(glob.ok && glob.value).toEqual({ kind: 'glob', pattern: 'git *' })
})

test('a rule formats with every field it has', async () => {
  expect(formatRule({ kind: 'prefix', tokens: ['git', 'status'] })).toBe('prefix: git status')
  expect(
    formatRule({
      kind: 'glob',
      pattern: 'git *',
      message: 'm',
      as_basename: true,
      permit_unsafe_envs: ['A'],
      sandbox: 's',
    }),
  ).toBe('glob: git *  message: m  as basename  env: A  sandbox: s')
  expect(formatRule({ kind: 'exact', tokens: ['echo', 'a b', ''] })).toBe('exact: echo "a b" ""')
})

test('a listed rule with every field can be re-created from the form', async () => {
  const listed: Rule = {
    kind: 'glob',
    pattern: 'make *',
    message: 'm',
    as_basename: true,
    permit_unsafe_envs: ['A', 'B'],
    sandbox: 'tight',
  }
  const form: Form = {
    ...EMPTY_FORM,
    kind: 'glob',
    text: 'make *',
    message: 'm',
    asBasename: true,
    envs: 'A, B',
    sandbox: 'tight',
  }

  const built = ruleFromForm(form)
  if (!built.ok) throw new Error('want a rule')
  expect(built.value).toEqual(listed)

  const target = { layer: 'project', section: 'allow', rule: listed } as const
  expect(ruleArgv('add', { ...target, rule: built.value }, '/r', { replace: true })).toEqual(
    ruleArgv('add', target, '/r', { replace: true }),
  )
})

test('the README example allow glob with as-basename can be made', async () => {
  const built = ruleFromForm({ ...EMPTY_FORM, kind: 'glob', text: 'git *', asBasename: true })
  if (!built.ok) throw new Error('want a rule')

  expect(ruleArgv('add', { layer: 'global', section: 'allow', rule: built.value }, '/r')).toEqual([
    'cg', 'rule', 'add', 'allow', '--kind', 'glob', '--global', '--as-basename',
    '-o', 'json', '--project-root', '/r', '--', 'git *',
  ])
})

test('a field the form hides is never sent', async () => {
  const stale = { ...EMPTY_FORM, asBasename: true, envs: 'A', sandbox: 's' }

  const prefixDeny = ruleFromForm({ ...stale, section: 'deny', text: 'rm' })
  expect(prefixDeny.ok && prefixDeny.value).toEqual({ kind: 'prefix', tokens: ['rm'] })

  const globDeny = ruleFromForm({ ...stale, section: 'deny', kind: 'glob', text: 'rm *' })
  expect(globDeny.ok && globDeny.value).toEqual({ kind: 'glob', pattern: 'rm *', as_basename: true })

  const prefixAllow = ruleFromForm({ ...stale, text: 'ls' })
  expect(prefixAllow.ok && prefixAllow.value).toEqual({
    kind: 'prefix',
    tokens: ['ls'],
    permit_unsafe_envs: ['A'],
    sandbox: 's',
  })
})

test('display escapes control and bidi characters and leaves the rest', async () => {
  expect(safe('echo \u001b[2K')).toBe('echo \\u001b[2K')
  expect(safe('a\u0007b\u009bc\u007fd')).toBe('a\\u0007b\\u009bc\\u007fd')
  expect(safe('a\u2028b\u2029c')).toBe('a\\u2028b\\u2029c')
  expect(safe('x\u202ey\u202az\u2066w\u2069')).toBe('x\\u202ey\\u202az\\u2066w\\u2069')
  expect(safe('line\nnext\ttab')).toBe('line\\nnext\\ttab')
  expect(safe('plain ünïcode 日本')).toBe('plain ünïcode 日本')
})
