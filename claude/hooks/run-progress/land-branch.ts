import { ACCENT } from './band'
import type { ActiveWorker, Band, BandColor, Chip } from './band'
import { isOptionalText, storedFields } from './kind'
import type { FileRead, StoredKind } from './kind'
import type { Batch, BatchStatus, Landing, LandingStep } from './types'

const LANDING_TOOL = 'land_branch_status'
export const LANDING_PANE = 'landing'
const NAME = 'land-branch'
const RUN_SCRIPT = 'land_batch.py'

const STATUSES: readonly BatchStatus[] = ['not-started', 'open', 'merged', 'stopped']
const STEPS: readonly LandingStep[] = [
  'detecting', 'planning', 'opening', 'waiting', 'fixing', 'confirming', 'finished', 'stopped',
]
// The run is over at these steps, so the host stops following its run file.
const ENDED: ReadonlySet<LandingStep> = new Set(['finished', 'stopped'])

const GLYPH: Record<BatchStatus, string> = {
  'not-started': '○',
  open: '●',
  merged: '✓',
  stopped: '✗',
}
const COLOR: Partial<Record<BatchStatus, BandColor>> = {
  open: ACCENT,
  merged: 'success',
  stopped: 'error',
}

const INPUT_SCHEMA = {
  type: 'object',
  properties: {
    run_file: {
      type: 'string',
      description: "Absolute path of land_batch.py's run file. The batches are read from it, so leave `batches` out",
    },
    batches: {
      type: 'array',
      description: 'Every batch in the plan, in plan order. Send it only when no land_batch.py run file exists',
      items: {
        type: 'object',
        properties: {
          name: { type: 'string' },
          status: { type: 'string', enum: STATUSES },
          pr: { type: 'number', description: 'PR number, once the PR is open' },
          after: { type: 'array', items: { type: 'string' }, description: 'Batches this one lands after' },
        },
        required: ['name', 'status'],
      },
    },
    notes: {
      type: 'object',
      description: 'A few words on a batch that needs them, such as why it stopped, keyed by batch name',
      additionalProperties: { type: 'string' },
    },
    current: {
      type: 'object',
      description: 'What the coordinator is doing now',
      properties: {
        batch: { type: 'string', description: 'The batch being worked, when the step is about one batch' },
        step: { type: 'string', enum: STEPS },
      },
      required: ['step'],
    },
  },
}

const DESCRIPTION = [
  'Report /land-branch run progress so the person can see it above the prompt.',
  'Each call replaces the previous snapshot.',
  'Pass `run_file` once land_batch.py init has written one, and the batches are read from it.',
  'They are read again after every tool call, so call this only when the step or a note changes.',
  'Before the run file exists, and in a run that stacks, pass every batch in `batches` instead.',
  'Send step "finished" when every batch merged and the run is cleaned up, and "stopped" when the run stops short.',
  'Only the /land-branch coordinator may call it. Calls from a subagent are denied.',
].join(' ')

function parseBatch(raw: unknown): Batch | string {
  const p = raw as Partial<Batch>
  if (typeof p?.name !== 'string' || !STATUSES.includes(p.status as BatchStatus)) {
    return `batch ${String(p?.name)} needs a name and a status of ${STATUSES.join(', ')}`
  }
  return {
    name: p.name,
    status: p.status as BatchStatus,
    pr: typeof p.pr === 'number' ? p.pr : undefined,
    after: Array.isArray(p.after) ? p.after.filter(a => typeof a === 'string') : undefined,
  }
}

// The batches of a land_batch.py run file, in plan order. The plan holds the order and what each
// batch lands after. The file's own `batches` object holds each one's status and PR.
export function parseRunFile(text: string): Batch[] | string {
  let file: { plan?: { batches?: unknown }; batches?: Record<string, unknown> }
  try {
    file = JSON.parse(text)
  } catch {
    return 'the run file is not JSON'
  }
  const planned = file?.plan?.batches
  if (!Array.isArray(planned) || typeof file.batches !== 'object' || file.batches === null) {
    return 'the run file has no plan or no batches'
  }

  const batches: Batch[] = []
  for (const raw of planned as { name?: unknown; after?: unknown }[]) {
    const state = file.batches[String(raw?.name)] as { status?: unknown; pr?: unknown } | undefined
    const batch = parseBatch({ name: raw?.name, after: raw?.after, status: state?.status, pr: state?.pr })
    if (typeof batch === 'string') return batch
    batches.push(batch)
  }
  return batches
}

