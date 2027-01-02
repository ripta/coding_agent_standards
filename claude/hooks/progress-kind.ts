import type { ElementTable, RenderElement } from 'claude-code'

import type { RunName } from '../types'
import type { ProgressKind } from './run-progress/kind'

// One kind of run that draws a progress band, such as a /work-queue run or a session's task list. progress.tsx lists every
// kind and hooks the session's events once for all of them.
//
// A kind is pure: it turns a status call into its state, and its state into a band and a pane. The
// core holds every kind's state and does all the work through `$`. The engine's validator lets `$`
// reach only a function it can name, so it cannot follow `$` into a kind picked from a list.
//
// The type is the host-neutral `ProgressKind`, plus what only the Claude host needs.
export type RunKind<S> = ProgressKind<S, RunName> & {
  drawPane: (s: S, ui: Pick<ElementTable, 'Box' | 'Text'>) => RenderElement

  // Whether nothing is left to do or to show. The person's next prompt then clears the state. A kind
  // without it keeps its band until the person clears it.
  isSettled?: (s: S) => boolean
  // Hide this band while another kind's run is going and has reported since this one did. A run that
  // was cut short stops reporting, so it cannot hide the band for good.
  yieldsToRuns?: boolean
}

// The core hands each kind only the state stored under its own name, so the kind's state type holds
// at every call. TypeScript cannot see that through a list of kinds of differing types.
export function anyKind<S>(kind: RunKind<S>): RunKind<unknown> {
  return kind as unknown as RunKind<unknown>
}
