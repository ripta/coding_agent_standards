import { Plugin } from '@opencode/plugin'

import { PLUGIN_ID, Progress } from './rpc'
import { PROGRESS_KINDS } from './run-progress/index'
import { createRuns } from './runs'

const STATUS_TOOLS: ReadonlySet<string> = new Set(PROGRESS_KINDS.map(k => k.tool))

function recordOf(input: unknown): Record<string, unknown> {
  return typeof input === 'object' && input !== null ? (input as Record<string, unknown>) : {}
}

export default Plugin.define({
  id: PLUGIN_ID,
  setup: async ctx => {
    const runs = createRuns(ctx, sessionID => rpc.events.emit('changed', { sessionID }))
    const rpc = await ctx.rpc.register(Progress, {
      runs: async input => ({ runs: await runs.list(String(recordOf(input).sessionID)) }),
      dismiss: async input => {
        const { sessionID, kind } = recordOf(input)
        await runs.dismiss(String(sessionID), String(kind))
        return {}
      },
    })

    await ctx.tool.transform(draft => {
      for (const kind of PROGRESS_KINDS) {
        draft.add({
          name: kind.tool,
          description: kind.toolDescription,
          input: kind.inputSchema,
          // Without this the model reaches a plugin tool only through Code Mode.
          options: { codemode: false },
          execute: async (input, context) => ({
            content: await runs.report(kind, recordOf(input), context.sessionID),
          }),
        })
      }
    })

    // A hook that throws turns the finished call into an error and loses its result. The display is
    // never worth that.
    await ctx.tool.hook('execute.after', async event => {
      try {
        if (!STATUS_TOOLS.has(event.tool)) await runs.refresh(event.sessionID, recordOf(event.input))
      } catch {
        // The next tool call tries again.
      }
    })

    const abort = new AbortController()
    void (async () => {
      for await (const event of ctx.event.subscribe({ signal: abort.signal })) {
        if (event.type !== 'session.deleted') continue
        await runs.forget(event.data.sessionID).catch(() => {})
      }
    })().catch(() => {})

    // Neither may hold setup back or fail it. The next load sweeps again.
    void runs.sweep().catch(() => {})
    await rpc.events.emit('reloaded', {}).catch(() => {})

    return () => abort.abort()
  },
})
