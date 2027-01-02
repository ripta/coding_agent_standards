// OpenCode supplies a few packages to a plugin, and solid-js and OpenTUI to its TSX files only. A
// value import of any other package loads under `bun test`, where all of them are installed, and
// fails in OpenCode.
import { expect, test } from 'bun:test'
import { readdirSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

const ROOT = resolve(import.meta.dir, '..')

// The bare specifiers each extension may import a value from. Node's own modules are the runtime's,
// and the server part is the one that uses them.
const ALLOWED = {
  ts: ['@opencode/plugin', 'node:fs/promises', 'node:path'],
  tsx: ['@opencode/plugin', '@opencode/plugin/tui', '@opentui/solid', 'solid-js'],
}

for (const [loader, allowed] of Object.entries(ALLOWED) as [keyof typeof ALLOWED, string[]][]) {
  test(`a .${loader} file imports only the packages it is given`, () => {
    const files = [ROOT, join(ROOT, 'run-progress')].flatMap(dir =>
      readdirSync(dir).filter(name => name.endsWith(`.${loader}`)).map(name => join(dir, name)))
    expect(files.length).toBeGreaterThan(2)

    const transpiler = new Bun.Transpiler({ loader })
    const found = files.flatMap(file => {
      const source = readFileSync(file, 'utf8')
      // The transpiler adds an import for JSX that the file never wrote, which OpenCode's does not.
      return transpiler.scanImports(source)
        .filter(i => source.includes(`'${i.path}'`) || source.includes(`"${i.path}"`))
        .filter(i => !i.path.startsWith('.') && !allowed.includes(i.path))
        .map(i => `${file}: ${i.path}`)
    })
    expect(found).toEqual([])
  })
}
