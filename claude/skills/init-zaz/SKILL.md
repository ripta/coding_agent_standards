---
name: init-zaz
description: |
  Scan the current project and generate a zaz.toml config file. Use when
  bootstrapping a new project to run under zaz. Reads the zaz configuration
  reference and the worked examples bundled with this skill.
model: sonnet
allowed-tools: Bash, Read, Write, Glob, Grep
---

Before scanning, read `${CLAUDE_SKILL_DIR}/configuration.md`, the zaz configuration
reference. Before writing, read every file in `${CLAUDE_SKILL_DIR}/examples/`. They
are the style reference for the generated file.

You generate a `zaz.toml` for the current project by scanning its files and
applying the schema documented above.

## Workflow

### 1. Check the zaz version

Run `zaz --version`. The reference's "Version notes" table says what each
release changed. Pick the schema to write from the installed version:

- **v2026.12.2 or later:** the full schema in the reference.
- **v2026.12.1:** the full schema. `${zaz:files}`, `${zaz:dirs}`, and
  `${zaz:prefix}` are empty on any run that no file change started. Use them
  only in an `on_change_only` task, and give startup tasks a whole-tree
  command such as `go test ./...`.
- **Older than v2026.12.1:** none of the keys that v2026.12.1 added. Prefix
  every `patterns` and `ignore` entry with `**/`. List `node_modules/` and
  `target/` in `ignore` yourself, since there are no default ignores. Write
  `[[group.daemon]]` before v2026.7.1, and `[[group.service]]` from it on. Tell
  the user that upgrading zaz unlocks readiness checks, lifecycle hooks, and
  environment loading.

When `zaz` is not installed, write the full schema, and tell the user that the
config needs zaz v2026.12.1 or later.

### 2. Check for existing config

Look for `zaz.toml` or `zaz.json` in the current directory. If one exists,
read it and confirm with the user before overwriting.

### 3. Scan for project signals

Look for these files and directories in the project root:

- `Cargo.toml`: Rust. Check `[[bin]]` entries and workspace members for
  binary names. Check `[workspace]` for monorepo layout.
- `go.mod`, `cmd/` subdirectory: Go. Binary names come from `cmd/<name>/`
  subdirs. Watch `**/*.go`, `go.mod`, `go.sum`.
- `package.json`: Node/TypeScript. Check `"scripts"` for `"start"`,
  `"dev"`, `"build"`, `"typecheck"`, `"lint"`. Watch `src/**`.
- `pyproject.toml`, `setup.py`, `requirements.txt`: Python.
- `Makefile`: read targets. Use them as task commands where appropriate.
- `Dockerfile`, `docker-compose.yml`: hints about what services run. A
  service started with `docker run` needs lifecycle hooks.
- `.envrc`, `mise.toml`, `.mise.toml`, `flake.nix`: an environment manager.
  Load it with `env_command`.
- `.env`, `.env.example`: a dotenv file. Check whether `.gitignore` lists it.
- Health or readiness routes, such as `/healthz`, `/health`, or `/ready`, and
  the port each server listens on: candidates for `ready_check`.
- Nested subdirectories that each contain one of the above: monorepo.
  Create one group per service with `working_dir` set.

Read whichever of these exist. Don't guess at contents; read them.

### 4. Classify each service

For each identifiable service or concern, decide:

- **Task**: runs to completion (fmt, lint, test, build). Use
  `on_change_only = true` for test/lint when they're slow and shouldn't
  run on startup.
- **Service**: long-running process that should stay up (server, watcher,
  vite, webpack, tailwind). Always prefer a service over a task that loops.

Tasks in one group run in parallel, and the group's services start once they
all pass. A group's task order in the file means nothing. When one step needs
another's output, chain them in one command with `&&`, or split them into
groups linked by `depends_on`. Keep a task that rewrites files, such as
`gofmt -w` or `prettier --write`, out of a group whose other tasks read those
files. Prefer a check-only form, such as `gofmt -l .`.

