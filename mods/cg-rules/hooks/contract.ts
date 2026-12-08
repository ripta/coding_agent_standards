import type {
  Form,
  Ls,
  Problem,
  ProblemCode,
  Rule,
  RuleEntry,
  Section,
  Where,
  Written,
  WritableLayer,
} from '../types'

// The version of the `cg rule -o json` payloads and flags this mod builds to.
export const RULE_VERSION = 1

export type Decoded<T> = { ok: true; value: T } | { ok: false; problem: Problem }

export type Run = { exitCode: number; stdout: string; stderr: string }

export type RuleOp = 'add' | 'rm'

export type Target = { layer: WritableLayer; section: Section; rule: Rule }

const SERVER_CODES: readonly ProblemCode[] = [
  'invalid',
  'conflict',
  'not_found',
  'lock_timeout',
  'failed',
]

const LAYER_ORDER = ['builtin', 'global', 'project']
const SECTION_ORDER = ['deny', 'allow', 'restrict']

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isStrings(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(one => typeof one === 'string')
}

function problem(code: ProblemCode, message: string, more: Partial<Problem> = {}): Problem {
  return { code, message, ...more }
}

function fail<T>(code: ProblemCode, message: string, more: Partial<Problem> = {}): Decoded<T> {
  return { ok: false, problem: problem(code, message, more) }
}

function firstLine(text: string): string {
  return text.trim().split('\n')[0] ?? ''
}

export function versionProblem(version: unknown, what: string): Problem {
  const seen = version === undefined ? 'no version' : `version ${String(version)}`

  return problem(
    'unsupported_version',
    `${what} carries ${seen}, and this mod reads version ${RULE_VERSION}. Update cg or the cg-rules mod.`,
  )
}

export function decodeRule(raw: unknown): Rule | undefined {
  if (!isRecord(raw) || typeof raw.kind !== 'string') return undefined

  const rule: Rule = { kind: raw.kind }
  if (isStrings(raw.tokens)) rule.tokens = raw.tokens
  if (typeof raw.pattern === 'string') rule.pattern = raw.pattern
  if (typeof raw.message === 'string') rule.message = raw.message
  if (typeof raw.as_basename === 'boolean') rule.as_basename = raw.as_basename
  if (isStrings(raw.permit_unsafe_envs)) rule.permit_unsafe_envs = raw.permit_unsafe_envs
  if (typeof raw.sandbox === 'string') rule.sandbox = raw.sandbox

  return rule
}

function decodeWhere(raw: unknown): Where[] {
  if (!Array.isArray(raw)) return []

  return raw.flatMap(one =>
    isRecord(one) && typeof one.layer === 'string' && typeof one.section === 'string'
      ? [{ layer: one.layer, section: one.section }]
      : [],
  )
}

function parseObject(text: string, what: string): Decoded<Record<string, unknown>> {
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    return fail('not_json', `${what} is not JSON. Is the installed cg older than this mod?`)
  }

  if (!isRecord(parsed)) return fail('not_json', `${what} is not a JSON object.`)

  return { ok: true, value: parsed }
}

function malformed<T>(what: string): Decoded<T> {
  return fail('not_json', `${what} is missing fields this mod needs. Update cg or the cg-rules mod.`)
}

export function decodeLs(text: string): Decoded<Ls> {
  const parsed = parseObject(text, 'The output of cg rule ls')
  if (!parsed.ok) return parsed

  const body = parsed.value
  if (body.version !== RULE_VERSION) {
    return { ok: false, problem: versionProblem(body.version, 'The output of cg rule ls') }
  }

  const paths = body.paths
  if (
    typeof body.project_root !== 'string' ||
    !isRecord(paths) ||
    typeof paths.global !== 'string' ||
    typeof paths.project !== 'string' ||
    !Array.isArray(body.files) ||
    !Array.isArray(body.rules)
  ) {
    return malformed('The output of cg rule ls')
  }

  const files = body.files.flatMap(one =>
    isRecord(one) &&
    typeof one.layer === 'string' &&
    typeof one.path === 'string' &&
    typeof one.state === 'string'
      ? [{ layer: one.layer, path: one.path, state: one.state }]
      : [],
  )

  const rules = body.rules.flatMap((one): RuleEntry[] => {
    if (!isRecord(one) || typeof one.layer !== 'string' || typeof one.section !== 'string') {
      return []
    }
    const rule = decodeRule(one.rule)

    return rule ? [{ layer: one.layer, section: one.section, rule }] : []
  })

  return {
    ok: true,
    value: {
      project_root: body.project_root,
      paths: { global: paths.global, project: paths.project },
      files,
      rules,
    },
  }
}

