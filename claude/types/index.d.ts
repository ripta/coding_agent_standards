// BEGIN run-state types
// The run-state types of the /work-queue, /land-branch, and /bug-sweep runs.
//
// claude/hooks/run-progress/types.ts owns them. claude/types/index.d.ts carries a copy of that whole
// file.
//
// The copy exists because the plugin validator requires the types contract to be self-contained, so
// the contract cannot import them.

export type MilestoneStatus = 'QUEUED' | 'IN PROGRESS' | 'DONE' | 'DROPPED' | 'HELD' | 'BLOCKED'

export type Step =
  | 'implementing'
  | 'reviewing'
  | 'fixing'
  | 'committing'
  | 'integrating'
  | 'row-review'
  | 'final-review'
  | 'finished'

export type Milestone = {
  id: string
  title?: string
  status: MilestoneStatus
  commit?: string
}

// What the coordinator is doing now, for one row or for the whole run.
export type Current = { milestone?: string; step: Step }

// A queue row in the run: one contiguous range of one proposal's milestones.
export type Row = {
  id: string
  title?: string
  held?: string
  blocked?: string
  milestones: Milestone[]
  // Set while the row is in flight. A row's own `current` takes precedence over the run's.
  current?: Current
}

export type Run = {
  rows: Row[]
  // The one-row form. A run with rows in flight reports each row's own `current` instead.
  current?: Current
  updatedAt: number
}

export type BatchStatus = 'not-started' | 'open' | 'merged' | 'stopped'

export type LandingStep =
  | 'detecting'
  | 'planning'
  | 'opening'
  | 'waiting'
  | 'fixing'
  | 'confirming'
  | 'finished'
  | 'stopped'

// One batch of a /land-branch run: the commits that land as one PR.
export type Batch = {
  name: string
  status: BatchStatus
  pr?: number
  after?: string[]
}

export type Landing = {
  batches: Batch[]
  // What the coordinator said about a batch, such as why it stopped, keyed by batch name.
  notes: Record<string, string>
  current?: { batch?: string; step: LandingStep }
  // A serial run's land_batch.py run file. When set, the batches are read from it.
  runFile?: string
  updatedAt: number
}

// How one bug of a /bug-sweep run ended, or that it has not yet. The outcomes are bug-triage's
// unattended ones, plus `fixed` for a fix that landed and `rolled-back` for one that was stashed.
export type BugStatus =
  | 'pending'
  | 'in-progress'
  | 'fixed'
  | 'closed'
  | 'already-closed'
  | 'needs-design'
  | 'by-design-candidate'
  | 'purpose-unknown'
  | 'unreachable'
  | 'harm-unknown'
  | 'inconclusive'
  | 'rolled-back'
  | 'blocked'

export type SweepStep =
  | 'baseline'
  | 'approving'
  | 'triaging'
  | 'critiquing'
  | 'fixing'
  | 'checking'
  | 'attributing'
  | 'finished'
  | 'stopped'

// One bug of a /bug-sweep run.
export type SweptBug = {
  id: string
  status: BugStatus
  // The commit subject, or the stash name of a rolled-back fix.
  commit?: string
  note?: string
}

export type Sweep = {
  bugs: SweptBug[]
  current?: { bug?: string; step: SweepStep }
  // Tests the baseline fails that no fix has made pass.
  knownRed: number
  updatedAt: number
}
// END run-state types

// A subagent the coordinator spawned while a run was going.
export type Worker = {
  agentId: string
  type: string
  description: string
  isActive: boolean
  toolCalls: number
  lastTool?: string
}

export type TaskStatus = 'pending' | 'in-progress' | 'done' | 'blocked' | 'dropped'

// One of the separate changes the person asked a session for, outside any /work-queue run.
export type Task = {
  id: string
  title?: string
  status: TaskStatus
  // The commit subject.
  commit?: string
  note?: string
}

export type TaskList = {
  tasks: Task[]
  // The step is free text, since these tasks follow no fixed workflow.
  current?: { task?: string; step: string }
  updatedAt: number
}

// Each run kind's last report, keyed by the kind's name. A kind with no report has no key.
export type Runs = {
  'work-queue'?: Run
  'land-branch'?: Landing
  'bug-sweep'?: Sweep
  tasks?: TaskList
}

export type RunName = keyof Runs

declare module 'claude-code' {
  interface PluginState {
    'coding-standards': { runs: Runs; workers: Worker[] }
  }
}
