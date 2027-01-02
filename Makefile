SHELL := bash -o pipefail
.DEFAULT_GOAL := help
.DELETE_ON_ERROR:
.SUFFIXES:
MAKEFLAGS += --warn-undefined-variables

# Directories pytest collects. Listed explicitly so agent worktrees under .claude/ stay out.
PYTEST_PATHS ?= claude tests

# Oldest Python the plugin scripts support. macOS ships it as /usr/bin/python3, which hooks may run.
PYTHON_FLOOR ?= 3.9

# Space-separated paths, relative to the repo root, for fmt-select. Empty formats nothing.
FILES ?=

# Bun's package cache for test-opencode-plugin. It outlives a run, so only the first install downloads.
# It sits under TMPDIR because a sandbox may refuse writes to Bun's default in the home directory.
BUN_INSTALL_CACHE_DIR ?= $${TMPDIR:-/tmp}/opencode-plugin-bun-cache

.PHONY: help
help: ## Show this help
	@awk 'BEGIN { FS = ":.*## " } \
		/^##@ / { printf "\n%s\n", substr($$0, 5) } \
		/^[a-zA-Z0-9_.\/-]+:([^=]|$$).*## / { printf "  %-24s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

##@ Test

.PHONY: test
test: test-python test-python-floor test-js test-plugin test-opencode test-opencode-plugin ## Run every test suite

.PHONY: test-python
test-python: ## Run the pytest suites, including the standards checker
	uvx --with pyyaml --with pytest-xdist pytest -q -n auto $(PYTEST_PATHS)

.PHONY: test-python-floor
test-python-floor: ## Run the pytest suites under the oldest supported Python, PYTHON_FLOOR
	uvx --python $(PYTHON_FLOOR) --with pyyaml --with pytest-xdist pytest -q -n auto $(PYTEST_PATHS)

.PHONY: test-js
test-js: ## Run the JavaScript tests: the architecture-exploration workflow and the HTML deck engine
	node claude/skills/architecture-exploration/workflow.test.mjs
	node claude/skills/presentation/html/engine.test.mjs

# Builds into a temporary directory, so ci stays read-only and leaves opencode/ alone.
.PHONY: test-opencode
test-opencode: ## Check that the OpenCode build translates every item cleanly
	@out="$$(mktemp -d)"; trap 'rm -rf "$$out"' EXIT; OPENCODE_OUT="$$out/opencode" bin/build-opencode

# Needs the claude CLI. Validates the plugin manifest and runs the hooks module's tests.
.PHONY: test-plugin
test-plugin: ## Validate the coding-standards plugin and run its module tests
	@command -v claude >/dev/null || { echo "claude not found; install Claude Code"; exit 1; }
	claude plugin validate claude
	claude plugin test claude

# Needs Bun. The script installs and tests a copy under TMPDIR, so ci stays read-only.
.PHONY: test-opencode-plugin
test-opencode-plugin: ## Typecheck and test the OpenCode plugin
	@command -v bun >/dev/null || { echo "bun not found; run: brew install bun"; exit 1; }
	BUN_INSTALL_CACHE_DIR="$(BUN_INSTALL_CACHE_DIR)" bin/test-opencode-plugin

.PHONY: update-baseline-snapshot
update-baseline-snapshot: ## Record the baseline profile's section sizes, which set its cap (commit the result)
	python3 tests/baseline_snapshot.py

##@ Lint

.PHONY: lint
lint: lint-md lint-prose ## Run the markdown and prose linters

.PHONY: lint-md
lint-md: ## Lint all markdown with rumdl
	./rumdl/lint-markdown --all

# Vale reports warnings without failing, and only on files changed against main. The full
# tree carries a backlog, so `vale/lint-prose --all` is a report, never a gate.
.PHONY: lint-prose
lint-prose: ## Lint prose and comments changed against main with Vale
	./vale/lint-prose

.PHONY: fmt
fmt: ## Fix markdown lint findings in place
	./rumdl/lint-markdown --all --fix

# The plugin's format hook calls this after each edit. See "Formatting Edited Files" in claude/practices/makefile.md.
.PHONY: fmt-select
fmt-select: ## Fix markdown lint findings in the named files only, e.g. make fmt-select FILES='README.md'
	$(if $(FILES),./rumdl/lint-markdown --fix -- $(FILES))

##@ CI

.PHONY: ci
ci: lint test ## Run every check, read-only
