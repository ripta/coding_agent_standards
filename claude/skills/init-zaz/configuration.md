# Project configuration

Reference for the project-level zaz config file (`zaz.toml` or `zaz.json`). It covers every field, default, and
validation rule a config author needs.

This is a trimmed copy of `docs/configuration.md` from zaz v2026.12.4. The config schema there is the same as in
v2026.12.1. Upstream also describes runtime behavior, such as restart ordering and log storage, which this copy leaves
out. When zaz adds a key, refresh this copy and the files in `examples/` from the new tag.

## Version notes

`zaz --version` prints the installed version. These releases changed what a config may say:

| Version | Change |
|---------|--------|
| v2026.7.1 | `[[group.service]]` replaces `[[group.daemon]]`, which stays as a deprecated alias. |
| v2026.12.1 | `patterns` and `ignore` are relative to the config directory. Before, each glob was tested against the changed file's absolute path, so an entry matched only when it started with `**/`. |
| v2026.12.1 | Default ignores apply to every group. |
| v2026.12.1 | New keys: the service lifecycle hooks, `ready_check` and its tuning, `restart_hold`, `run_timeout`, the `env_*` keys, and `[settings] name`. |
| v2026.12.1 | A relative `working_dir` resolves against the config directory, not the directory the daemon started in. |
| v2026.12.1 | Unknown keys are rejected at every level. |
| v2026.12.2 | `${zaz:files}`, `${zaz:dirs}`, and `${zaz:prefix}` cover every matching file on a run that no file change started. Up to v2026.12.1 they were empty on such a run. |

v2026.7.1 rejects the new keys in `[settings]`, on a task, or on a service. It drops the `env_*` keys from a group in a
TOML config without an error, and starts that group's processes with no loaded environment.

A `**/` prefix on every pattern and ignore works on every version. On v2026.12.1 and later it also matches the same
path in any subdirectory, so it is less precise there.

## Overview

A project config is committed alongside the project it controls. It declares the watch groups, tasks, services, and
global settings that zaz will operate on. TOML and JSON forms describe the same schema. The only differences are the
table syntax and a small set of singular/plural aliases listed below.

## File discovery

zaz walks upward from the current working directory looking for `zaz.toml` first, then `zaz.json`. It stops at the
first directory holding either. The global `--config` flag overrides discovery. When `--config` points at a file, the
format is detected from the extension (`.toml` or `.json`).

## Schema validation policy

Project config rejects unknown keys at every level, in TOML and JSON. Each unknown key is a validation error with the
code `unknown_key` and a did-you-mean hint. A `run_timeout` on a group or a service gets a hint that says where the key
applies instead. Every unknown key in the file is reported in one pass. There is no `version` field. Schema evolution
is backwards-compatible by policy.

`zaz check` validates a config without starting the daemon.

## TOML/JSON aliases

The TOML form uses singular keys for the array-of-tables blocks. The JSON form uses plural keys for the corresponding
arrays. Either spelling is accepted in either format.

| TOML (singular) | JSON (plural) | What it holds |
|-----------------|---------------|---------------|
| `[[group]]` | `"groups"` | Watch groups. |
| `[[group.task]]` | `"tasks"` | Run-to-completion tasks within a group. |
| `[[group.service]]` | `"services"` | Long-running services within a group. |

## `[settings]`

Global settings that apply to the whole config.