For each service, also decide:

- **Readiness.** When another group depends on it, give it a `ready_check`
  that probes what dependents need, such as the health route found in the
  scan. Without one, `depends_on` waits only for the process to spawn.
- **Lifecycle hooks.** A service that leaves zaz's process group never
  receives its signals. Examples are `docker run`, a wrapper that backgrounds
  its child, and a program that calls `setsid`. Drive it with `stop_command`
  and `kill_command`, and clear leftover state with `cleanup_command`. See
  `examples/docker-service.toml` and `examples/local-service-cleanup.toml`.
- **Restart hold.** Set `restart_hold` only on a service whose boot is slow
  enough that saves keep interrupting it. It needs a `ready_check`.

### 5. Choose watch patterns

Be specific:

- Match only the source files the group cares about.
- Ignore `build/`, `dist/`, test data, and generated files. zaz already
  ignores version control directories, `node_modules/`, and `target/`, so
  leave those out.
- Use `${zaz:dirs}` in test commands when the tool supports running a
  subset (e.g., `go test ${zaz:dirs}`). On a run that no file change started,
  it covers every matching directory. Step 1 says when that does not hold.

Patterns and ignores are relative to the config file's directory, never to a
group's `working_dir`. For monorepo groups, scope patterns to the service
subdirectory: `services/api/**/*.go`, not `**/*.go`.

### 6. Choose environment loading

- An `.envrc` or a `mise.toml`: set `env_command` to `direnv export json` or
  `mise env --json`, and list the file in `env_watch`. Set it in `[settings]`
  for one root file. Set it per group for per-directory files, as in
  `examples/monorepo-envrc.toml`.
- A committed `.env`: set `env_file`. A missing `env_file` fails load, so
  never point it at a gitignored file that a fresh clone lacks. Tell the user
  instead, and suggest `dotenv_if_exists` in an `.envrc`.
- A command that needs an inherited variable, such as `KUBECONFIG` or an
  `OP_SESSION_*` token, alongside an `env_command`: list it in
  `env_passthrough`.
- Inline `env` tables: only for a few fixed values the project does not
  already keep elsewhere.

### 7. Write the file

Emit the config as TOML. Add a one-line comment at the top describing the
project in the same style as the files in `examples/`. Write each group as an
`[[group]]` block with nested `[[group.task]]` and `[[group.service]]`
blocks indented with two spaces.

### 8. Validate

Run `zaz check zaz.toml` when zaz is installed. Fix every error it reports and
run it again until it passes. Its `not evaluated` notes are not errors. Pass
on a `missing` `env_file` note to the user.

After it passes, briefly explain each group: what it watches, what it builds,
and what service it keeps running. Name each readiness check, hook, and
environment source, and why it is there.

## Rules

- Never overwrite `zaz.toml` without confirmation
- Always read manifest files; never guess at script names, binary paths, or
  target directories
- Prefer services over looping tasks for long-running processes
- Separate build tasks from the service that runs the result
- Never rely on task order within a group to sequence steps
- Use `depends_on` when groups must sequence (e.g., backend must build
  before frontend starts), with a `ready_check` on the service the dependent
  group needs
- Keep `debounce` at the default (100ms) unless the scan reveals a clear
  reason to change it (e.g., `package.json` uses vite, which saves burst
  files, so 200ms is reasonable)
- Use `no_pty = true` only for tools that don't need color or interactive
  output (CI-style commands, JSON-output services), and for a service whose
  hooks drive a container
- Bound a task with `run_timeout`, never with a `timeout` wrapper in its
  command. Leave it unset unless a task may legitimately run past 4 hours
- Name tasks and services from the command, not from the service name, so
  the TUI output is self-describing (`fmt`, `test`, `build`, `server`, not
  `api-build`, `api-run`). A task and a service in one group cannot share a
  name
