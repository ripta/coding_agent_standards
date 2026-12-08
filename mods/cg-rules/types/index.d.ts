export type Argv = string[]

export type Layer = 'builtin' | 'global' | 'project'
export type WritableLayer = 'global' | 'project'
export type Section = 'deny' | 'allow' | 'restrict'
export type Kind = 'exact' | 'prefix' | 'wrapper' | 'glob' | 'regex'

// A rule as `cg rule -o json` prints it. Unknown fields are ignored, and a kind
// this mod does not know still lists.
export type Rule = {
  kind: string
  tokens?: string[]
  pattern?: string
  message?: string
  as_basename?: boolean
  permit_unsafe_envs?: string[]
  sandbox?: string
}

export type RuleEntry = { layer: string; section: string; rule: Rule }
export type RuleFile = { layer: string; path: string; state: string }
export type Where = { layer: string; section: string }

export type Ls = {
  project_root: string
  paths: { global: string; project: string }
  files: RuleFile[]
  rules: RuleEntry[]
}

export type Written = {
  outcome: string
  layer: string
  section: string
  path: string
  rule: Rule
  count: number
  restart_required: boolean
  warnings: string[]
}

export type ProblemCode =
  | 'invalid'
  | 'conflict'
  | 'not_found'
  | 'lock_timeout'
  | 'failed'
  | 'unclassified'
  | 'unsupported_version'
  | 'no_cg'
  | 'old_cg'
  | 'usage'
  | 'not_json'
  | 'no_root'

export type Problem = {
  code: ProblemCode
  message: string
  existing?: Rule
  elsewhere?: Where[]
  path?: string
}

export type Listing =
  | { kind: 'none' }
  | { kind: 'ok'; ls: Ls }
  | { kind: 'failed'; problem: Problem }

export type Message =
  | { kind: 'none' }
  | { kind: 'done'; text: string; warnings: string[] }
  | { kind: 'problem'; problem: Problem }

// An add that came back as a conflict, held so the pane can offer a replace.
export type Conflict = {
  layer: WritableLayer
  section: Section
  rule: Rule
  existing?: Rule
}

export type Form = {
  layer: WritableLayer
  section: Section
  kind: Kind
  text: string
  message: string
  isAdvanced: boolean
  asBasename: boolean
  envs: string
  sandbox: string
}

declare module 'claude-code' {
  interface PluginState {
    'cg-rules': {
      declined: Shaped<Argv[]>
      unclassified: Shaped<string[]>
      listing: Shaped<Listing>
      message: Shaped<Message>
      conflict: Shaped<Conflict | null>
      form: Shaped<Form>
      denyLayer: Shaped<WritableLayer>
      restart: Shaped<boolean>
      root: Shaped<string | null>
    }
  }
}
