# Cloudflare Workers

These standards cover a Worker and the bindings it uses, such as D1, KV, R2, and static assets. The language rules
come from `languages/javascript.md` or `languages/typescript.md`. This file adds what the Workers platform changes.
Rules shared by every serverless platform are in `practices/serverless.md`.

## Entry Module

- The entry is an ES module whose default export is an object of handlers: `export default { async fetch(request, env,
  ctx) { ... } }`. Do not use the old service-worker syntax with `addEventListener`.
- `env` carries the bindings. Pass them down as arguments. Never stash `env` or a request in module scope. One isolate
  serves many requests, so module state leaks between them.
- Work that may finish after the response, such as a log write, goes to `ctx.waitUntil(promise)`. A promise left
  floating can be cut off when the response returns.
- Keep routing in the entry module, and keep handlers and domain logic in their own modules. The domain code takes
  plain values, not `env`, so it tests without a runtime.

## Configuration

- Use `wrangler.jsonc` for the Wrangler config. Cloudflare recommends it for new projects, and some newer settings
  exist only in JSON.
- Set `compatibility_date` when the project starts. Move it forward on purpose, in a commit of its own, after
  reading the changes between the two dates. Never let it drift to "today".
- Node built-ins need `nodejs_compat` on compatibility dates before 2026-08-04. Later dates turn it on by default. Use
  `node:` imports only for what the Workers runtime implements. Prefer the Web platform APIs it shares with browsers.
- Pin `wrangler` as a dev dependency, and run it through a Makefile target. Do not run it through `npx`.

## Types

- Generate the runtime and binding types with `wrangler types`. It writes `worker-configuration.d.ts` to match the
  compatibility date, the flags, and the bindings in the config. Commit the file.
- Regenerate it whenever the config changes. Have `make check` regenerate it and fail on a diff, so a binding cannot
  land without its type.
- Use the `@cloudflare/workers-types` package only in a library meant for several Workers.
- Worker code gets its own `tsconfig.json`, whose `types` holds the generated file and no `@types/node`. Node scripts
  beside it get another. See "tsconfig" in `languages/javascript.md`.

## Secrets

- Production secrets are set with `wrangler secret put <KEY>`, or `wrangler versions secret put <KEY>` under gradual
  deployments. They never appear in the config file.
- Local secrets go in `.dev.vars`. Use `.dev.vars` or `.env`, not both, since `.dev.vars` wins when both exist.
  Gitignore `.dev.vars*` and `.env*`.
- Commit a `.dev.vars.example` that names every secret with a placeholder value.

## Limits

Read the current limits at <https://developers.cloudflare.com/workers/platform/limits/> before designing around one.
The ones that shape code most often:

- CPU time per request is 10 ms on the Free plan. Paid defaults to 30 s, and `limits.cpu_ms` raises it to 5 minutes.
  Waiting on I/O does not count. Parsing, hashing, and re-encoding do.
- A request body is at most 100 MB on Free and Pro.
- A D1 row, string, or BLOB is at most 2,000,000 bytes.

Check every size and count at the boundary, before the work that would exceed it. Answer with a clear error, such as
413 for a body that is too large, instead of letting the platform kill the request.

## D1

- Manage the schema with D1 migrations. `wrangler d1 migrations create <db> <name>` writes a numbered SQL file into
  `migrations/`. `wrangler d1 migrations apply <db> --local` or `--remote` applies the pending ones. D1 records each
  applied migration in its `d1_migrations` table.
- A migration that has run anywhere but a developer's machine is never edited. Add a new one.
- Every query binds its values with `prepare(...).bind(...)`. Never build SQL from strings.
- Group writes that must land together with `batch()`, which runs them in one transaction.

## Testing

- Test Worker code inside the Workers runtime with `@cloudflare/vitest-plugin`, the integration Cloudflare
  recommends. It runs on Miniflare with real local bindings, so D1, KV, and R2 behave as they do in production.
- Do not fake a binding that the runtime provides locally. A fake proves only what its author believed the binding
  does.
- Test through the `fetch` handler, the way clients call the Worker. Test domain modules directly.
- Code in the same repo that runs only on Node, such as a publish script, keeps `node:test`. A Worker repo then has
  two runners, one per runtime. The Makefile's `test` target runs both.
- Apply migrations to the test database before the tests run, so the tests use the real schema.

## Deploying

- Deploy through a Makefile target that runs the checks first.
- Deploy to a staging environment before production when the Worker has users. Declare each environment under `env`
  in the config.
- A redeploy of the previous version undoes a code change. A D1 migration is not undone that way. Write migrations
  that the previous code version can still run against, and land the code that stops using a column before the
  migration that drops it.