function readRunFile(file: FileRead): Batch[] | string {
  return file.text === null ? `cannot read the run file ${file.path}` : parseRunFile(file.text)
}

function parseInput(input: Record<string, unknown>): Omit<Landing, 'batches' | 'updatedAt'> | string {
  const cur = (input.current ?? undefined) as Landing['current']
  if (cur !== undefined && !STEPS.includes(cur.step)) {
    return `current.step must be one of ${STEPS.join(', ')}`
  }
  if (input.run_file !== undefined && typeof input.run_file !== 'string') return 'run_file must be a path'
  if ((input.run_file === undefined) === (input.batches === undefined)) {
    return 'pass either run_file or batches, not both and not neither'
  }

  const notes: Record<string, string> = {}
  for (const [name, note] of Object.entries((input.notes ?? {}) as Record<string, unknown>)) {
    if (typeof note === 'string') notes[name] = note
  }
  return { notes, current: cur, runFile: input.run_file as string | undefined }
}

function isLanding(l: Landing | undefined): boolean {
  return l !== undefined && !(l.current !== undefined && ENDED.has(l.current.step))
}

export function landingHeadline(l: Landing): string {
  const count = (status: BatchStatus) => l.batches.filter(b => b.status === status).length
  const parts: string[] = []
  const cur = l.current
  if (cur !== undefined) parts.push(cur.batch && !ENDED.has(cur.step) ? `${cur.batch} ${cur.step}` : cur.step)
  if (l.batches.length > 0) parts.push(`${count('merged')}/${l.batches.length} merged`)
  if (count('open') > 0) parts.push(`${count('open')} open`)
  if (count('stopped') > 0) parts.push(`${count('stopped')} stopped`)
  return parts.join(' · ')
}

export function batchChip(b: Batch): Chip {
  return {
    id: b.name,
    glyph: GLYPH[b.status],
    color: COLOR[b.status],
    isDim: b.status === 'not-started',
    isBold: b.status === 'open',
  }
}

export function landingBand(l: Landing, worker?: ActiveWorker): Band {
  // Several batches can be open at once. The one the coordinator named is the one to keep in view.
  let focus = l.batches.findIndex(b => b.name === l.current?.batch)
  if (focus < 0) focus = l.batches.findIndex(b => b.status === 'open')
  if (focus < 0) focus = Math.max(0, l.batches.findIndex(b => b.status === 'not-started'))

  return {
    label: NAME,
    headline: landingHeadline(l),
    chips: l.batches.map(batchChip),
    focus,
    worker,
  }
}

// A backslash-newline between words, a comment, or a word. Quoted and escaped characters, whitespace
// and operators included, are part of their word. A quote that never closes is skipped.
const SHELL_TOKEN = /\\\n|#[^\n]*|(?:[^\s"'\\;|&()<>]|\\[\s\S]|"(?:[^"\\]|\\[\s\S])*"|'[^']*')+/g
const SHELL_QUOTING = /\\([\s\S])|"((?:[^"\\]|\\[\s\S])*)"|'([^']*)'/g

