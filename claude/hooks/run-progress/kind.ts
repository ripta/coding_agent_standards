import type { ActiveWorker, Band } from './band'

// A file the host read for a kind. `text` is null when the read failed.
export type FileRead = { path: string; text: string | null }

// The host-neutral part of a run kind, which a host registers as a status tool. It is pure: it turns
// a status call into its state, and its state into a band.
export type ProgressKind<S, N extends string = string> = {
  // The skill or command that runs it, without the slash, or `tasks`. It keys the state, and labels
  // the band.
  name: N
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

  // The file a status call names, which the host reads before `report`.
  fileOf?: (input: Record<string, unknown>) => string | undefined
  // The state a coordinator's status call reports, or the reason to deny it. Each host must deny a
  // call from a subagent before it calls this.
  report: (input: Record<string, unknown>, last: S | undefined, now: number, file?: FileRead) => S | string
  // The status tool's reply to a report it recorded.
  recorded: (s: S) => string
  // A run that reported is still going until it says it ended.
  isRunning: (s: S) => boolean
  band: (s: S, worker?: ActiveWorker) => Band

  // After every other tool call, the file to read again, and the state it gives. `follow` answers
  // undefined when the state stands as it is.
  followOf?: (s: S | undefined, input: Record<string, unknown>) => string | undefined
  follow?: (s: S | undefined, file: FileRead, now: number) => S | undefined
}

// The reply to a status call from a subagent.
export function subagentDenial(kind: { subject: string }): string {
  return `Only the main session reports the ${kind.subject}.`
}
