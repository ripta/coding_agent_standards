# Makefile Practices

These rules apply to projects that have a Makefile. A project without one does not need to add one.

## Role

- The Makefile is the project's command entry point. Humans, agents, and CI all run `make <target>`.
- Agents call `make` targets, not the underlying toolchain (`cargo`, `go`, `pnpm run`, `uv run`).
- CI runs `make ci`, so local and CI runs execute the same commands.
- When a needed command has no target, add one rather than running the raw command repeatedly.
- The `makefile-helper` skill audits a Makefile against the checkable rules in this practice. Change its checklist
  when those rules change.

## Compatibility

- Write for GNU make. `MAKEFILE_LIST`, `?=`, and `.DEFAULT_GOAL` are GNU features.
- The floor is GNU make 3.81, which macOS ships.
- Avoid features newer than 3.81: `.ONESHELL`, `.RECIPEPREFIX`, `.SHELLFLAGS`, `!=`, `$(file ...)`, `undefine`, and
  grouped targets (`&:`).
- Recipes run under bash. Install it on minimal CI images such as Alpine.

## Header

Every Makefile opens with this block:

```make
SHELL := bash -o pipefail
.DEFAULT_GOAL := help
.DELETE_ON_ERROR:
.SUFFIXES:
MAKEFLAGS += --warn-undefined-variables
```

- `SHELL := bash -o pipefail` fails a recipe line when any command in a pipeline fails. Without it,
  `cargo test | tee test.log` passes when the tests fail.
