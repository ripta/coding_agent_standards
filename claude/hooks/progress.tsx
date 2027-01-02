import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { Runs, Worker } from '../types'
import { bugSweep } from './bug-sweep-progress'
import { landBranch } from './land-branch-progress'
import { drawBand } from './progress-band'
import { anyKind } from './progress-kind'
import type { RunKind } from './progress-kind'
import type { Band } from './run-progress/band'
import { subagentDenial } from './run-progress/kind'
import type { FileRead } from './run-progress/kind'
import { taskProgress } from './task-progress'
import { workQueue } from './work-queue-progress'

// Each file names the atoms it reads. The engine's validator reads an atom only where it is made.
const runs = atom({ plugin: 'coding-standards', key: 'runs' } as const, {})
const workers = atom({ plugin: 'coding-standards', key: 'workers' } as const, [])

// Every kind of run that draws a band, in the order the bands stack. When several runs are going,
// the subagent line goes to the first.
export const KINDS: readonly RunKind<unknown>[] = [
  anyKind(workQueue), anyKind(landBranch), anyKind(bugSweep), anyKind(taskProgress),
]

// The prompts that come from the person, not from a notification, a timer, or another session.
const FROM_PERSON: ReadonlySet<string> = new Set(['composer', 'bridge', 'sdk'])

// The pane lists this many recent subagents.
const WORKER_HISTORY = 8

export function kindOfTool(tool: string): RunKind<unknown> | undefined {
  return KINDS.find(k => tool.endsWith(`__${k.tool}`))
}

function stateOf(all: Runs, k: RunKind<unknown>): unknown {
  return all[k.name]
}

function updatedAt(s: unknown): number {
  return (s as { updatedAt: number }).updatedAt
}

function isShown(all: Runs, k: RunKind<unknown>): boolean {
  const s = stateOf(all, k)
  if (s === undefined) return false
  if (!k.yieldsToRuns) return true
  return !KINDS.some(other => {
    const o = stateOf(all, other)
    return other !== k && o !== undefined && other.isRunning(o) && updatedAt(o) >= updatedAt(s)
  })
}

function isAnyRunning(all: Runs): boolean {
  return KINDS.some(k => stateOf(all, k) !== undefined && k.isRunning(stateOf(all, k)))
}

// The kind whose band carries the subagent line: the first shown run still going, else the first
// shown.
export function workerKind(all: Runs): RunKind<unknown> | undefined {
  const shown = KINDS.filter(k => isShown(all, k))
  return shown.find(k => k.isRunning(stateOf(all, k))) ?? shown[0]
}

