// The slash and palette commands that open and clear each kind's run.
import type { Plugin } from '@opencode/plugin/tui'

import { PLUGIN_ID } from './rpc'
import { PROGRESS_KINDS } from './run-progress/index'
import type { StoredKind } from './run-progress/kind'
import { messageOf } from './run-view'
import type { Source, Target } from './source'

type Kind = StoredKind<unknown>

export function panelName(kind: Kind): string {
  return `${PLUGIN_ID}.${kind.pane}`
}

export function registerCommands(ctx: Plugin.Context, source: Source): void {
  function viewed(): string | undefined {
    const route = ctx.ui.router.current()
    return route.type === 'session' ? route.sessionID : undefined
  }

  const noSession = (kind: Kind, what: string) =>
    ctx.ui.toast.show({
      variant: 'warning',
      message: `Open a session first. ${what} the run of the open session.`,
    })

  async function targetOf(sessionID: string): Promise<Target> {
    const target = await source.resolve(sessionID)
    if (target === undefined) throw new Error('the session could not be read')
    return target
  }

  async function open(kind: Kind): Promise<void> {
    const sessionID = viewed()
    const shows = `The ${kind.paneTitle.toLowerCase()} panel shows`
    if (sessionID === undefined) return noSession(kind, shows)

    try {
      const runs = await source.runs(await targetOf(sessionID))
      if (runs[kind.name] === undefined) {
        return ctx.ui.toast.show({
          variant: 'info',
          message: `No ${kind.subject} has reported progress in this session.`,
        })
      }
    } catch (error) {
      return ctx.ui.toast.show({ variant: 'error', message: `The ${kind.subject} could not be read: ${messageOf(error)}` })
    }
    if (!ctx.ui.panel.open(panelName(kind))) noSession(kind, shows)
  }

  // The entry goes even when nothing shows it, since one this version cannot read is still stored.
  async function clear(kind: Kind): Promise<void> {
    const sessionID = viewed()
    if (sessionID === undefined) return noSession(kind, 'Clearing dismisses')

    try {
      await source.dismiss(await targetOf(sessionID), kind.name)
    } catch (error) {
      return ctx.ui.toast.show({
        variant: 'error',
        message: `The ${kind.subject} was not dismissed: ${messageOf(error)}`,
      })
    }
    if (ctx.ui.panel.current()?.name === panelName(kind)) ctx.ui.panel.close()
    ctx.ui.toast.show({ variant: 'success', message: `Cleared the ${kind.subject}.` })
  }

  // Global mode, which is what lists a command in the palette.
  ctx.keymap.layer(() => ({
    mode: 'global',
    commands: PROGRESS_KINDS.flatMap(kind => [
      {
        id: `${PLUGIN_ID}.${kind.command}`,
        title: `Show the ${kind.subject}`,
        group: 'Progress',
        palette: true as const,
        slash: { name: kind.command, arguments: true as const },
        run: (input?: string) => void (input?.trim() === 'clear' ? clear(kind) : open(kind)),
      },
      {
        id: `${PLUGIN_ID}.${kind.command}.clear`,
        title: `Clear the ${kind.subject}`,
        group: 'Progress',
        palette: true as const,
        run: () => void clear(kind),
      },
    ]),
  }))
}