function decodeRefusalObject(body: Record<string, unknown>): Problem {
  const error = isRecord(body.error) ? body.error : {}
  const said = typeof error.message === 'string' ? error.message : 'cg refused the change.'
  const code = typeof error.code === 'string' ? error.code : ''
  const path = typeof body.path === 'string' ? body.path : undefined

  const more: Partial<Problem> = { path }
  const existing = decodeRule(body.existing)
  if (existing) more.existing = existing
  if (body.elsewhere !== undefined) more.elsewhere = decodeWhere(body.elsewhere)

  const known = SERVER_CODES.find(one => one === code)
  if (known) return problem(known, said, more)

  return problem('unclassified', `cg reported "${code}": ${said}`, more)
}

export function decodeWrite(text: string): Decoded<Written> {
  const parsed = parseObject(text, 'The output of cg rule')
  if (!parsed.ok) return parsed

  const body = parsed.value
  if (body.version !== RULE_VERSION) {
    return { ok: false, problem: versionProblem(body.version, 'The output of cg rule') }
  }

  if (body.error !== undefined) return { ok: false, problem: decodeRefusalObject(body) }

  const rule = decodeRule(body.rule)
  if (
    !rule ||
    typeof body.outcome !== 'string' ||
    typeof body.layer !== 'string' ||
    typeof body.section !== 'string' ||
    typeof body.path !== 'string' ||
    typeof body.count !== 'number' ||
    typeof body.restart_required !== 'boolean'
  ) {
    return malformed('The output of cg rule')
  }

  return {
    ok: true,
    value: {
      outcome: body.outcome,
      layer: body.layer,
      section: body.section,
      path: body.path,
      rule,
      count: body.count,
      restart_required: body.restart_required,
      warnings: isStrings(body.warnings) ? body.warnings : [],
    },
  }
}

// A run that produced no JSON for the mod to read, named by what to do about it.
function unreadable(run: Run): Problem | undefined {
  if (run.stdout.trim() !== '') return undefined

  const err = run.stderr.trim()
  if (/unknown (command|flag|shorthand flag)/i.test(err)) {
    return problem(
      'old_cg',
      'The installed cg has no `cg rule` command. Update cg, then reopen the pane.',
    )
  }

  if (run.exitCode === 2) {
    return problem(
      'usage',
      `cg rejected the call (exit 2): ${firstLine(err) || 'no message'}. Run \`cg lint\` if a rules file may be broken.`,
    )
  }

  return problem(
    'not_json',
    `cg printed nothing the mod can read (exit ${run.exitCode}). ${firstLine(err)}`.trim(),
  )
}

export function readLs(run: Run): Decoded<Ls> {
  const lost = unreadable(run)
  if (lost) return { ok: false, problem: lost }

  return decodeLs(run.stdout)
}

export function readWrite(run: Run): Decoded<Written> {
  const lost = unreadable(run)
  if (lost) return { ok: false, problem: lost }

  return decodeWrite(run.stdout)
}

export function noCgProblem(why: string): Problem {
  return problem(
    'no_cg',
    `The mod could not run cg: ${why}. Install cg and put it on the PATH of this session.`,
  )
}

export function lsArgv(root: string): string[] {
  return ['cg', 'rule', 'ls', '-o', 'json', '--project-root', root]
}

function payload(rule: Rule): string[] {
  if (rule.kind === 'glob' || rule.kind === 'regex') return [rule.pattern ?? '']

  return rule.tokens ?? (rule.pattern === undefined ? [] : [rule.pattern])
}

// Builds the argv the README's mapping gives. `rm` identifies a rule by its kind
// and payload, so it passes no metadata flag.
export function ruleArgv(
  op: RuleOp,
  target: Target,
  root: string,
  options: { replace?: boolean } = {},
): string[] {
  const { rule } = target
  const argv = ['cg', 'rule', op, target.section, '--kind', rule.kind]

  if (target.layer === 'global') argv.push('--global')

  if (op === 'add') {
    if (options.replace) argv.push('--replace')
    if (rule.message !== undefined) argv.push('--message', rule.message)
    if (rule.as_basename) argv.push('--as-basename')
    for (const name of rule.permit_unsafe_envs ?? []) argv.push('--permit-unsafe-env', name)
    if (rule.sandbox !== undefined) argv.push('--sandbox', rule.sandbox)
  }

  argv.push('-o', 'json', '--project-root', root, '--', ...payload(rule))

  return argv
}

// The deny rule a declined command turns into: that exact argv and nothing wider.
export function denyExact(argv: string[], layer: WritableLayer): Target {
  return { layer, section: 'deny', rule: { kind: 'exact', tokens: argv } }
}

// Splits on spaces. Single or double quotes keep a token whole. A quote that
// never closes returns undefined, so no half-typed rule is sent.
export function splitTokens(text: string): string[] | undefined {
  const tokens: string[] = []
  let current = ''
  let quote = ''
  let isOpen = false

  for (const char of text) {
    if (quote !== '') {
      if (char === quote) quote = ''
      else current += char
    } else if (char === '"' || char === "'") {
      quote = char
      isOpen = true
    } else if (/\s/.test(char)) {
      if (isOpen) tokens.push(current)
      current = ''
      isOpen = false
    } else {
      current += char
      isOpen = true
    }
  }

  if (quote !== '') return undefined
  if (isOpen) tokens.push(current)

  return tokens
}

