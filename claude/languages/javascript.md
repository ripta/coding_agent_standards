# JavaScript Standards

These standards cover JavaScript that runs without a build step, on Node, in a browser as native modules, or on a
runtime such as Cloudflare Workers. A project that bundles, or that wants types in the source, uses
`typescript.md` instead. The two docs share naming, Biome, and pnpm, so moving a project from one to the other changes
little.

## Naming

- Classes: PascalCase (`ResultStore`)
- Functions and variables: camelCase (`validateResult`, `maxShots`)
- Constants: SCREAMING_SNAKE_CASE (`MAX_RESULT_BYTES`)
- Files: kebab-case (`fake-d1.js`, `pull-results.js`)
- JSDoc type names: PascalCase, with no `I` or `T` prefix

## Project Structure

```text
src/
  main.js               entry point and wiring only
  <domain>/             pure logic, no I/O
  <adapter>/            platform, network, and storage edges
bin/                    executables, each with a shebang
tests/                  integration and cross-module tests
package.json
pnpm-lock.yaml
tsconfig.json           type checking only, never emits
biome.json
Makefile
```

- The entry point wires modules together. It holds no logic.
- Keep pure domain code in its own directory with no platform imports. Enforce that with Biome's
  `noRestrictedImports`, as in `typescript.md`, not with a comment.
- Unit tests live next to the code (`foo.js` → `foo.test.js`). Cross-module tests go in `tests/`.
- Browser code lives in `.js` files that the page loads with `<script type="module">`. Do not inline script in HTML.
  An inline script escapes Biome and the type checker.

## Language Level

- Write current ECMAScript: `const` and `let`, arrow functions, classes, optional chaining, `??`, top-level `await`,
  and private `#fields`. Never `var`.
- Target what the project's runtimes support natively. There is no transpiler to paper over a gap.
- Use `===` and `!==`. Biome's recommended rules enforce this.
- Use numeric separators for large literals (`200_000`).

## Modules

- ESM only. Set `"type": "module"` in `package.json`. No CommonJS, and no `require`.
- Every file is `.js`. Do not use `.mjs` or `.cjs`. An executable in `bin/` is `.js` with a `#!/usr/bin/env node`
  line and the executable bit set.
- Import with the full relative path and extension: `import { parse } from "./parse.js"`. Node does not resolve bare
  directories or missing extensions.
- Import Node's built-ins with the `node:` prefix: `import { readFile } from "node:fs/promises"`.
- Use named exports. A default export is only for a contract that demands one, such as a Worker's entry module.
- No barrel `index.js` files. Import from the defining module.
- Biome's assist sorts imports. Do not hand-order them.

## Types

Type-check every JavaScript project with `tsc` reading JSDoc. The types live in comments, so there is still no build
step. `tsc` checks and never emits.

- Turn checking on for every file with `checkJs` in `tsconfig.json`. Do not scatter `// @ts-check` lines, and never
  use `// @ts-nocheck`.
- Annotate every exported function with `@param` and `@returns`. Let inference handle locals.
- Declare shared shapes with `@typedef` in the module that owns them. Import a type with the `@import` tag:
  `/** @import { Result } from "./result.js" */`.
- Use tagged unions for state that varies by kind, with a `kind` discriminant.
- Never use `any`, or the `*` type that means the same. Use `unknown` and narrow.
- A cast, `/** @type {Foo} */ (value)`, is reserved for what the checker cannot see. A comment says why.
- Suppress a single error with `// @ts-expect-error` and a reason. Never use `// @ts-ignore`, which stays silent once
  the error is gone.
- Model absence with `undefined`. Use `null` only where an external format, such as JSON or SQL, requires it.
- Validate data at the boundary where it enters, such as a request body or a file. Inside that boundary, trust the
  types.

### tsconfig

Start from this and change it only with a reason:

```json
{
  "compilerOptions": {
    "target": "ES2023",
    "lib": ["ES2023"],
    "module": "NodeNext",
    "moduleResolution": "NodeNext",
    "moduleDetection": "force",
    "types": ["node"],

    "allowJs": true,
    "checkJs": true,
    "noEmit": true,

    "strict": true,
    "noUncheckedIndexedAccess": true,
    "noImplicitOverride": true,
    "noFallthroughCasesInSwitch": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "exactOptionalPropertyTypes": true,

    "skipLibCheck": true
  },
  "include": ["src", "bin", "tests"]
}
```

- `NodeNext` makes the checker resolve imports the way Node does, extensions included.
- `types` names each ambient package. `@types/node` is a dev dependency for Node code. Browser code adds `"DOM"` and
  `"DOM.Iterable"` to `lib`. A Worker uses the types its platform generates instead; see
  `practices/cloudflare-workers.md`.
- Code for two runtimes, such as a Worker and the Node scripts beside it, gets one `tsconfig.json` per runtime. Each
  one names its own `include` and `types`, so Node globals never type-check in Worker code.

## Formatting & Linting

- Use Biome for both formatting and linting, with the baseline `biome.json` from `typescript.md`. No ESLint, no
  Prettier.
- Biome does not replace the type checker. `tsc` stays in the gate.

## Dependencies

- Use `pnpm` exclusively. No npm, yarn, or bun. Do not run tools through `npx` or `pnpm dlx`, which fetch an unpinned
  version.
- Commit `pnpm-lock.yaml`. Pin the manager in `packageManager`.
- Set an `engines.node` range and honour it. Target the current Active LTS line, which is Node 26 as of November 2026.
- Prefer Node's built-ins, such as `fetch`, `node:test`, and `node:util`'s `parseArgs`, to a package. Prefer a
  zero-dependency solution for anything under about 50 lines.
- Dev dependencies carry the toolchain: `typescript`, `@biomejs/biome`, `@types/node`, and any platform CLI. A
  runtime dependency is a design decision.

## Testing

- Test with `node:test` and `node:assert/strict`. No test framework to install.
- Code that runs on another runtime is tested in that runtime. A Worker's tests run inside the Workers runtime. See
  "Testing" in `practices/cloudflare-workers.md`.
- Run the suite with explicit globs: `node --test "src/**/*.test.js" "tests/**/*.test.js"`. Quote them so Node expands
  them, not the shell.
- Measure one test file alone: `node --test src/foo.test.js`.
- Inject the clock. Use `mock.timers` from `node:test` instead of real waits.
- Fake external I/O with a stand-in that keeps the real contract, such as an in-memory store behind the same
  interface. See `practices/testing.md`.

## Errors

- Throw `Error` or a subclass, never a string or a plain object.
- When rethrowing, keep the original with `cause`: `throw new Error("cannot read config", { cause: err })`.
- A subclass carries a stable `code` field for callers to branch on. Never branch on the message text.
- Never leave a promise floating. `await` it, return it, or hand it to an owner that reports its failure.

## Build & Commands

- A Makefile wraps the package scripts. Agents call `make`, not `pnpm run`.
- See [`makefile.md`](../practices/makefile.md) for help, `.PHONY`, and target naming conventions
- Targets: `install`, `dev`, `check`, `test`, `lint`, `fmt`, `clean`
- `make check` runs `tsc`. `make lint` runs `biome check .`. `make fmt` runs `biome check --write .`.
- `make test` runs `node --test` with the globs above.

## Comments

- Comments explain WHY, not WHAT
- Document non-obvious invariants at the definition, not the call site
- Use `// TODO(name):` for tracked work and `// FIXME:` for known issues
- JSDoc carries types and the contract. Do not repeat in prose what the tags already say.