- Name `bash`, not `/bin/bash`. Make finds it on `PATH`, and some systems such as NixOS have no `/bin/bash`.
- Do not use `.SHELLFLAGS` for this. It needs GNU make 3.82.
- `.DEFAULT_GOAL := help` makes a bare `make` print help. See [Default Goal and Help](#default-goal-and-help).
- `.DELETE_ON_ERROR:` deletes a file target when its recipe fails. Otherwise a half-written file looks up to date on
  the next run.
- `.SUFFIXES:` with no suffixes turns off make's built-in compile rules. These Makefiles run commands, so a built-in
  rule only causes surprises. One example is `cc` running on a stray `.c` file.
- `MAKEFLAGS += --no-builtin-rules` is not a substitute. GNU make 3.81 ignores it when it is set inside the Makefile.
- `--warn-undefined-variables` catches typos such as `$(TEST)` for `$(TESTS)`. It works only when every optional
  input is declared. See [Variables](#variables).
- `MAKEFLAGS` passes the flag to sub-makes. A `$(MAKE) -C` call into a third-party Makefile then prints its warnings
  too. Those warnings are noise, not findings.

## Default Goal and Help

- A bare `make` prints help. It never builds, tests, or changes anything.
- The header sets this explicitly. Do not rely on target order.
- The `help` target reads `##` comments out of every file in `MAKEFILE_LIST`:

```make
.PHONY: help
help: ## Show this help
	@awk 'BEGIN { FS = ":.*## " } \
		/^##@ / { printf "\n%s\n", substr($$0, 5) } \
		/^[a-zA-Z0-9_.\/-]+:([^=]|$$).*## / { printf "  %-24s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)
```

- `awk` reads included files without prefixing filenames. `grep` without `-h` prefixes them once there is more than one
  file, which garbles the output.
- The target pattern allows digits, dots, and slashes. Targets like `build-arm64` and `dist/app` show up.
- The pattern skips variable assignments such as `FOO:=x`. Still, put `##` only on target lines. Any other line that
  starts with a name and a colon, such as `.PHONY:`, shows up in help when it carries `##`.
- A `##@ Section` line starts a heading in the help output. Group targets by purpose: Build, Test, Lint, Clean, Tools.

## Documenting Targets

- Every target a person is meant to run gets a one-line `## description` on the target line.
- Internal helper targets get no `##`, which keeps them out of help.
- A target driven by a variable shows an example invocation in its description:
  `## Run a subset of tests by name, e.g. make test-select TESTS='foo bar'`.
- A target that writes committed files says so: `## Regenerate trybuild snapshots (commit the result)`.
- Explanation longer than one line goes in a `#` comment block above the target or target group. Examples include
  choosing between related targets, prerequisites, and cost.

## Phony Targets

- Declare `.PHONY` on the line directly above each target. Never keep one shared list at the top of the file.

```make
# Space-separated test-name substrings for test-select. Empty runs every test.
TESTS ?=

.PHONY: test-select
test-select: ## Run a subset of tests by name, e.g. make test-select TESTS='foo bar'
	cargo nextest run --workspace --no-tests=warn $(TESTS)
```

- Make merges repeated `.PHONY` declarations. Adding or removing a target touches one place.
- A shared list drifts. Targets get added without joining it.
- A target missing from `.PHONY` breaks once a file or directory with its name exists. Make reports it as up to date
  and runs nothing.
- Every target that does not produce a file named after itself is phony. That includes aggregates like `build` and
  `test`, which commonly collide with `build/` and `test/` directories.
- Real file targets (`dist/libfoo.a`) are not phony. Give them accurate prerequisites instead.

## Variables

- Tunable inputs use `?=` so the environment or command line can override them: `DAYS ?= 14`.
- Declare every input a recipe reads, even one that defaults to empty: `TESTS ?=`. That keeps
  `--warn-undefined-variables` quiet for intentional blanks.
- This includes variables only CI sets. Shell environment variables such as `HOME` are already defined.
- Put a one-line `#` comment above each tunable variable saying what it controls.
- Declare variables right after the header.
- Honor the toolchain's own variables instead of hard-coding paths. For example, use `CARGO_TARGET_DIR ?= target`
  rather than a literal `target/`.
- When the build embeds a version, spell it `VERSION`:

```make
# Version embedded in build artifacts. Override with make build VERSION=1.2.3.
VERSION ?= $(shell git describe --tags --always --dirty 2>/dev/null || echo dev)
```

- `--always` falls back to a commit hash when the clone has no tags. Shallow CI checkouts often have none.
- `|| echo dev` covers builds outside a git checkout, such as from a source tarball. `VERSION` is never empty.
- `?=` defers the `git` call until a recipe uses `VERSION`. `make help` does not run it.
- `?=` also re-runs `git` on every expansion. That is cheap for a few uses. A recipe that needs it many times binds it
  once to a shell variable.
- A `VERSION` already in the environment wins over `git`. CI or a container that sets `VERSION` for another purpose
  must unset it before running `make`.

## Target Vocabulary

Use these names when the project has the matching action. Do not invent synonyms for them.

| Target      | Does                                                                      |
|-------------|---------------------------------------------------------------------------|
| `help`      | Lists documented targets. The default goal.                               |
| `install`   | Installs project dependencies (`pnpm install`, `uv sync`).                |
| `build`     | Builds everything.                                                        |
| `dev`       | Runs the app locally with reload.                                         |
| `watch`     | Rebuilds or retests on file change.                                       |
| `test`      | Runs the default test suite.                                              |
| `bench`     | Runs benchmarks.                                                          |
| `check`     | Runs the type checker or compile-only check. Builds nothing to ship.      |
| `lint`      | Runs linters. Never modifies source files.                                |
| `fmt`       | Formats code in place.                                                    |
| `fmt-check` | Verifies formatting without modifying files.                              |
| `fix`       | Applies automatic lint fixes in place.                                    |
| `ci`        | Runs exactly what CI runs. Never modifies source or committed files.      |
| `clean`     | Removes build artifacts. Never removes source or committed files.         |

- `install` here means project dependencies. It does not copy a built program into a prefix, as in the GNU
  convention. A project that needs that uses `install-bin` or a similar name.
- Other verbs are fine when no listed name fits: `generate`, `coverage`, `preview`, `package`, `publish`, `release`.
  Use the plain verb. Do not add a second name for an action the table already covers.

Naming patterns for everything else:

- `<verb>-<component>` for a component-specific variant: `test-rust`, `lint-ui`, `build-cli`.
- `<verb>-select` for a run narrowed by a variable: `test-select TESTS='...'`, `fmt-select FILES='...'`.
- `update-<thing>` to regenerate a committed file such as a snapshot, schema, or golden file.
- `install-<tool>` to install an optional developer tool, named after the package: `install-cargo-sweep`.
- `clean-<scope>` for a narrower clean than `clean`: `clean-incremental`, `clean-stale`.
- `clean-oversized` is a reserved name. Long agent runs call it. See "Capping Build Output".

## Formatting Edited Files

The plugin's format hook runs after each Edit or Write. It calls `make fmt-select FILES='<path>'` in the repo that
holds the edited file. A project opts in by adding the target. Without it, the hook does nothing.

- `FILES` holds space-separated paths relative to the repo root. The hook skips a path that contains whitespace.
- `fmt-select` formats only the files named. Whole-tree formatting is `fmt`. A hook that ran `fmt` would rewrite files
  that nobody edited, including another session's work in the same checkout.
- An empty `FILES` formats nothing. `fmt` already names the whole-tree action, so `fmt-select` never falls back to it.
- It skips a named file that none of its formatters handle.
- It exits 0 once it has fixed what it can. Findings it cannot fix are for `lint` to report. It exits nonzero only when
  a file cannot be formatted at all, such as on a parse error. The hook shows that output to the agent.

```make
# Space-separated paths, relative to the repo root, for fmt-select. Empty formats nothing.
FILES ?=

.PHONY: fmt-select
fmt-select: ## Format only the named files, e.g. make fmt-select FILES='cmd/app/main.go'
	$(if $(filter %.go,$(FILES)),gofmt -w $(filter %.go,$(FILES)))
```

## Measuring Changed Tests

A project that adopts per-file test budgets adds a `test-cost` target. See "Per-File Budgets" in
`practices/check-scope.md`. A project without the target has no budget, and agents skip the step.

- `FILES` holds space-separated test file paths relative to the repo root. The caller picks the new and changed
  files, such as from `git diff --name-only`. The target never works out which files changed.
- An empty `FILES` measures nothing. It never falls back to the whole suite.
- It runs each named file alone, with no parallelism, using the command the language doc gives. The rest of the
  suite keeps its parallelism in `test`.
- It reads each file's budget: the carve-out when the file has one, and the project's default otherwise. The project
  picks the carve-out's form and parses it here.
- It wraps each run in `scripts/test_cost.py`, which prints one JSON line per file with wall time, CPU time, and peak
  memory. The Claude Code plugin and the Codex bundle both ship it. The helper only measures. It knows nothing about
  runners or carve-outs.
- It exits nonzero when a file fails or runs over its budget.

```make
# Space-separated test file paths, relative to the repo root, for test-cost. Empty measures nothing.
FILES ?=
# Default wall-time budget per test file, in seconds.
TEST_BUDGET ?= 2
# Codex's home directory, where its plugin keeps the standards link.
CODEX_HOME ?= $(HOME)/.codex
# The measuring helper, from the Claude Code plugin or the Codex bundle, whichever is installed.
TEST_COST ?= $(firstword $(wildcard \
	$(HOME)/.claude/coding-standards-current/scripts/test_cost.py \
	$(CODEX_HOME)/coding-standards-current/scripts/test_cost.py))

.PHONY: test-cost
test-cost: ## Measure named test files alone against their budgets, e.g. make test-cost FILES='tests/test_a.py'
	@test -n "$(TEST_COST)" || { echo "test_cost.py not found; install the coding standards plugin, or set TEST_COST"; exit 1; }
	@status=0; for f in $(FILES); do \
		budget=$$(sed -n 's/^.*test-budget: *\([0-9.]*\)s.*$$/\1/p' "$$f" | head -1); \
		python3 $(TEST_COST) --label "$$f" --budget "$${budget:-$(TEST_BUDGET)}" -- uv run pytest -q "$$f" || status=1; \
	done; exit $$status
```

The example reads a `test-budget: 8s` comment. A sidecar file or a config file works as well.

## Aggregate Targets

- Top-level verbs are aggregates over component targets: `build: build-rust build-ui`.
- An aggregate that only fans out has no recipe of its own. It only lists prerequisites.
- `ci` composes the read-only targets the project has, typically `ci: fmt-check lint check test`.
- `ci` must never depend on `fmt` or `fix`.
- With a single component, the top-level target may carry the recipe directly. Split it once a second component
  appears.
- Prerequisite order is not execution order. Under `make -j`, the prerequisites of `ci` run in parallel and their
  output interleaves. An aggregate whose steps must run in order calls them from its recipe instead:

```make
.PHONY: release
release: ## Build, test, then package, in that order
	$(MAKE) build
	$(MAKE) test
	$(MAKE) package
```

## Optional Tools

- A target that needs an optional tool checks for it first. When the tool is missing, it names the install target and
  fails:

```make
# Age cutoff for clean-stale, in days.
DAYS ?= 14

.PHONY: clean-stale
clean-stale: ## GC artifacts untouched for DAYS days, e.g. make clean-stale DAYS=7
	@command -v cargo-sweep >/dev/null || { echo "cargo-sweep not found; run: make install-cargo-sweep"; exit 1; }
	cargo sweep --time $(DAYS)
```

- `clean-stale` goes by age, so it removes nothing that a build wrote today. It does not limit what one long run leaves
  behind. See "Capping Build Output".
- Pin versions in `install-<tool>` targets, or use the versioned wrappers in `bin/` where the project has them.

## Capping Build Output

Some toolchains leave stale files behind on every rebuild. A long agent run rebuilds many times in one day, so its build
output can grow until the disk fills. A project with such a toolchain adds a `clean-oversized` target. It removes all
build output once that output passes a limit, and does nothing below the limit:

```make
# File count above which clean-oversized removes the build output.
MAX_BUILD_FILES ?= 200000
# Disk use above which clean-oversized removes the build output, in GiB.
MAX_BUILD_GIB ?= 15

.PHONY: clean-oversized
clean-oversized: ## Remove all build output once it passes a limit, e.g. make clean-oversized MAX_BUILD_GIB=30
	@dir=$$(cargo metadata --no-deps --format-version 1 | sed -n 's/.*"target_directory":"\([^"]*\)".*/\1/p'); \
	test -n "$$dir" || { echo "clean-oversized: cargo named no target directory" >&2; exit 1; }; \
	test -d "$$dir" || { echo "clean-oversized: kept, no build output"; exit 0; }; \
	files=$$(find "$$dir" -type f | wc -l | tr -d ' ') && \
	kib=$$(du -sk "$$dir" | cut -f1) && \
	size="$$files files, $$((kib / 1048576)) GiB" && \
	if [ "$$files" -gt $(MAX_BUILD_FILES) ] || [ "$$kib" -gt $$(($(MAX_BUILD_GIB) * 1048576)) ]; then \
		cargo clean --target-dir "$$dir" && echo "clean-oversized: cleaned, was $$size"; \
	else \
		echo "clean-oversized: kept, $$size"; \
	fi
```

- The output says `clean-oversized: cleaned` or `clean-oversized: kept`, followed by the size. A run reads that line.
- Ask the toolchain where its output goes. A literal `target` beside the Makefile is wrong for a workspace member, whose
  output sits at the workspace root, and for a project that sets `build.target-dir`. The target would then find nothing
  and never clean.
- Measure with `du`. `cargo clean` counts a hard-linked file once per link, so its total can be several times the disk
  use.
- Set the limit to at least three times a fresh full build. Below that, the target cleans too often, and most builds
  start cold.
- The limit covers one output directory. Each worktree has its own, so keep the sum for the worktrees a run uses well
  under the free disk space.

### Calling It From a Long Run

`/work-queue`, `/bug-sweep`, `land-branch`, `merge-fix-loop`, and `/test-audit` rebuild many times in one run. Each one
runs `make clean-oversized` at the step it names, under these rules:

- Run it for each Makefile that the step's builds and checks came from, from that Makefile's directory, in the checkout
  or worktree that just built. A monorepo with one Makefile per app can have several. Skip a Makefile without the
  target, and say nothing.
- Skip it while any build, test, or program started from that output directory is running. Cleaning breaks a build in
  progress. Worktrees share one directory when `CARGO_TARGET_DIR` points them at it.
- After it cleans, run the build as its own command before timing any test. The compile time would otherwise count as
  the test's cost.
- When it cleans at two steps in a row for one directory, stop calling it for that directory. Tell the user that the
  limit is too low for the project, with the size it printed each time. Keep both results in the run's own
  state file or report, when it has one. Otherwise the count starts again after a compacted context.
- A failure of the target never blocks the run. Name it in the report.

### Rust on macOS

On macOS, cargo's dev profile leaves debug info in the object files. Each incremental rebuild then writes new `.o` files
to `target/debug/deps` and never removes the old ones. A profile setting stops that, at a cost:

| Dev profile setting | Effect |
|---------------------|--------|
| `split-debuginfo = "off"` | No `.o` files stay. Builds are as fast. Backtraces lose file and line numbers |
| `split-debuginfo = "packed"` | No `.o` files stay, and backtraces keep line numbers. Rebuilds were nearly 3 times as slow in a test with 36 test binaries, and used more disk |
| `incremental = false` | Few files stay. Rebuilds were over 1.5 times as slow in the same test |

The cap needs none of these, and it also covers growth from other causes. Choose a setting only when the project
accepts its cost.

## Recipes

- Echo commands by default. Use `@` only for output-only commands (`help`, tool checks) where the echo is noise.
- Keep recipes short. Move a recipe longer than a few lines, or one with real logic, into a script under `bin/` or
  `scripts/`, and call that script from the target.
- Each recipe line runs in its own shell. Join dependent commands with `&&` or a `\` continuation on one logical line.
- Call make recursively as `$(MAKE)`, never a literal `make`. `$(MAKE)` passes `-j`, `-n`, and the jobserver through
  to the inner run.

## Splitting Large Makefiles

- Once a Makefile outgrows one screen of help output, move groups into `include`d files such as `mk/rust.mk` and
  `mk/tools.mk`.
- Each included file declares its own `##@` section and per-target `.PHONY` lines. `help` picks them up through
  `MAKEFILE_LIST`.
- Put `include` lines after the variable block so included files can use those variables.
