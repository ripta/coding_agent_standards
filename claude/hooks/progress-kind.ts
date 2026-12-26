import type { ElementTable, RenderElement } from 'claude-code'

import type { RunName, Worker } from '../types'
import type { Band } from './progress-band'

// A file the core read for a kind. `text` is null when the read failed.
export type FileRead = { path: string; text: string | null }

// One kind of run that draws a progress band, such as a /work-queue run or a session's task list. progress.tsx lists every
// kind and hooks the session's events once for all of them.
//
// A kind is pure: it turns a status call into its state, and its state into a band and a pane. The
// core holds every kind's state and does all the work through `$`. The engine's validator lets `$`
// reach only a function it can name, so it cannot follow `$` into a kind picked from a list.
export type RunKind<S> = {
  // The skill or command that runs it, without the slash, or `tasks`. It keys the state, and labels
  // the band.
  name: RunName
  // What messages to the person call it, such as "/work-queue run".
  subject: string
  // The status tool the coordinator calls. Only the main session may call it, and it never prompts,
  // since it changes nothing but this display.
  tool: string
  toolDescription: string
  inputSchema: Record<string, unknown>
  // The slash command that opens the pane. `/<command> clear` hides the band.
  command: string
  pane: string
  paneTitle: string

  // The file a status call names, which the core reads before `report`.
  fileOf?: (input: Record<string, unknown>) => string | undefined
  // The state a coordinator's status call reports, or the reason to deny it. The core has already
  // denied a call from a subagent.
  report: (input: Record<string, unknown>, last: S | undefined, now: number, file?: FileRead) => S | string
  // The status tool's reply to a report it recorded.
  recorded: (s: S) => string
  // A run that reported is still going until it says it ended.
  isRunning: (s: S) => boolean
  band: (s: S, worker?: Worker) => Band
  drawPane: (s: S, ui: Pick<ElementTable, 'Box' | 'Text'>) => RenderElement

  // Whether nothing is left to do or to show. The person's next prompt then clears the state. A kind
  // without it keeps its band until the person clears it.
  isSettled?: (s: S) => boolean
  // Hide this band while another kind's run is going and has reported since this one did. A run that
  // was cut short stops reporting, so it cannot hide the band for good.
  yieldsToRuns?: boolean

  // After every other tool call, the file to read again, and the state it gives. `follow` answers
  // undefined when the state stands as it is.
  followOf?: (s: S | undefined, input: Record<string, unknown>) => string | undefined
  follow?: (s: S | undefined, file: FileRead, now: number) => S | undefined
}

// The core hands each kind only the state stored under its own name, so the kind's state type holds
// at every call. TypeScript cannot see that through a list of kinds of differing types.
export function anyKind<S>(kind: RunKind<S>): RunKind<unknown> {
  return kind as unknown as RunKind<unknown>
}
