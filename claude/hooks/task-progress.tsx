import type { ElementTable, RenderElement } from 'claude-code'

import type { Task, TaskList, TaskStatus } from '../types'
import type { RunKind } from './progress-kind'
import { ACCENT } from './run-progress/band'
import type { ActiveWorker, Band, BandColor } from './run-progress/band'

export const TASK_TOOL = 'task_status'
export const TASK_PANE = 'task-progress'
const NAME = 'tasks'

const STATUSES: readonly TaskStatus[] = ['pending', 'in-progress', 'done', 'blocked', 'dropped']
const OPEN: ReadonlySet<TaskStatus> = new Set(['pending', 'in-progress'])

// Each status has a glyph of its own, so the color never carries it alone.
const GLYPH: Record<TaskStatus, string> = {
  pending: '○',
  'in-progress': '●',
  done: '✓',
  blocked: '✗',
  dropped: '–',
}
const COLOR: Partial<Record<TaskStatus, BandColor>> = {
  'in-progress': ACCENT,
  done: 'success',
  blocked: 'error',
}
const DIM: ReadonlySet<TaskStatus> = new Set(['pending', 'dropped'])

const INPUT_SCHEMA = {
  type: 'object',
  properties: {
    tasks: {
      type: 'array',
      description: 'Every task the person asked for, in the order you will do them',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string', description: 'A unique name of one to three words, e.g. "login-redirect"' },
          title: { type: 'string', description: 'One line on what the task is' },
          status: { type: 'string', enum: STATUSES },
          commit: { type: 'string', description: 'The commit subject, once committed' },
          note: { type: 'string', description: 'A few words the person should see, such as what blocks the task' },
        },
        required: ['id', 'status'],
      },
    },
    current: {
      type: 'object',
      description: 'What you are doing now. Leave it out when nothing is in progress',
      properties: {
        task: { type: 'string', description: 'The id of the task being worked' },
        step: { type: 'string', description: 'One or two words, e.g. "reproducing", "fixing", "testing"' },
      },
      required: ['step'],
    },
  },
  required: ['tasks'],
}

const DESCRIPTION = [
  'Show the person a progress list above the prompt when they asked for two or more separate changes.',
  'Send the whole list every time. Each call replaces the previous one.',
  'Call it before starting the first task, and whenever a task\'s status or the current step changes.',
  'Add a task the person asks for along the way. Mark one they withdraw "dropped".',
  'A list with every task done or dropped clears itself at the person\'s next prompt.',
  'Do not call it for a /work-queue, /land-branch, or /bug-sweep run, which has a status tool of its own.',
  'Only the main session may call it. Calls from a subagent are denied.',
].join(' ')

// The band has one line for each of these, so a line break in one would break its layout.
function oneLine(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined
  return value.replace(/\s+/g, ' ').trim() || undefined
}

export function parseTasks(input: Record<string, unknown>, now: number): TaskList | string {
  if (!Array.isArray(input.tasks)) return 'tasks must be an array'
  const tasks: Task[] = []
  for (const raw of input.tasks as unknown[]) {
    const p = raw as Partial<Task> | null
    const id = oneLine(p?.id)
    if (id === undefined || !STATUSES.includes(p?.status as TaskStatus)) {
      return `task ${String(p?.id)} needs an id and a status of ${STATUSES.join(', ')}`
    }
    if (tasks.some(t => t.id === id)) return `two tasks have the id ${id}`
    tasks.push({
      id,
      status: p?.status as TaskStatus,
      title: oneLine(p?.title),
      commit: oneLine(p?.commit),
      note: oneLine(p?.note),
    })
  }

  if (input.current == null) return { tasks, updatedAt: now }
  const cur = input.current as { task?: unknown; step?: unknown }
  const step = oneLine(cur.step)
  if (step === undefined) return 'current.step must say what you are doing'
  const task = oneLine(cur.task)
  if (task !== undefined && !tasks.some(t => t.id === task)) return `current.task ${task} is not on the list`
  return { tasks, current: { task, step }, updatedAt: now }
}

export function hasOpenTasks(l: TaskList): boolean {
  return l.tasks.some(t => OPEN.has(t.status))
}

// A blocked task still needs the person, so its list stays until they clear it.
export function isSettled(l: TaskList): boolean {
  return l.tasks.every(t => t.status === 'done' || t.status === 'dropped')
}

// The headline: what runs now, then the tallies worth a glance.
export function taskHeadline(l: TaskList): string {
  const count = (status: TaskStatus) => l.tasks.filter(t => t.status === status).length
  const parts: string[] = []
  if (isSettled(l)) {
    parts.push('finished')
  } else if (l.current !== undefined && hasOpenTasks(l)) {
    parts.push(l.current.task ? `${l.current.task} ${l.current.step}` : l.current.step)
  }
  // A dropped task is never work to do, so it counts toward neither side of the tally.
  parts.push(`${count('done')}/${l.tasks.length - count('dropped')} done`)
  if (count('dropped') > 0) parts.push(`${count('dropped')} dropped`)
  if (count('blocked') > 0) parts.push(`${count('blocked')} blocked`)
  return parts.join(' · ')
}

export function taskBand(l: TaskList, worker?: ActiveWorker): Band {
  let focus = l.tasks.findIndex(t => t.id === l.current?.task)
  if (focus < 0) focus = l.tasks.findIndex(t => t.status === 'in-progress')
  if (focus < 0) focus = Math.max(0, l.tasks.findIndex(t => t.status === 'pending'))

  return {
    label: NAME,
    headline: taskHeadline(l),
    chips: l.tasks.map(t => ({
      id: t.id,
      glyph: GLYPH[t.status],
      color: COLOR[t.status],
      isDim: DIM.has(t.status),
      isBold: t.status === 'in-progress',
    })),
    focus,
    worker,
  }
}

function drawPane(l: TaskList, ui: Pick<ElementTable, 'Box' | 'Text'>): RenderElement {
  const { Box, Text } = ui
  return (
    <Box flexDirection="column">
      <Text bold>{taskHeadline(l)}</Text>
      {l.tasks.map(t => (
        <Box key={`task-${t.id}`} flexDirection="column" marginTop={1}>
          <Text color={COLOR[t.status]} dimColor={DIM.has(t.status)} wrap="truncate-end">
            {GLYPH[t.status]} {t.id} · {t.status}
          </Text>
          {t.title !== undefined && <Text wrap="wrap">{t.title}</Text>}
          {t.commit !== undefined && <Text dimColor wrap="truncate-end">{t.commit}</Text>}
          {t.note !== undefined && <Text wrap="wrap">{t.note}</Text>}
        </Box>
      ))}
    </Box>
  ) as RenderElement
}

export const taskProgress: RunKind<TaskList> = {
  name: NAME,
  subject: 'task list',
  tool: TASK_TOOL,
  toolDescription: DESCRIPTION,
  inputSchema: INPUT_SCHEMA,
  command: 'progress',
  pane: TASK_PANE,
  paneTitle: 'Tasks',
  report: (input, last, now) => parseTasks(input, now),
  recorded: l => `Recorded ${l.tasks.length} tasks.`,
  isRunning: hasOpenTasks,
  band: taskBand,
  drawPane,
  isSettled,
  yieldsToRuns: true,
}