export function ruleFromForm(form: Form): Decoded<Rule> {
  const rule: Rule = { kind: form.kind }

  if (form.kind === 'glob' || form.kind === 'regex') {
    const pattern = form.text.trim()
    if (pattern === '') return fail('invalid', 'Enter the pattern for the rule.')
    rule.pattern = pattern
  } else {
    const tokens = splitTokens(form.text)
    if (tokens === undefined) return fail('invalid', 'A quote in the tokens is never closed.')
    if (tokens.length === 0) return fail('invalid', 'Enter the command tokens for the rule.')
    rule.tokens = tokens
  }

  if (form.message.trim() !== '') rule.message = form.message.trim()

  if (offersBasename(form) && form.asBasename) rule.as_basename = true

  if (offersAllowFields(form)) {
    const envs = form.envs.split(/[\s,]+/).filter(one => one !== '')
    if (envs.length > 0) rule.permit_unsafe_envs = envs
    if (form.sandbox.trim() !== '') rule.sandbox = form.sandbox.trim()
  }

  return { ok: true, value: rule }
}

// The advanced fields a form offers. A field the form hides is never sent, even
// when it still holds a value from before the kind or section changed.
export function offersBasename(form: Pick<Form, 'kind'>): boolean {
  return form.kind === 'glob' || form.kind === 'regex'
}

export function offersAllowFields(form: Pick<Form, 'section'>): boolean {
  return form.section === 'allow'
}

// Control characters, line and paragraph separators, and bidi controls. Shown
// literally, they can move the cursor, hide text, or reorder it. Display only: the
// bytes that act on a rule or a command are never passed through here.
const UNSAFE_RANGES: [number, number][] = [
  [0x00, 0x1f],
  [0x7f, 0x9f],
  [0x2028, 0x2029],
  [0x202a, 0x202e],
  [0x2066, 0x2069],
]

function isUnsafe(code: number): boolean {
  return UNSAFE_RANGES.some(([low, high]) => code >= low && code <= high)
}

export function safe(text: string): string {
  let shown = ''

  for (const char of text) {
    const code = char.codePointAt(0) ?? 0
    if (!isUnsafe(code)) shown += char
    else if (char === '\n') shown += '\\n'
    else if (char === '\t') shown += '\\t'
    else shown += `\\u${code.toString(16).padStart(4, '0')}`
  }

  return shown
}

function quoted(token: string): string {
  return token === '' || /[\s'"]/.test(token) ? JSON.stringify(token) : token
}

// An argv as the rule list shows tokens: a token that is empty or holds a space or
// a quote is quoted, so `["git status"]` and `["git","status"]` read differently.
export function formatArgv(argv: string[]): string {
  return argv.map(quoted).join(' ')
}

// For a row only. The click that acts on the argv uses the argv itself.
export function displayArgv(argv: string[], max: number): string {
  const shown = formatArgv(argv)

  return shown.length <= max ? shown : `${shown.slice(0, max - 1)}…`
}

export function formatRule(rule: Rule): string {
  const isPattern = rule.kind === 'glob' || rule.kind === 'regex'
  const body = isPattern ? (rule.pattern ?? '') : payload(rule).map(quoted).join(' ')
  const parts = [`${rule.kind}: ${body}`]

  if (rule.message !== undefined) parts.push(`message: ${rule.message}`)
  if (rule.as_basename) parts.push('as basename')
  if (rule.permit_unsafe_envs?.length) parts.push(`env: ${rule.permit_unsafe_envs.join(', ')}`)
  if (rule.sandbox !== undefined) parts.push(`sandbox: ${rule.sandbox}`)

  return parts.join('  ')
}

export type SectionGroup = { section: string; rules: Rule[] }
export type LayerGroup = { layer: string; sections: SectionGroup[] }

function rank(order: string[], name: string): number {
  const at = order.indexOf(name)

  return at < 0 ? order.length : at
}

export function groupRules(entries: RuleEntry[]): LayerGroup[] {
  const layers = new Map<string, Map<string, Rule[]>>()

  for (const entry of entries) {
    const sections = layers.get(entry.layer) ?? new Map<string, Rule[]>()
    const rules = sections.get(entry.section) ?? []
    rules.push(entry.rule)
    sections.set(entry.section, rules)
    layers.set(entry.layer, sections)
  }

  return [...layers.entries()]
    .sort(([a], [b]) => rank(LAYER_ORDER, a) - rank(LAYER_ORDER, b))
    .map(([layer, sections]) => ({
      layer,
      sections: [...sections.entries()]
        .sort(([a], [b]) => rank(SECTION_ORDER, a) - rank(SECTION_ORDER, b))
        .map(([section, rules]) => ({ section, rules })),
    }))
}

export function describeWhere(where: Where): string {
  return where.layer === 'builtin' ? 'the built-in deny set' : `${where.layer} ${where.section}`
}
