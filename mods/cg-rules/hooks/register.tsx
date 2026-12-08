import type { EngineInterface, Register } from 'claude-code'

import { versionProblem } from './contract'
import { noteOdd, recordRefusal, refresh, setMessage, setRoot } from './engine'
import { PANE, drawPane } from './pane'
import { capReason, errorText, parseRefusal, splitOversize } from './refusal'

export { PANE }

// The hooks below name the two tools whose refusals carry the trailer. The `cg`
// in `mcp__cg__...` is the server's name in the user's MCP config, as `cg mcp` is
// usually registered. The names are literals so the validator can read them.

type Ran = { deny?: string; isError?: true | undefined; text?: unknown; result?: unknown }

// Reads the refusal off a failed cg call. Only a plain decline reaches the
// declined list. A reason or version this mod does not know shows in the pane
// instead of vanishing.
export async function observe($: EngineInterface, ran: Ran): Promise<void> {
  if (ran.deny !== undefined || ran.isError !== true) return

  const text = errorText(ran)
  if (text === undefined) return

  const parsed = parseRefusal(text)

  if (parsed.kind === 'none') return

  if (parsed.kind === 'unsupported_version') {
    await setMessage($, {
      kind: 'problem',
      problem: versionProblem(parsed.version, 'A cg refusal'),
    })
    return
  }

  if (parsed.kind === 'malformed') {
    await noteOdd($, 'unreadable cg-refusal line')
    return
  }

  if (!parsed.refusal.isKnown) await noteOdd($, capReason(parsed.refusal.reason))

  const { refusal, oversize } = splitOversize(parsed.refusal)
  if (oversize.length > 0) await noteOdd($, 'a declined command too large to list')

  await recordRefusal($, refusal)
}

// The hook's only job is to watch. Whatever goes wrong while it does, the call's
// own result goes back untouched.
async function watch($: EngineInterface, ran: Ran): Promise<void> {
  try {
    await observe($, ran)
  } catch {
    return
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'cg-rules',
      description: 'List, add, and remove cg approval rules in a pane',
    })
    await setRoot($, e.cwd)

    return next(e)
  })

  on('command.run', { command: 'cg-rules' }, async $ => {
    await $.ui.open({ id: PANE, title: 'cg rules', focus: true, closeOnEscape: true })
    await refresh($)

    return { text: 'cg rules pane opened. Esc closes it.' }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, ($, e) => drawPane($, e))

  on('tool.call', { tool: 'mcp__cg__cg_run' }, async ($, e, next) => {
    const ran = await next(e)
    await watch($, ran)

    return ran
  })

  on('tool.call', { tool: 'mcp__cg__cg_run_many' }, async ($, e, next) => {
    const ran = await next(e)
    await watch($, ran)

    return ran
  })
}