function unquote(word: string): string {
  return word.replace(SHELL_QUOTING, (_, escaped?: string, double?: string, single?: string) => {
    if (escaped !== undefined) return escaped === '\n' ? '' : escaped
    // Inside double quotes a backslash escapes only these characters, and stays before any other.
    return single ?? double!.replace(/\\([$`"\\\n])/g, (_, c: string) => (c === '\n' ? '' : c))
  })
}

// The words of a command string as a shell would split them, with nothing expanded. The argument of
// a `-c` option is split again, since `bash -lc` takes a whole command there.
function shellWords(command: string): string[] {
  const words = (command.match(SHELL_TOKEN) ?? []).filter(t => t !== '\\\n' && !t.startsWith('#')).map(unquote)
  return words.flatMap((w, i) => (/^-[a-z]*c$/.test(words[i - 1] ?? '') ? shellWords(w) : [w]))
}

function runFileIn(words: string[]): { isRunScript: boolean; runFile?: string } {
  if (!words.some(w => w.endsWith(RUN_SCRIPT))) return { isRunScript: false }
  const at = words.indexOf('--run')
  return { isRunScript: true, runFile: at >= 0 ? words[at + 1] : undefined }
}

// The run file a land_batch.py call names with `--run`, when the call is one.
export function runFileOf(input: Record<string, unknown>): { isRunScript: boolean; runFile?: string } {
  const command = input.command
  if (Array.isArray(command)) return runFileIn(command.map(String))
  if (typeof command !== 'string') return { isRunScript: false }

  const found = runFileIn(shellWords(command))
  if (found.runFile !== undefined) return found

  // `shellWords` does not read all of the shell's syntax. A quote in a heredoc body, for one, can
  // pair with a later quote and take `--run` into one word. The words between spaces still show it.
  const plain = runFileIn(command.split(/\s+/))
  return plain.runFile !== undefined ? plain : found
}

// The state a status call reports. A call that names a run file reads its batches from it.
export function reportLanding(
  input: Record<string, unknown>,
  last: Landing | undefined,
  now: number,
  file?: FileRead,
): Landing | string {
  const parsed = parseInput(input)
  if (typeof parsed === 'string') return parsed

  let batches: Batch[] | string
  if (parsed.runFile === undefined) {
    if (!Array.isArray(input.batches)) return 'batches must be an array'
    batches = []
    for (const raw of input.batches) {
      const batch = parseBatch(raw)
      if (typeof batch === 'string') return batch
      batches.push(batch)
    }
  } else {
    batches = file === undefined ? `cannot read the run file ${parsed.runFile}` : readRunFile(file)
    // The last report of a run comes after its run file is deleted. The batches read before
    // then still stand.
    if (typeof batches === 'string' && last?.runFile === parsed.runFile) batches = last.batches
    if (typeof batches === 'string') return batches
  }
  return { ...parsed, batches, updatedAt: now }
}

// A stored landing holds both its batches and its run file, which a report may not, so the two are
// read apart.
function restoreLanding(value: unknown): Landing | undefined {
  const fields = storedFields(value)
  if (fields === undefined) return undefined
  const { batches, notes, current, runFile, updatedAt } = fields
  if (typeof notes !== 'object' || notes === null || !isOptionalText(runFile)) return undefined

  const landing = reportLanding({ batches, notes, current }, undefined, updatedAt)
  if (typeof landing === 'string' || !isOptionalText(landing.current?.batch)) return undefined
  return { ...landing, runFile: (runFile ?? undefined) as string | undefined }
}

// A landing is told by its run file. One reported before its run file existed takes the first it
// gets.
function isSameLanding(last: Landing, next: Landing): boolean {
  return last.runFile === undefined || last.runFile === next.runFile
}

// The run file to read again after a tool call: the one a land_batch.py call names, else the one a
// run still going follows.
//
// A land_batch.py call often outlives the tool call that started it, since `open` runs the local
// checks and a long call moves to the background. So the file is read after every call, not only
// after the script's own.
//
// A land_batch.py call that names a run file this session has not seen starts following it. That
// covers a resumed run whose coordinator has not reported yet.
function followOf(last: Landing | undefined, input: Record<string, unknown>): string | undefined {
  return runFileOf(input).runFile ?? (isLanding(last) ? last?.runFile : undefined)
}

function follow(last: Landing | undefined, file: FileRead, now: number): Landing | undefined {
  const batches = readRunFile(file)
  if (typeof batches === 'string') return undefined
  if (last?.runFile === file.path && JSON.stringify(last.batches) === JSON.stringify(batches)) return undefined

  // A report made before the run file existed keeps its step and notes.
  return last !== undefined && (last.runFile === file.path || (last.runFile === undefined && isLanding(last)))
    ? { ...last, batches, runFile: file.path, updatedAt: now }
    : { batches, notes: {}, runFile: file.path, updatedAt: now }
}

export const landBranchProgress: StoredKind<Landing, 'land-branch'> = {
  name: NAME,
  subject: '/land-branch run',
  tool: LANDING_TOOL,
  toolDescription: DESCRIPTION,
  inputSchema: INPUT_SCHEMA,
  command: 'landing',
  pane: LANDING_PANE,
  paneTitle: 'Landing',
  fileOf: input => (typeof input.run_file === 'string' ? input.run_file : undefined),
  report: reportLanding,
  restore: restoreLanding,
  isSameRun: isSameLanding,
  recorded: l => `Recorded ${l.batches.length} batches.`,
  isRunning: isLanding,
  band: landingBand,
  followOf,
  follow,
}
