import { Rpc } from '@opencode/plugin'

import { PROGRESS_KINDS } from './run-progress/index'

// OpenCode stores the plugin's data and names its RPC events by this ID, so it never changes.
export const PLUGIN_ID = 'coding-standards.progress'

const anyObject = { type: 'object' } as const
const ofSession = {
  type: 'object',
  properties: { sessionID: { type: 'string' } },
  required: ['sessionID'],
} as const

// What the server and TUI parts say to each other. A session ID here is always a root session's.
//
// The two parts reload on their own, so the schemas stay loose: a part of another version still gets
// through, and each side checks what it reads.
//
// `changed` names only the session whose runs changed. Its reader calls `runs` again, so a late
// event can never put an old state back. `reloaded` says the server part has just been set up.
export const Progress = Rpc.define({
  id: PLUGIN_ID,
  methods: {
    runs: { input: ofSession, output: anyObject },
    dismiss: {
      input: {
        type: 'object',
        properties: { ...ofSession.properties, kind: { type: 'string', enum: PROGRESS_KINDS.map(k => k.name) } },
        required: ['sessionID', 'kind'],
      },
      output: anyObject,
    },
  },
  events: {
    changed: { schema: anyObject },
    reloaded: { schema: anyObject },
  },
})
