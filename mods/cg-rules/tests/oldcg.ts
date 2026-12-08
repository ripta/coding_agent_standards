import type { Captured } from './captured'

// What a cg with no `cg rule` command does with the mod's own argv. Observed on
// 2026-12-08 by running the installed cg with `rule ls -o json --project-root DIR`.
export const oldShorthand: Captured = {
  code: 1,
  stdout: '',
  stderr: "Error: unknown shorthand flag: 'o' in -o\n",
}

// The same binary without -o. Observed on 2026-12-08.
export const oldLongFlag: Captured = {
  code: 1,
  stdout: '',
  stderr: 'Error: unknown flag: --project-root\n',
}

// The multicall spelling, from a report of the installed binary on 2026-12-08.
export const oldCommand: Captured = {
  code: 2,
  stdout: '',
  stderr: 'Error: unknown command "rule" for "rt cg"\n',
}
