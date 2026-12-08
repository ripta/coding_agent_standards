import { atom, read, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type {
  Argv,
  Conflict,
  Form,
  Listing,
  Message,
  Problem,
  WritableLayer,
} from '../types'
import {
  denyExact,
  formatRule,
  lsArgv,
  noCgProblem,
  readLs,
  readWrite,
  ruleArgv,
} from './contract'
import type { Decoded, Run, RuleOp, Target } from './contract'
import { dropDeclined, recordDeclined } from './refusal'
import type { Refusal } from './refusal'

const MAX_ODD = 10

// The state library's scan reads each reference as written, and only in the module
// that declares the atom. So every atom stays in this file, spelled with literals,
// and the rest of the mod goes through the functions below. The shape tag declines a
// value an older version stored: bump it when the shape it names changes.
const declined = atom({ plugin: 'cg-rules', key: 'declined' } as const, [], {
  shape: 'cg-rules-1',
})
const unclassified = atom({ plugin: 'cg-rules', key: 'unclassified' } as const, [], {
  shape: 'cg-rules-1',
})
const root = atom({ plugin: 'cg-rules', key: 'root' } as const, null, {
  shape: 'cg-rules-1',
})
const restart = atom({ plugin: 'cg-rules', key: 'restart' } as const, false, {
  shape: 'cg-rules-1',
})
const denyLayer = atom({ plugin: 'cg-rules', key: 'denyLayer' } as const, 'project', {
  shape: 'cg-rules-1',
})
const conflict = atom({ plugin: 'cg-rules', key: 'conflict' } as const, null, {
  shape: 'cg-rules-1',
})
const listing = atom({ plugin: 'cg-rules', key: 'listing' } as const, { kind: 'none' }, {
  shape: 'cg-rules-1',
})
const message = atom({ plugin: 'cg-rules', key: 'message' } as const, { kind: 'none' }, {
  shape: 'cg-rules-1',
})

export const EMPTY_FORM: Form = {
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
const form = atom({ plugin: 'cg-rules', key: 'form' } as const, EMPTY_FORM, {
  shape: 'cg-rules-2',
})

async function runCg($: EngineInterface, argv: string[]): Promise<Decoded<Run>> {
  try {
    const { exitCode, stdout, stderr } = await $.process.run(argv)

    return { ok: true, value: { exitCode, stdout, stderr } }
  } catch (error) {
    const why = error instanceof Error ? error.message : String(error)

    return { ok: false, problem: noCgProblem(why) }
  }
}

// The directory cg should treat as the project. The session's start directory
// is preferred. A mod loaded mid-session never saw that event, so it asks the
// session for its directory instead.
export async function projectRoot($: EngineInterface): Promise<string | undefined> {
  const saved = await read($, root)
  if (saved) return saved

  try {
    const dir = await $.session.cwd()

    return dir === '' ? undefined : dir
  } catch {
    return undefined
  }
}

function noRoot(): Problem {
  return {
    code: 'no_root',
    message: 'The mod does not know the session directory. Restart the session and try again.',
  }
}

export async function refresh($: EngineInterface): Promise<void> {
  const dir = await projectRoot($)
  if (dir === undefined) {
    await update($, listing, (): Listing => ({ kind: 'failed', problem: noRoot() }))
    return
  }

  const ran = await runCg($, lsArgv(dir))
  const decoded = ran.ok ? readLs(ran.value) : ran
  const next: Listing = decoded.ok
    ? { kind: 'ok', ls: decoded.value }
    : { kind: 'failed', problem: decoded.problem }

  await update($, listing, () => next)
}

function doneText(op: RuleOp, outcome: string, target: Target, path: string): string {
  const where = `${target.layer} ${target.section} (${path})`

  if (outcome === 'unchanged') return `Already present in ${where}. Nothing changed.`

  return `${outcome[0]?.toUpperCase()}${outcome.slice(1)} ${formatRule(target.rule)} in ${where}.`
}

// Runs one add or remove and records what came back. A conflict on a plain add
// is held so the pane can offer a replace. Returns whether the change went through.
export async function apply(
  $: EngineInterface,
  op: RuleOp,
  target: Target,
  options: { replace?: boolean } = {},
): Promise<boolean> {
  const dir = await projectRoot($)
  if (dir === undefined) {
    await update($, message, (): Message => ({ kind: 'problem', problem: noRoot() }))
    return false
  }

  const ran = await runCg($, ruleArgv(op, target, dir, options))
  const wrote = ran.ok ? readWrite(ran.value) : ran

  if (!wrote.ok) {
    const held: Conflict | null =
      op === 'add' && wrote.problem.code === 'conflict'
        ? {
            layer: target.layer,
            section: target.section,
            rule: target.rule,
            existing: wrote.problem.existing,
          }
        : null

    await update($, conflict, () => held)
    await update($, message, (): Message => ({ kind: 'problem', problem: wrote.problem }))

    return false
  }

  const { value } = wrote
  await update($, conflict, () => null)
  await update($, message, (): Message => ({
    kind: 'done',
    text: doneText(op, value.outcome, target, value.path),
    warnings: value.warnings,
  }))
  if (value.restart_required) await update($, restart, () => true)

  await refresh($)

  return true
}

export async function removeRule($: EngineInterface, target: Target): Promise<boolean> {
  return apply($, 'rm', target)
}

export async function denyDeclined($: EngineInterface, argv: Argv): Promise<boolean> {
  const layer = await read($, denyLayer)
  const isDone = await apply($, 'add', denyExact(argv, layer))

  if (isDone) await update($, declined, list => dropDeclined(list, argv))

  return isDone
}

export type Snapshot = {
  listing: Listing
  message: Message
  conflict: Conflict | null
  restart: boolean
  declined: Argv[]
  denyLayer: WritableLayer
  form: Form
  unclassified: string[]
}

export async function snapshot($: EngineInterface): Promise<Snapshot> {
  const [shown, note, held, needsRestart, asked, layer, draft, odd] = await Promise.all([
    read($, listing),
    read($, message),
    read($, conflict),
    read($, restart),
    read($, declined),
    read($, denyLayer),
    read($, form),
    read($, unclassified),
  ])

  return {
    listing: shown,
    message: note,
    conflict: held,
    restart: needsRestart,
    declined: asked,
    denyLayer: layer,
    form: draft,
    unclassified: odd,
  }
}

export async function setRoot($: EngineInterface, dir: string): Promise<void> {
  await update($, root, () => dir)
}

export async function setMessage($: EngineInterface, next: Message): Promise<void> {
  await update($, message, () => next)
}

export async function clearConflict($: EngineInterface): Promise<void> {
  await update($, conflict, () => null)
}

export async function setDenyLayer($: EngineInterface, layer: WritableLayer): Promise<void> {
  await update($, denyLayer, () => layer)
}

export async function changeForm(
  $: EngineInterface,
  change: (old: Form) => Form,
): Promise<void> {
  await update($, form, change)
}

export async function noteOdd($: EngineInterface, what: string): Promise<void> {
  await update($, unclassified, list =>
    list.includes(what) ? list : [...list, what].slice(-MAX_ODD),
  )
}

export async function recordRefusal($: EngineInterface, refusal: Refusal): Promise<void> {
  await update($, declined, list => recordDeclined(list, refusal))
}

export async function replaceHeld($: EngineInterface): Promise<boolean> {
  const held = await read($, conflict)
  if (!held) return false

  return apply($, 'add', { layer: held.layer, section: held.section, rule: held.rule }, { replace: true })
}
