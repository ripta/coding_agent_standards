import { Plugin } from '@opencode/plugin/tui'
import { Show } from 'solid-js'

import { panelName, registerCommands } from './commands'
import { Band, Panel } from './draw'
import { PLUGIN_ID } from './rpc'
import { PROGRESS_KINDS } from './run-progress/index'
import { createSource } from './source'

const wait = (ms: number) => new Promise<void>(done => setTimeout(done, ms))

export default Plugin.define({
  id: PLUGIN_ID,
  setup: ctx => {
    const source = createSource(ctx, wait)

    // A listener that threw would take the event away from every listener after it.
    const unlisten = ctx.data.listen(({ details }) => {
      try {
        source.handle(details)
      } catch {
        // The next event tries again.
      }
    })

    registerCommands(ctx, source)
    const band = ctx.ui.slot({
      append: 'session.composer.top',
      render: input => <Band ctx={ctx} source={source} sessionID={input.sessionID} />,
    })
    const panel = ctx.ui.slot({
      append: 'session.panel',
      // The slot is shared, so only this plugin's own names are drawn.
      render: input => (
        <Show when={PROGRESS_KINDS.find(k => panelName(k) === input.name)} keyed>
          {kind => <Panel ctx={ctx} source={source} input={input} kindName={kind.name} subject={kind.subject} />}
        </Show>
      ),
    })

    return () => {
      unlisten()
      band()
      panel()
      source.dispose()
    }
  },
})
