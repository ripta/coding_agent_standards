import type { ThemeKey } from 'claude-code'
import { expect, test } from 'claude-code/testing'

import type { BatchStatus, BugStatus, MilestoneStatus, TaskStatus } from '../types'
import { landingBand } from '../hooks/land-branch-progress'
import { sweepBand } from '../hooks/bug-sweep-progress'
import { ACCENT } from '../hooks/progress-band'
import { taskBand } from '../hooks/task-progress'
import { workQueueBand } from '../hooks/work-queue-progress'

// The theme keys of this build's API. A theme key follows the person's light or dark theme. A raw
// name such as 'yellow' paints the same on both, and pale yellow on a light theme is unreadable.
const THEME_KEYS: ReadonlySet<ThemeKey> = new Set<ThemeKey>([
  'text', 'inverseText', 'inactive', 'subtle', 'suggestion', 'remember', 'success', 'error', 'warning', 'merged',
  'claude', 'permission', 'planMode', 'autoAccept', 'promptBorder', 'bashBorder', 'ide', 'diffAdded', 'diffRemoved',
  'diffAddedDimmed', 'diffRemovedDimmed', 'diffAddedWord', 'diffRemovedWord',
])

const BUG_STATUSES: readonly BugStatus[] = [
  'pending', 'in-progress', 'fixed', 'closed', 'already-closed', 'needs-design', 'by-design-candidate',
  'purpose-unknown', 'unreachable', 'harm-unknown', 'inconclusive', 'rolled-back', 'blocked',
]
const BATCH_STATUSES: readonly BatchStatus[] = ['not-started', 'open', 'merged', 'stopped']
const MILESTONE_STATUSES: readonly MilestoneStatus[] = ['QUEUED', 'IN PROGRESS', 'DONE', 'DROPPED', 'HELD', 'BLOCKED']
const TASK_STATUSES: readonly TaskStatus[] = ['pending', 'in-progress', 'done', 'blocked', 'dropped']

function offTheme(colors: readonly (string | undefined)[]): string[] {
  return colors.filter((c): c is string => c !== undefined && !THEME_KEYS.has(c as ThemeKey))
}

test('every band paints only with theme keys, so it reads on a light theme as on a dark one', async () => {
  const sweep = sweepBand({
    bugs: BUG_STATUSES.map(status => ({ id: status, status })),
    knownRed: 0,
    updatedAt: 0,
  })
  const landing = landingBand({
    batches: BATCH_STATUSES.map(status => ({ name: status, status })),
    notes: {},
    updatedAt: 0,
  })
  const queue = workQueueBand({
    rows: [{ id: 'row', milestones: MILESTONE_STATUSES.map(status => ({ id: status, status })) }],
    updatedAt: 0,
  })
  const tasks = taskBand({ tasks: TASK_STATUSES.map(status => ({ id: status, status })), updatedAt: 0 })

  expect(offTheme([ACCENT])).toEqual([])
  expect(offTheme(sweep.chips.map(c => c.color))).toEqual([])
  expect(offTheme(landing.chips.map(c => c.color))).toEqual([])
  expect(offTheme(queue.chips.map(c => c.color))).toEqual([])
  expect(offTheme(tasks.chips.map(c => c.color))).toEqual([])
})