// A few words on what a subagent's tool call touched.
export function describeCall(tool: string, input: Record<string, unknown>): string {
  const pick = input.file_path ?? input.path ?? input.command ?? input.pattern
  if (typeof pick !== 'string') return tool
  const brief = typeof input.command === 'string' ? pick : (pick.split('/').pop() ?? pick)
  return `${tool} ${brief.length > 40 ? `${brief.slice(0, 39)}…` : brief}`
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    for (const k of KINDS) {
      await $.tool.register({ name: k.tool, description: k.toolDescription, inputSchema: k.inputSchema })
      await $.command.register({
        name: k.command,
        description: `Show the ${k.subject} in a pane (/${k.command} clear hides the band)`,
      })
    }
    return next(e)
  })

  on('tool.check', ($, e, next) => (kindOfTool(e.tool) !== undefined ? { decision: 'allow' } : next(e)))

  on('tool.call', async ($, e, next) => {
    const input = e as unknown as Record<string, unknown>
    const kind = kindOfTool(String(e.tool))

    if (kind !== undefined) {
      if (e.agentId !== undefined) return { deny: subagentDenial(kind) }

      const path = kind.fileOf?.(input)
      let file: FileRead | undefined
      if (path !== undefined) {
        const text = await $.fs.read(path).catch(() => null)
        file = { path, text }
      }
      const last = stateOf(await read($, runs), kind)
      const reported = kind.report(input, last, await $.clock.now(), file)
      if (typeof reported === 'string') return { deny: `${kind.tool}: ${reported}` }
      await update($, runs, all => ({ ...all, [kind.name]: reported }))
      return { result: kind.recorded(reported) }
    }

    const agentId = e.agentId
    if (agentId !== undefined && (await read($, workers)).some(w => w.agentId === agentId)) {
      const lastTool = describeCall(String(e.tool), input)
      // A fix round reaches the same agent by SendMessage, so a finished one turns active again on
      // its next call.
      await update($, workers, list =>
        list.map(w => (w.agentId === agentId ? { ...w, isActive: true, toolCalls: w.toolCalls + 1, lastTool } : w)),
      )
    }

    const result = await next(e)

    // A kind that follows a file reads it again after every call. The band is only a display, so no
    // failure while refreshing it may cost a tool its result.
    for (const k of KINDS) {
      try {
        const last = stateOf(await read($, runs), k)
        const path = k.followOf?.(last, input)
        if (path === undefined || k.follow === undefined) continue
        const text = await $.fs.read(path).catch(() => null)
        const followed = k.follow(last, { path, text }, await $.clock.now())
        if (followed !== undefined) await update($, runs, all => ({ ...all, [k.name]: followed }))
      } catch {
        // Skip this kind's refresh. The next tool call tries again.
      }
    }
    return result
  })

  on('agent.spawn', async ($, e, next) => {
    const spawned = await next(e)
    if (spawned.agentId !== undefined && e.parentAgentId === undefined && isAnyRunning(await read($, runs))) {
      const worker: Worker = {
        agentId: spawned.agentId,
        type: e.subagentType.replace(/^.*:/, ''),
        description: e.description,
        isActive: true,
        toolCalls: 0,
      }
      await update($, workers, list => [...list, worker].slice(-WORKER_HISTORY))
    }
    return spawned
  })

  on('turn.complete', async ($, e, next) => {
    const agentId = e.agentId
    if (agentId !== undefined && (await read($, workers)).some(w => w.agentId === agentId)) {
      await update($, workers, list => list.map(w => (w.agentId === agentId ? { ...w, isActive: false } : w)))
    }
    return next(e)
  })

  on('prompt.submit', async ($, e, next) => {
    // A slash command may be the person opening the finished list's pane.
    if (e.command === undefined && FROM_PERSON.has(e.origin.kind)) {
      const all = await read($, runs)
      const settled = KINDS.filter(k => stateOf(all, k) !== undefined && k.isSettled?.(stateOf(all, k)))
      for (const k of settled) await update($, runs, now => ({ ...now, [k.name]: undefined }))
      if (settled.length > 0) {
        const left = await read($, runs)
        if (KINDS.every(k => stateOf(left, k) === undefined)) await update($, workers, () => [])
      }
    }
    return next(e)
  })

  for (const k of KINDS) {
    on('command.run', { command: k.command }, async ($, e) => {
      if (e.args.trim() === 'clear') {
        await update($, runs, all => ({ ...all, [k.name]: undefined }))
        await $.ui.close({ id: k.pane })
        // The subagents belong to whichever runs are left. With none left, they go too.
        const left = await read($, runs)
        if (KINDS.every(other => stateOf(left, other) === undefined)) await update($, workers, () => [])
        return { text: `Cleared the ${k.subject}.` }
      }
      if (stateOf(await read($, runs), k) === undefined) {
        return { text: `No ${k.subject} has reported progress in this session.` }
      }
      await $.ui.open({ id: k.pane, title: k.paneTitle, closeOnEscape: true })
      return { text: `${k.paneTitle} pane opened. Esc closes it.` }
    })

    on('ui.render', { component: 'Pane', requestId: k.pane }, async ($, e) => {
      const ui = $.ui.resolve(e)
      const { Box, Text } = ui
      const s = stateOf(await read($, runs), k)
      if (s === undefined) return <Text dimColor>No {k.subject} has reported progress.</Text>
      const list = await read($, workers)

      return (
        <Box flexDirection="column">
          {k.drawPane(s, ui)}
          {list.length > 0 && (
            <Box flexDirection="column" marginTop={1}>
              <Text bold>Subagents</Text>
              {list.map(w => (
                <Text key={`worker-${w.agentId}`} dimColor={!w.isActive} wrap="truncate-end">
                  {w.isActive ? '●' : '✓'} {w.type} · {w.description} · {w.toolCalls} tools
                  {w.lastTool ? ` · ${w.lastTool}` : ''}
                </Text>
              ))}
            </Box>
          )}
        </Box>
      )
    })
  }

  // One hook draws every run's band. A plugin gets one row above the prompt, so a hook for each kind
  // would hide the others.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const all = await read($, runs)
    if (e.props.hasSurvey || !KINDS.some(k => isShown(all, k))) return next(e)

    const carrier = workerKind(all)
    const active = (await read($, workers)).filter(w => w.isActive).at(-1)
    const bands: Band[] = KINDS.flatMap(k => {
      return isShown(all, k) ? [k.band(stateOf(all, k), k === carrier ? active : undefined)] : []
    })

    const ui = $.ui.resolve(e)
    const { Box } = ui
    const rows = Math.max(1, Math.floor(e.props.maxRows / bands.length))
    return (
      <Box flexDirection="column">
        {bands.map(b => drawBand(ui, b, e.props.bodyColumns, rows))}
      </Box>
    )
  })
}