| Field | Type | Default | Notes |
|-------|------|---------|-------|
| `shell` | string | unset | Shell used to run task/service commands. Falls back to `$SHELL` when unset. `env_command` falls back to `/bin/sh` instead. |
| `debounce` | duration | `100ms` | File-change batching window. Alias: `debounce_ms`. |
| `log_format` | enum | `pretty` | Log output format. See [`log_format`](#log_format). |
| `name` | string | the config directory's name | The project's name in a workspace, as in `project/group`. Must be non-empty, hold no `/`, and be unique in the workspace. Only a workspace uses it. |
| `env_file` | string | unset | `KEY=VALUE` file loaded into every process. See [Environment loading](#environment-loading). |
| `env_command` | string | unset | Command whose JSON output is loaded into every process. |
| `env_watch` | array of string | empty | Files whose changes re-run `env_command`. Requires `env_command`. |
| `env_passthrough` | array of string | empty | Extra inherited variable names or `PREFIX_*` patterns that the base environment keeps. |
| `env_command_timeout` | duration | `120s` | Deadline for each `env_command`. Requires an `env_command` somewhere in the config. |
| `run_timeout` | string or duration | `"auto"` | Time limit of a task run whose task sets none. Takes `"auto"` or a duration. See [Time limits](#time-limits). |

`[settings]` has no inline `env` table.

```toml
[settings]
shell = "bash"
debounce = "200ms"
log_format = "json"
```

## `[variables]`

User-defined string variables for `${var}` substitution. Substitution applies to task and service `command` strings,
to the lifecycle hooks and `ready_check`, and to `env_command`. It does not apply to `env`, `working_dir`, `env_file`,
or `env_watch` values. Those are always literal.

```toml
[variables]
build_dir = "./build"
test_flags = "-v --race"
```

Substitutions use `${name}` syntax. Use `\$` to write a literal `$` that is not treated as the start of a substitution.

A name that neither `[variables]` nor a built-in below defines is a validation error in a task or service `command`, a
lifecycle hook, and `ready_check`.

### Built-in variables

| Variable | Expansion |
|----------|-----------|
| `${zaz:files}` | Space-separated, shell-quoted list of changed file paths. |
| `${zaz:dirs}` | Sorted, deduplicated parent directories of the changed files. |
| `${zaz:root}` | Path of the directory containing the loaded config file. |
| `${zaz:prefix}` | Deepest directory that is an ancestor of every changed file. |

In a group's commands, the changed files are the ones that group's own `patterns` and `ignore` select. A file that
only another group matches is left out.

A run that no file change started has no changed files. The three file built-ins then cover every file that the
group's `patterns` and `ignore` select. That holds at startup, on a reload, and on a manual restart.

So `go test ${zaz:dirs}` tests every directory with Go files at startup, and the changed directories after a save. Up to
v2026.12.1 the three were empty on such a run instead.

A task such as `gofmt -w ${zaz:files}` rewrites every matching file at startup. Set `on_change_only` on a task that
should touch only what you save.

The system limits how long a command can be. Linux allows 128 KiB, and macOS about 1 MiB with the environment
included. A longer one never starts, and the task fails. For a large project, use a command that takes a whole
directory instead, such as `go test ./...`.

A deleted file counts as changed, so a path in the list may no longer exist.

The file built-ins `${zaz:files}`, `${zaz:dirs}`, and `${zaz:prefix}` are rejected in a service's lifecycle hooks, in
`ready_check`, and in `env_command`.

### Shell-quoting rules

Substituted values are left bare when every character matches `[A-Za-z0-9_./-]`. Otherwise the value is wrapped in
single quotes, with embedded `'` escaped as `'\''`. The same rule is applied to each path inside `${zaz:files}` and
`${zaz:dirs}`.

## Groups (`[[group]]`)

A group pairs a set of file patterns with the tasks and services that should react when those files change.

| Field | Type | Default | Notes |
|-------|------|---------|-------|
| `name` | string | required | Unique within the config; non-empty. |
| `patterns` | array of glob | empty | Globs that select files to watch. |
| `ignore` | array of glob | empty | Globs that exclude files from `patterns`, on top of the [default ignores](#default-ignores). |
| `depends_on` | array of string | empty | Names of other groups that must be `Ready` before this one starts or restarts. See [Dependency order](#dependency-order). |
| `working_dir` | string | unset | CWD for tasks/services; defaults to the config file's directory. A relative path resolves against the config directory. |
| `env` | table | empty | Environment variables merged into every task and service in the group. |
| `env_file` | string | unset | `KEY=VALUE` file loaded into every task and service in the group. |
| `env_command` | string | unset | Command whose JSON output is loaded into every task and service in the group. Runs in the group's working directory. |
| `env_watch` | array of string | empty | Files whose changes re-run `env_command`. Requires `env_command`. |
| `tasks` | array | empty | See [Tasks](#tasks-grouptask). TOML alias: `[[group.task]]`. |
| `services` | array | empty | See [Services](#services-groupservice). TOML alias: `[[group.service]]`. |

A group with no `patterns`, no `tasks`, and no `services` is rejected by validation as empty.

```toml
[[group]]
name = "backend"
patterns = ["services/api/**/*.go", "go.mod", "go.sum"]
ignore = ["**/*_test.go", "**/testdata/**"]
working_dir = "./services/api"
env = { GOFLAGS = "-mod=readonly" }
```

### Patterns

`patterns` and `ignore` are relative to the config directory, like every other relative path in the config. `go.mod`
matches the `go.mod` beside `zaz.toml`, and `src/**/*.go` matches Go files under its `src`. A leading `./` names the
config directory too. zaz watches only the config directory, so a pattern for a file outside it never fires.

`working_dir` does not change what a pattern is relative to. A group with `working_dir = "services/api"` still names
its files as `services/api/**/*.go`.

`*` matches `/`, so `*.txt` matches a `.txt` file at any depth. Use `**/` to say so plainly.

zaz does not watch through a symlink to a directory. When `web` links to `packages/web`, a save there matches
`packages/web/**` and never `web/**`. Name the real directory in `patterns` and `ignore`.

A group's `ignore` narrows only its own `patterns`. Another group whose `patterns` match the file still runs.

### Default ignores

The default ignores apply to every group. They cover version control directories, `node_modules/`, `target/`, and
editor swap and backup files. A pattern that names such a file still never fires. `zaz list-default-ignores` prints
the list. `build/`, `dist/`, and generated files are not on it, so a group that watches near them must ignore them.

### Dependency order

A group with `depends_on` starts once every group it lists is `Ready`. It is skipped when one of them fails or is
skipped. A group is `Ready` once its tasks pass and its services are up. A service with a `ready_check` counts as up
once the check passes. One without counts as up the moment it spawns.

`depends_on` orders a restart the way it orders a start. A group behind a restarting group restarts once, after every
dependency of its own that is restarting is `Ready` again.

Use `depends_on` to sequence work. Tasks within one group do not run in order.

## Tasks (`[[group.task]]`)

Tasks run to completion. Each task lives inside a group. Tasks in one group run in parallel, and the group's services
start once they all pass. To run steps in order, chain them in one command with `&&`, or put them in groups linked by
`depends_on`.

| Field | Type | Default | Notes |
|-------|------|---------|-------|
| `name` | string | derived | Display name. Derived from `command` when unset; see below. Unique among the group's tasks and services. |
| `command` | string | required | Shell command to run; non-empty. |
| `on_change_only` | bool | `false` | When `true`, the task does not run on initial startup or on a group restart. A file change runs it, and so does a restart of the task itself. |
| `run_timeout` | string or duration | inherits | Time limit of a run. Takes `"auto"` or a duration. Unset takes the `[settings]` value. See [Time limits](#time-limits). |
| `silence` | enum | `none` | Which output streams to hide from displays. Hidden lines stay in the log store. See [`Silence`](#silence). |
| `working_dir` | string | inherits | Overrides the group's `working_dir` for this task. A relative path resolves against the config directory. |
| `env` | table | empty | Per-task variables; merged on top of the group's `env`. |
| `env_file` | string | unset | `KEY=VALUE` file loaded into this task. |
| `env_command` | string | unset | Command whose JSON output is loaded into this task. Runs in the task's working directory. |
| `env_watch` | array of string | empty | Files whose changes re-run `env_command`. Requires `env_command`. |

When `name` is unset, zaz derives a display name from `command` by taking words up to the first character in `-`, `$`,
`|`, `>`, or `<`. So `cargo build --release` derives to `cargo build`, while `cargo --version` and `cargo -V` both
derive to `cargo` and would collide. The duplicate-task-name validator detects this and points at the `name` field as
a fix.

A file change never cuts a running task short. It queues one rerun, which starts when the run ends.

### Time limits

Every task run has a time limit. A task's own `run_timeout` sets it. A task that sets none takes the `[settings]`
`run_timeout`. With neither, the limit is `"auto"`, which today is 4 hours. A group has no `run_timeout`, and neither
does a service.

No value turns the limit off. Zero is rejected.

A run on `"auto"` that passes 30 minutes logs one warning. To let a task run longer than the default, give it a
`run_timeout` longer than any run, such as `"100y"`. A bare integer is milliseconds, so `run_timeout = 900` stops each
run after 900 milliseconds.

A run that passes its limit gets SIGTERM, then SIGKILL two seconds later. The run fails, and so does its group.

Bound a task with `run_timeout`, not with GNU `timeout` in its command. A `timeout` that the shell does not exec moves
into a process group of its own, and zaz's stop then misses the command.

## Services (`[[group.service]]`)

Services are long-running processes that zaz keeps alive and restarts on relevant file changes. They also restart when
a group that their group depends on restarts.

The TOML table `[[group.daemon]]` and the JSON `daemons` key are accepted as deprecated aliases. New configs should use
`[[group.service]]`.

| Field | Type | Default | Notes |
|-------|------|---------|-------|
| `name` | string | derived | Same derivation rule as task `name`. Unique among the group's tasks and services. |
| `command` | string | required | Shell command to run; non-empty. |
| `cleanup_command` | string | unset | Runs in the background before every spawn, including the first. Clears state a prior run left behind. |
| `ready_check` | string | unset | Reports whether the service has finished starting. Zero exit means ready. Unset means spawning counts as ready. |
| `stop_command` | string | unset | Stops the service instead of signalling its process group, on restart and on shutdown alike. Conflicts with `signal`. |
| `kill_command` | string | unset | Force kills the service instead of sending SIGKILL once `stop_timeout` elapses. |
| `signal` | enum | `SIGTERM` | Signal sent on restart. See [`Signal`](#signal). |
| `stop_timeout` | duration | `10s` | How long to wait for an exit after the stop before force killing. Also bounds `stop_command` itself. |
| `kill_timeout` | duration | `10s` | How long `kill_command` gets to end the service before SIGKILL takes over. Requires `kill_command`. |
| `ready_poll_interval` | duration | `100ms` | How long to wait between `ready_check` runs. Requires `ready_check`; must be non-zero. |
| `ready_timeout` | duration | `30s` | How long `ready_check` may keep failing before the service is treated as failed to start. Requires `ready_check`. |
| `restart_hold` | string or duration | `"off"` | Holds back a restart while the service is still booting. Takes `"off"`, `"until_ready"`, or a duration. Any value but `"off"` requires `ready_check`. See [Holding a restart during a boot](#holding-a-restart-during-a-boot). |
| `no_pty` | bool | `false` | Disable PTY allocation. PTY is on by default so tools like `tailwind --watch` work. Without a PTY, the service's stdout and stderr are logged as separate streams. |
| `silence` | enum | `none` | Which output streams to hide from displays, for the service and its hooks. See [`Silence`](#silence). |
| `delay` | duration | unset | Wait this long after preceding tasks before starting. Delays of services started together add up in start order. Alias: `delay_ms`. |
| `working_dir` | string | inherits | Overrides the group's `working_dir` for this service. A relative path resolves against the config directory. |
| `env` | table | empty | Per-service variables; merged on top of the group's `env`. |
| `env_file` | string | unset | `KEY=VALUE` file loaded into this service and its hooks. |
| `env_command` | string | unset | Command whose JSON output is loaded into this service and its hooks. Runs in the service's working directory. |
| `env_watch` | array of string | empty | Files whose changes re-run `env_command`. Requires `env_command`. |

```toml
[[group.service]]
name = "server"
command = "./bin/server"
signal = "SIGUSR2"
delay = "500ms"
no_pty = true
```

### Lifecycle hooks

zaz spawns every service in its own process group and stops it by signalling that group. A service that leaves the
group never receives those signals. Examples are one that calls `setsid`, a wrapper script, and a `docker run` whose
container belongs to the Docker daemon. `cleanup_command`, `stop_command`, and `kill_command` replace the parts of that
lifecycle that assume a well-behaved local child. A service that sets none of them behaves as before.

`cleanup_command` runs immediately before every spawn, including the first. There is no "restart only" mode, since a
crashed service's leftover state looks exactly like a first start. The hook has no timeout. A hook that hangs holds its
service until the hook ends.

`stop_command` replaces the signal everywhere a service is stopped: on restart, on daemon shutdown, and on config
reload. That is why setting `signal` beside it is rejected.

A stop proceeds in a fixed order:

1. The stop runs: `stop_command` if set, otherwise the configured signal.
2. `stop_timeout` starts. Nothing further happens if the service exits inside it.
3. When the window closes, a `stop_command` process still running is killed.
4. Then the force kill: `kill_command` if set, otherwise SIGKILL to the service's process group.
5. A `kill_command` starts `kill_timeout`. When that window closes, SIGKILL goes to the service's process group.

Every hook is best-effort. A nonzero exit is reported and the start or stop proceeds anyway. A stop or kill hook whose
variables fail to expand falls back to the signal.

zaz observes only the local process it spawned. It cannot know whether a container or a remote job behind it is gone.
`examples/docker-service.toml` and `examples/local-service-cleanup.toml` show both cases.

### Readiness checks

A service reads `Running` the instant it spawns. Spawned is not the same as listening on a port. `ready_check` closes
that gap. zaz runs it after the spawn and treats the service as ready only once it exits zero. The first probe runs
immediately, then every `ready_poll_interval`. Probes never overlap.

A service reads `Starting` while its check window is open. A check that keeps failing past `ready_timeout` marks the
service `Failed`, fails its group, and skips every group waiting behind it. zaz leaves the process running.

A group becomes `Ready` only once every service in it with a `ready_check` has passed. Groups listing it in
`depends_on` wait on that. This is what the feature is for: a dependent starts once the thing it depends on can take
work. Without a check, `depends_on` waits only for the process to spawn.

A check runs in its service's environment and expands `[variables]`. Typical checks are `curl -sf <url>/healthz`, a
port probe, or `docker inspect` for a container's health status.
`examples/http-service-readiness.toml` and `examples/docker-service-readiness.toml` show both.

### Holding a restart during a boot

A save during a slow boot stops the process before it is ever ready. `restart_hold` lets the boot finish first. zaz
records that a restart is owed, and sends it when the hold ends. Several saves during one boot lead to one more
restart, not one each.

| Value | Effect |
|-------|--------|
| `"off"` | Restart at once. This is the default. |
| `"until_ready"` | Hold until the readiness window closes, by a passed check or by `ready_timeout`. |
| A duration, such as `"5s"` | The same, but hold for at most this long. |

A hold costs time. A save that fixes a hung boot waits for the hold to end, which under `"until_ready"` can be the
whole `ready_timeout`. The newest code also arrives later. Use a hold only for a service whose boot is slow enough that
saves keep interrupting it. Set `ready_timeout` above the longest boot.

## Environment loading

Three sources can add to a process's environment, beyond the inline `env` table. All three are optional, and each
exists at `[settings]`, group, task, and service level.

- `env_file` names a `KEY=VALUE` file that zaz parses itself.
- `env_command` names a shell command that prints a JSON object of variables. `direnv export json` is the typical
  one. It replaces wrapping every `command` in `direnv exec . <command>`. `mise env --json` and
  `dotenvx get --format json` also fit. `nix print-dev-env --json` does not. Reach a Nix dev shell through direnv's
  `use flake` instead.
- `env_watch` lists files whose changes re-run an `env_command`. It takes literal files and no globs.

Leave all of them unset and a process gets the daemon's inherited environment, plus the inline `env` tables. The
lifecycle hooks and `ready_check` run in their service's environment.

zaz reads every `env_file` and runs every `env_command` when it loads or reloads the config. It also watches every
`env_file` and every path in `env_watch`. A change re-evaluates the affected sources and rebuilds only the groups whose
environment changed.

### Precedence

A process's environment is built in order. A later source wins.

1. The starting environment. This is the base environment when any level in the process's chain sets `env_command`.
   Otherwise it is the daemon's inherited environment.
2. The `[settings]` level: `env_file`, then `env_command`.
3. The group level: `env_file`, then `env_command`, then the inline `env` table.
4. The task or service level: `env_file`, then `env_command`, then the inline `env` table.

An inline `env` above a level's `env_command` is input to that command, which can override it. Put a hand-written
override at or below the command's level.

### Base environment

A process whose chain sets `env_command` starts from a fixed base instead of the daemon's inherited environment. The
base keeps `HOME`, `PATH`, `USER`, `LOGNAME`, `SHELL`, `TERM`, `LANG`, `TMPDIR`, `TZ`, `LC_*`, `XDG_*`,
`SSH_AUTH_SOCK`, `DISPLAY`, `WAYLAND_DISPLAY`, `DBUS_SESSION_BUS_ADDRESS`, `CI`, the proxy variables, `SSL_CERT_FILE`,
and `SSL_CERT_DIR`. Every other inherited variable is dropped, including `KUBECONFIG` and `AWS_PROFILE`.

`env_passthrough` in `[settings]` adds names to the base. An entry is a variable name or a `PREFIX_*` pattern. A bare
`*` is rejected.

```toml
[settings]
env_passthrough = ["KUBECONFIG", "OP_SESSION_*", "DIRENV_CONFIG"]
```

### Working directories

| Source | Resolves against |
|--------|------------------|
| `env_file` at any level | The config directory. |
| `env_command` | The level's effective working directory. |
| `env_watch` | The `env_command`'s working directory. |

The effective working directory of `env_command` is the config directory for `[settings]`. For a group it is the
group's `working_dir`, or the config directory when that is unset. For a task or service it is its own `working_dir`,
or its group's.

So a group with `working_dir = "services/api"` and `env_file = ".env"` reads `.env` in the config directory, while its
`env_command` runs in `services/api`. Write `env_file = "services/api/.env"` to read the service's own file. direnv,
mise, and Nix find their configuration from the directory they run in, so per-directory `.envrc` files in a monorepo
work with no extra config. `examples/monorepo-envrc.toml` shows this.

### `env_file` format

An `env_file` uses a portable subset of the dotenv format. Every point where dotenv dialects disagree is a parse error.

- A line is blank, a full-line `#` comment, or `KEY=VALUE` with an optional `export` prefix.
- A key matches `[A-Za-z_][A-Za-z0-9_]*`. Whitespace around `=`, a bare `KEY`, and a duplicate key are errors.
- An unquoted value may not contain whitespace, `#`, quotes, `$`, or `\`. A comment after a value is an error.
- A single-quoted value is literal and stays on one line. It is how to write a `$`.
- A double-quoted value may span lines. Its only escapes are `\n`, `\"`, and `\\`. A `$` inside double quotes is an
  error.
- There is no expansion. `DATABASE_URL=postgres://${DB_USER}@localhost` fails to parse.

A missing `env_file` fails load. A fresh clone without a gitignored `.env` fails until the file exists. For an optional
file, use an `env_command` such as `direnv export json` with `dotenv_if_exists .env.local` in the `.envrc`.

### `env_command` output

The command runs under `settings.shell` when set, else `/bin/sh`. Its stdout must be empty or one JSON object whose
values are strings or `null`. A string sets the variable, and `null` unsets it. A non-zero exit fails load.

The command runs with stdin closed, so a command that prompts, such as `op signin`, fails at once. A daemon that an MCP
client launched may not have `direnv` on its `PATH`. The command then fails with exit 127.

### Things to know

- `direnv allow` is not watched. Run `zaz reload` after it.
- Do not list a file in `env_watch` that the command rewrites on every run.
- A missing `.envrc` reads as an empty environment, so a typo in `working_dir` loads nothing. `zaz show-env` lists such
  a source with `produced no keys`.

## Enums

### `Silence`

Controls which output streams a process hides from displays. A silenced line is still kept in the log store, and the
API returns it. `zaz run-tasks` prints a task's silenced lines if the task fails.

| Value | Effect |
|-------|--------|
| `none` | Nothing is silenced (default). |
| `stdout` | Silence stdout. |
| `stderr` | Silence stderr. |
| `all` | Silence both streams. |

A service that runs under a PTY logs one combined stream, so only `all` silences its output. Set `no_pty = true` to
silence one stream.

### `Signal`

| Value | Notes |
|-------|-------|
| `SIGTERM` | Polite termination request (default). |
| `SIGINT` | Equivalent to a Ctrl-C interrupt. |
| `SIGHUP` | Common "reload your config" convention. |
| `SIGKILL` | Cannot be caught; use sparingly. |
| `SIGQUIT` | Termination with a core dump on most systems. |
| `SIGUSR1` | User-defined; meaning is up to the program. |
| `SIGUSR2` | User-defined; meaning is up to the program. |

### `log_format`

| Value | Effect |
|-------|--------|
| `pretty` | Human-readable structured logs (default). |
| `plain` | Plain-text log lines without structured fields. |
| `json` | Newline-delimited JSON; one event per line. Process output is JSON too. |

zaz reads the format once, when a process starts. A reload does not change it.

## Duration parsing

Duration-typed fields (`debounce`, `delay`, `stop_timeout`, `kill_timeout`, `ready_poll_interval`, `ready_timeout`,
`env_command_timeout`) accept three input forms:

- A human-readable string parsed by `humantime`: `"500ms"`, `"2s"`, `"1m30s"`, `"1s 500ms"`.
- A non-negative integer, interpreted as milliseconds. Negative integers are rejected.
- The legacy `*_ms` alias key (`debounce_ms`, `delay_ms`), which only accepts integer milliseconds. New configs should
  prefer the human-readable form.

`restart_hold` accepts the first two forms, beside `"off"` and `"until_ready"`. `run_timeout` accepts the first two
forms, beside `"auto"`. Neither has a `*_ms` alias.

## Validation rules

All validation runs at load time and collects every error it finds before returning. `zaz check` reports the same
errors, and `zaz check --json` adds a code to each.

| Rule | Error format |
|------|--------------|
| Empty group name | `group[{i}]: name cannot be empty` |
| Duplicate group name | `group[{j}]: duplicate name '{name}' (first defined at group[{i}])` |
| Group has no patterns and no commands | `group '{name}': has no patterns and no commands` |
| Unknown dependency | `group '{g}': depends_on references unknown group '{d}'` |
| Self-dependency | `group '{name}': cannot depend on itself` |
| Dependency cycle | `dependency cycle detected: a -> b -> c -> a` |
| Invalid glob in `patterns` | `group '{name}': invalid pattern '{p}': {err}` |
| Invalid glob in `ignore` | `group '{name}': invalid ignore pattern '{p}': {err}` |
| Empty task command | `group '{g}': task '{n}' has empty command` |
| Duplicate task name | `group '{g}': duplicate task name '{n}'` |
| Empty service command field | `group '{g}': service '{n}' has empty {field}` |
| Duplicate service name | `group '{g}': duplicate service name '{n}'` |
| Task and service share a name | `group '{g}': a task and a service share the name '{n}'` |
| File-context built-in in a service command field | `group '{g}': service '{n}' {field} references ${b}, ...` |
| Undefined variable in a task or service command field | `group '{g}': {task or service} '{n}' {field} references ${name}, which [variables] does not define` |
| Conflicting stop mechanism | `group '{g}': service '{n}' sets both signal and stop_command` |
| Kill timeout without a kill command | `group '{g}': service '{n}' sets kill_timeout without a kill_command` |
| Readiness tuning without a check | `group '{g}': service '{n}' sets {field} without a ready_check` |
| Zero readiness poll interval | `group '{g}': service '{n}' has a zero ready_poll_interval` |
| Zero restart hold | `group '{g}': service '{n}' has a zero restart_hold` |
| Invalid restart hold | `group '{g}': service '{n}' has an invalid restart_hold '{value}'` |
| Zero run timeout | `{owner} has a zero run_timeout` |
| Invalid run timeout | `{owner} has an invalid run_timeout '{value}'` |
| `env_command_timeout` with no `env_command` | `settings: env_command_timeout is set but no env_command exists to time` |
| `env_watch` with no `env_command` at the same level | `{level}: env_watch is set but the same level has no env_command to re-run` |
| File-context built-in in an `env_command` | `{field} references ${b}, which is only populated for file-change triggers ...` |
| Undefined variable in an `env_command` | `{field} references ${name}, which [variables] does not define` |
| Unclosed `${` in an `env_command` | `{field} has a '${' with no closing '}'` |
| Bad `env_passthrough` entry | `settings: env_passthrough entry '{entry}': {problem}` |
| Unknown key | `unknown key '{key}' in {table}` |

`ready_poll_interval`, `ready_timeout`, and `restart_hold` only apply to a `ready_check`, so one set alone is rejected.
An explicit `restart_hold = "off"` is allowed alone. A zero `ready_timeout` is allowed: it means one check, then give
up.

Unknown-dependency errors include a "did you mean '{x}'?" hint when a close group name exists. Duplicate-task and
duplicate-service errors append `(use explicit 'name' field to disambiguate)` when the duplicate came from name
derivation.
