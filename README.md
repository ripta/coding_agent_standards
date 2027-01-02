# Coding Agent Standards

Personal coding standards, best practices, and coding agent configuration for use across projects. This repo acts as a
single source of truth for language conventions, development practices, project management SOPs, and AI agent behavior
rules.

## Structure

```text
coding_agent_standards/
├── .claude/            Project-local Claude Code config (skills, settings) for this repo
├── claude/             Claude Code plugin source (exported to other projects)
│   ├── .claude-plugin/      Plugin manifest
│   ├── agents/              Subagent definitions
│   ├── commands/            Slash commands
│   ├── hooks/               hooks.json, the guard scripts it wires up, and the progress mod
│   ├── knowledge/           LLM wiki standard and the templates a wiki copies
│   ├── languages/           Language-specific standards
│   ├── personas/            Lens files the persona agent composes into a hat
│   ├── practices/           Cross-cutting practices
│   ├── profiles/            Composable project profiles
│   ├── project-management/  Project management standards, the run policy, and the guardian and coordination protocols
│   ├── rules/               Agent behavior rules
│   ├── scripts/             Standalone scripts (statusline)
│   ├── settings/            Permission whitelist templates per ecosystem
│   ├── skills/              Skill definitions
│   ├── tests/               Tests for the plugin's hooks module
│   └── types/               State contract for the plugin's hooks module
├── codex/              Codex skills with no Claude Code equivalent (exported as a Codex plugin)
├── mods/               Claude Code mods, each its own opt-in plugin in the same marketplace
├── opencode-plugin/    OpenCode plugin that draws run progress, shipped by bin/build-opencode
├── rumdl/              Shared markdown lint config and runner
├── vale/               Shared prose lint styles and runner
└── bin/                Utility scripts
```

### Languages

Standards for each language/framework covering naming, project structure, error handling, testing, and tooling:

- **1z** (`1z.md`) -- stack-oriented functional language, naming conventions, testing, quotation-based control flow
- **Go** (`go.md`) -- packages, error wrapping, concurrency, build patterns
- **CGO** (`cgo.md`) -- C FFI bridge layers, type conversions, memory management, gomobile
- **Swift** (`swift.md`) -- SwiftUI, async/await, SPM, Go/C library integration
- **Rust** (`rust.md`) -- modules, workspaces, error handling with thiserror/anyhow
- **Zig** (`zig.md`) -- allocators, error sets, build system, embedded tests
- **Lisp** (`lisp.md`) -- rules shared across dialects: formatting, naming, docstrings, macros, safe reading
- **Clojure** (`clojure.md`) -- deps.edn, namespaces, ex-info, clj-kondo and cljfmt
- **Common Lisp** (`common-lisp.md`) -- SBCL, ASDF, ocicl, packages, conditions and restarts, FiveAM
- **Racket** (`racket.md`) -- racket/base, contracts, rackunit, raco fmt, Resyntax
- **Janet** (`janet.md`) -- data types, errors, PEGs, tooling, and the C embedding API
- **Lisp embedding** (`lisp-embedding.md`) -- host-side rules for an embedded Lisp, with Rust, Zig, Swift, and Go notes
- **CSS** (`css.md`) -- cascade layers, reset, logical properties, OKLCH tokens, fluid type and space, layout patterns
- **Svelte** (`svelte.md`) -- SvelteKit, Svelte 5 runes, Tailwind, protobuf RPC
- **TypeScript** (`typescript.md`) -- strict tsconfig, ESM, Biome for format and lint, pnpm
- **JavaScript** (`javascript.md`) -- no build step, ESM, JSDoc checked by `tsc`, `node:test`, Biome, pnpm
- **Phaser** (`phaser.md`) -- scenes, pooling, atlases, isometric projection
- **PixiJS** (`pixijs.md`) -- v8 application setup, scene graph, ticker, asset bundles
- **Protocol Buffers** (`protobuf.md`) -- file layout, naming, schema evolution, field numbering, buf-based code
  generation
- **PostgreSQL** (`postgres.md`) -- data types, database-enforced constraints, relationships, indexes, denormalization

### Practices

Cross-cutting concerns that apply regardless of language:

- **Testing** -- table-driven tests, golden files, HTTP handler tests, testability patterns
- **Error Handling** -- wrapping, sentinel errors, structured responses, validation
- **Code Review** -- review priorities, submission checklist
- **Security** -- input validation, parameterized queries, secret management
- **Makefiles** -- help target, per-target `.PHONY`, common target vocabulary
- **Serverless** -- disposable instances, idempotent handlers, timeouts, scaling caps, identity, rollouts
- **Cloud Run** -- container contract, shutdown, concurrency, CPU outside requests, jobs, probes, traffic shifting
- **AWS Lambda** -- handler lifecycle, retries per trigger, SQS batches, secrets, aliases, limits
- **Cloudflare Workers** -- entry module, config, bindings, secrets, limits, D1 migrations, testing
- **Game Simulation** -- fixed timestep, sim/render split, determinism, offline replay
- **UI Design** -- hierarchy, typography, contrast, forms, view states, keyboard and focus, WCAG 2.2 AA baseline
- **Web UI** -- semantic HTML, ARIA, live regions, responsive layout, axe checks
- **macOS UI** -- menu commands, semantic text styles and colors, SwiftUI accessibility modifiers, audits
- **Game UI** -- HUD legibility, color-independent signals, motion toggles, remapping, canvas menus
- **Terminal UI** -- `NO_COLOR`, width and wrapping, progress on stderr, terminal restore

### Project Management

Standards for planning and tracking work:

- **Glossary** -- what each term means: proposal, milestone, queue, spike, ADR
- **Plans** -- the queue that orders work, scheduling, and the rules for working and stopping a milestone
- **Eras** -- the numbered styles of project management, and how to tell which one an artifact belongs to
- **Migration** -- moving a project to era 3 from any earlier era, without losing what its phases recorded
- **Proposals** -- feature proposal lifecycle (draft through implemented), numbering
- **Design** -- Architecture Decision Records (ADRs), lifecycle, immutability rules
- **Tracking** -- cross-reference conventions, metadata standards, markdown guidelines
- **Commit Chunking** -- splitting a long-running integration branch into PR-sized chunks

### Claude Code Configuration

Rules, hooks, settings, scripts, commands, agents, and skills for Claude Code:

- **Knowledge** (`knowledge/`) -- the LLM wiki standard for repositories of dated reports, living topic pages, and
  verbatim references, plus the `bin/wiki` shim, git hooks, `.gitattributes`, and `wiki.json` a wiki copies from
  `templates/wiki/`
- **Rules** (`rules/`) -- decision-making boundaries, work discipline, git workflow, commit/PR style, writing voice,
  disclosure when promoting content to a more visible repo, and what may become a memory and how it ages
- **Hooks** (`hooks/`) -- `hooks.json` wires auto-formatting on edit and a test/lint reminder on stop. At session start
  it keeps the plugin link that profiles import through, and names any passed revisit hook. The `block-broad-find`,
  `block-rm-rf`, `block-gcloud-project-number`, `block-redirection`, and `cg-check` guard scripts ship alongside it,
  plus opt-in hooks for project-management references, golden files, and the Zig cache; see `claude/hooks/README.md` for
  which are wired by default. `hooks.json` also loads `progress.tsx`, a mod that shows progress above the prompt. It
  covers a `work-queue`, `land-branch`, or `bug-sweep` run, and any session working through several separate changes.
  The `/queue`, `/landing`, `/sweep`, and `/progress` panes show the detail
- **Settings** (`settings/`) -- permission whitelist templates to copy into a project's `.claude/settings.local.json`,
  one per language ecosystem
- **Scripts** (`scripts/`) -- standalone scripts not tied to a hook. The statusline records each usage quota it
  fetches in `~/.local/state/coding_agent_standards/statusline/quota-history.db`. It records Bedrock token counts per
  hour in `bedrock-history.db` beside it. `quota_history.py` reads both back: usage per day for every subscription and
  Bedrock account in one table, the quota at a past time, each 5-hour window's peak and burn rate, or a CSV export. The
  others are
  `memory.py`, which reports on
  memory directories and rule-file churn for `memory-sweep`; `proposals.py`, which checks
  proposals and the queue, reports progress, and lists revisit hooks for the commands and skills; and `detect_era.py`,
  which reads a project's era from its markers and inventories what a migration to era 3 moves; `wiki.py`, which builds
  and checks a wiki's generated index and topic report lists; `pr_watch.py`, which polls PRs for CI and review events
  and replies to review threads for `merge-fix-loop`; `dependabot_sweep.py`, which inventories, verifies, and buckets an
  owner's dependabot PRs for `dependabot-sweep`; `branch_sweep.py`, which judges which branches have landed and deletes
  them at the judged tip for `branch-sweep`; `batch_plan.py`, which checks that `land-branch`'s batches rebuild
  the branch they came from; `land_batch.py`, which runs the steps of landing one `land-branch` batch and keeps its
  run file; `ci_metrics.py collect`, which collects how PRs iterate through CI on GitHub Actions into JSONL tables, and
  `ci_metrics.py analyze`, which reports per-PR statistics and the first-try CI failure rate from them, and
  `ci_metrics.py logs`, which extracts failing test names and phase timings from job logs with a pattern file the
  project supplies; `update_profile.py`, which edits a project's profile imports for `update-profile`; and
  `standards_imports.py`, the parser it uses, which `check-setup.sh` reuses through its `check` command
- **Skills** (`skills/`) -- specialized agents for code review, testing, linting, Makefile maintenance, releases,
  proposals, landing a branch through PRs (`land-branch`), driving one PR to merged (`merge-fix-loop`), sweeping an
  owner's dependabot PRs (`dependabot-sweep`), sweeping landed branches (`branch-sweep`), triaging every open bug in one
  run (`bug-sweep`), sorting new ideas against the code, proposals, and ideas file (`idea-intake`), running a blinded
  panel of hats over the variants of a design (`persona-panel`, Claude-only), etc.
- **Agents** (`agents/`) -- subagent definitions invoked by name: `implementer`, which writes one milestone for
  `work-queue`; `reviewer`, for post-milestone diff review and the end-of-run ADR review; `adr-impact`, which checks a
  diff or proposal against the project's ADRs; `design-critic`, which critiques design options and whole proposals for
  `proposal-reviewer`; `design-judge`, which breaks ties when repeated critique does not converge;
  `citation-verifier`, which checks file:line citations for `walkthrough` and `architecture-exploration`;
  `claim-verifier`, which checks a research document's factual claims against their sources for `research-audit`; and
  `persona`, a tool-less agent that answers as one hat composed from the lenses in `personas/`. It is Claude-only
- **Commands** (`commands/`) -- slash commands for driving a proposal milestone (`work-on`), working through queue
  rows planned up front (`work-queue`), summarizing a session as a commit message (`summary`), chunking an
  integration branch into PRs (`next-pr`), writing a PR title and description for a branch (`pr-description`),
  iterating a design question with the critic until it converges (`converge-design`), migrating a project to era 3
  (`migrate-era`), adding or replacing a project's profile import (`update-profile`), owning a domain's changes for
  other sessions (`guardian`), coordinating several sessions on one effort (`coordinate`, `participate`, `fixer`),
  interviewing the user on a project's threat model after researching it (`threat-model`), and sweeping memory
  directories and rule churn, in alpha (`memory-sweep`)

Commands stay thin. The rules they enforce live in `claude/rules/` and `claude/project-management/`, and a command reads
them at `${CLAUDE_PLUGIN_ROOT}/...` rather than restating them. Keeping one copy is what stops `/summary` and `/work-on`
from drifting apart on the same commit-message rules.

Note the distinction between `.claude/` and `claude/`:

- **`.claude/`** is the standard Claude Code project config directory. Skills and settings here apply when working
  **in this repo** (e.g., `standards-synthesizer` for onboarding new languages).
- **`claude/`** contains skills, commands, hooks, rules, and settings **exported to other projects** that reference this
  repo via `--add-dir` or `@import`.

### Codex Configuration

`codex/` holds skills and integration code that only run under Codex. A skill lands here when it depends on
something Codex has and Claude Code does not. `expand-lore-wiki` is the current example. It calls Codex's built-in
`imagegen` skill, and Claude Code has no image generation to port it to.

Codex skills carry an `agents/openai.yaml` next to `SKILL.md`. That file holds the display name and short description
Codex shows in its own UI, and Claude Code ignores it.

Codex setup scripts live in `codex/scripts/`, and startup hooks live in `codex/hooks/`, matching the layout under
`claude/`. Their tests live beside them. The generated shared-standards plugin packages these integration files;
the separate Codex-only skills plugin does not register the baseline hooks.

To build the portable subset of the Claude plugin for Codex, run:

```sh
bin/build-codex
```

Requires Python 3, with no third-party packages. All generated files go into the gitignored `dist/codex/` directory:
the plugin manifest, skills, companion scripts, and referenced standards. Rebuilding replaces that directory.
The builder does not install anything or write to your home directory. Edit `claude/`, then rebuild; keep authored
Codex-only skills in `codex/`.

The generated `coding-standards-portable` plugin includes `branch-sweep`, `bug-triage`, `debug-ci`, `format-checker`,
`gitignore-maintainer`, `go-code-reviewer`, `idea-intake`, `land-branch`, `lint-runner`, `makefile-helper`,
`merge-fix-loop`, `new-proposal`, `proposal-reviewer`, `release`, `risk-assessment`, `schedule-proposal`,
`session-report`, and `testing-specialist`.
`bug-sweep` and `test-audit` ship explicit-only, as in Claude. It also converts `summary`, `next-pr`, `pr-description`,
`work-on`, and `work-queue` into explicit-only skills. Bundled paths resolve relative to each skill, so the package can
be moved without depending on the source checkout.

`work-queue` keeps the coordinator, milestone commits, independent reviews, and durable run reports. It supplies
bundled implementer, reviewer, and ADR reference instructions to ordinary Codex subagents. It installs no custom agent
roles. Delegation must be available; reviews run sequentially when there are too few slots for parallel review.
The complete run requires explicit approval in chat before edits. Command permissions still use the session's approval
mechanism. Progress uses `update_plan` when available, or commentary otherwise. Full run statuses stay in the reports.
The empty-queue handoff follows the bundled scheduling skill through its own approval before planning implementation.

`proposal-reviewer` keeps manual, converge-then-ask, and autonomous review modes. It bundles the convergence protocol
and critic, judge, and citation-verifier instructions for ordinary Codex subagents. Critics receive fresh contexts.
Question rounds respect the available tool's limits, with chat and text selections as fallbacks. An asynchronous
question must receive an explicit answer before dependent work continues. Autonomous mode keeps the final review
gate, proposal acceptance, and ADR choices with the user. Commit choices remain explicit and apply to that review only.

`land-branch` and `merge-fix-loop` keep the batch plan, its verification, the run files, and the review policy. They
bundle `pr_watch.py`, `batch_plan.py`, and `land_batch.py`. Their worktrees go under
`~/.local/state/coding_agent_standards/worktrees/` instead of `.claude/worktrees/`, so nothing appears in a checkout
that does not ignore `.claude/`. `gh`, `git fetch`, and `git push` need network access, which the session's sandbox
may require approving. Plan approval does not bypass it.
The OpenCode build makes the same moves.

Platform-specific sections are adapted by `codex/scripts/translate.py`. Each replacement must match exactly once;
when the source changes, review its adaptation before rebuilding. Shared workflow text continues to come from `claude/`.
The bundle includes `proposals.py`, `detect_era.py`, and the report's wiki standard.

Claude UI mods and agent registrations are excluded. Claude model selection and tool allowlists are removed;
Codex session permissions apply. The builder rejects unknown skill metadata and
untranslated Claude dependencies in skill instructions. Reference documents are supporting material, not automatically
loaded project rules. Install the generated directory as a local plugin in a client that supports local plugins.

#### Baseline standards in Codex

The same build generates `dist/codex/baseline.md` from the imports in `claude/profiles/baseline.md`.
It lists all baseline documents in their original order and supplies Codex-specific tool adaptations.
The bundle includes the proposal checker referenced by the project management standards; it requires Python 3.10+.
Edit the shared sources and rebuild to update it.

To build, install, and enable the baseline for your local projects, run:

```sh
bin/install-codex
```

The installer registers the generated marketplace, installs a snapshot into Codex's plugin cache, and creates
`~/.codex/coding-standards-current` pointing at that snapshot. It appends a baseline instruction to
`~/.codex/AGENTS.md`, preserving existing content. Repeating it does not duplicate that instruction.
When a nonempty `AGENTS.override.md` is present, setup updates that active global instruction file instead.
It honors `CODEX_HOME` when set. The installed baseline does not depend on this checkout remaining available.

Start a new thread after installation. Review and trust the plugin's `SessionStart` hook in Codex so subsequent
sessions refresh the link after plugin updates. The installer creates the initial link without requiring the hook.
The hook refuses to replace a regular file or directory at the link path and refuses to link a working tree.

For project-only adoption, build and install the plugin using the commands below, then put this in the project's
existing `AGENTS.md` instead of running the installer:

```markdown
Read and follow `~/.codex/coding-standards-current/baseline.md`,
including every document it lists, before working on this project.
```

Keep existing instructions in that file. With a custom `CODEX_HOME`, use its absolute path instead of `~/.codex`.
Trust the startup hook before starting the thread that uses the baseline.

This uses an explicit read instruction rather than Claude's `@import` syntax.
[Codex loads AGENTS.md from its global and project instruction locations](https://developers.openai.com/cookbook/examples/gpt-5/codex_prompting_guide#using-agentsmd).
Installing the plugin alone does not activate this baseline; the instruction in `AGENTS.md` does.
Keep the whole bundle together when distributing it so its relative references resolve.

The baseline applies to the project where Codex is working, including monorepos, submodules, and separate repos.
It preserves existing spec locations and does not assume that components ship together.
The startup hook maintains the stable link and checks setup. Claude enforcement hooks and orchestration commands
are not enabled.

### Profiles

Composable profiles that bundle the right standards for a given project type. Each profile imports a baseline plus
relevant language and practice standards:

| Profile | Stack |
|---|---|
| `go-service` | Go backend services |
| `go-cli` | Go command-line tools |
| `go-library` | Go modules that other modules import |
| `go-svelte-fullstack` | Go + Svelte + protobuf |
| `go-cgo-library` | Go libraries with C FFI |
| `swift-macos-app` | SwiftUI macOS apps |
| `swift-cli` | Swift command-line tools |
| `rust-project` | Rust projects |
| `1z-project` | 1z standalone projects |
| `1z-interpreter` | 1z interpreter (Zig + 1z) |
| `zig-project` | Zig projects |
| `zig-janet-host` | `zig-project` plus embedded Janet |
| `rust-janet-host` | `rust-project` plus embedded Janet |
| `swift-janet-host` | `swift-cli` plus embedded Janet |
| `clojure-project` | Clojure projects |
| `common-lisp-project` | Common Lisp projects on SBCL |
| `racket-project` | Racket projects |
| `svelte-app` | Svelte/SvelteKit apps |
| `js-project` | JavaScript with no build step, type-checked from JSDoc |
| `js-worker` | `js-project` plus Cloudflare Workers |
| `ts-project` | TypeScript projects other than games |
| `ts-game` | Browser games in TypeScript, engine-agnostic base |
| `ts-phaser-game` | `ts-game` plus Phaser |
| `ts-pixi-game` | `ts-game` plus PixiJS |
| `ts-threejs-game` | `ts-game` plus three.js |
| `python-project` | Python projects |
| `python-service` | Python web services built with FastAPI |
| `python-cli` | Python command-line tools built with Typer |
| `cloud-run` | Overlay for Google Cloud Run |
| `cloudflare-worker` | Overlay for Cloudflare Workers |
| `aws-lambda` | Overlay for AWS Lambda |
| `wiki` | Wiki repositories of reports, topics, and references |
| `oss-contrib` | Lightweight profile for contributing to repos you don't own |

An overlay holds only platform standards. Import it beside a language profile, such as
`/update-profile go-service cloud-run`.

## Usage

Import a profile from your project's `CLAUDE.md`, through the plugin link:

```markdown
@~/.claude/coding-standards-current/profiles/go-service.md
```

For repos you don't own, use `CLAUDE.local.md` (auto-gitignored by Claude Code) to avoid committing personal standards:

```markdown
@~/.claude/coding-standards-current/profiles/oss-contrib.md
```

A gitignored `CLAUDE.local.md` does not reach a new worktree on its own. Claude Code copies the gitignored files listed
in a `.worktreeinclude` file at the repo root into the worktrees it creates. List `CLAUDE.local.md` there. In a repo you
don't own, keep `.worktreeinclude` out of commits by adding it to `.git/info/exclude`.

### Installing the Claude Code Plugin

The skills, hooks, and agents under `claude/` are packaged as a Claude Code plugin named `coding-standards`. The
marketplace manifest lives at the repo root (`.claude-plugin/marketplace.json`) and points at `./claude` as the plugin
source.

Only `claude/` is copied into the plugin cache. An installed plugin cannot read files outside its own directory, so
anything a project or a skill reads at runtime has to live inside it. That is why `project-management/`, `practices/`,
`languages/`, and `profiles/` sit under `claude/` rather than at the repo root. Projects import a profile through the
plugin link, so the profile and the tools come from one commit. A profile imports the rules, practices, and languages it
needs by relative path, so they come from the same snapshot as the profile.

Install once, inside any Claude Code session. Run the two commands as separate prompts. A slash command takes the whole
rest of the input as its argument. Pasting both lines at once makes `/plugin marketplace add` read the second line as
part of the repo name, and it fails with `is not a valid GitHub owner/repo shorthand`.

First register the marketplace:

```text
/plugin marketplace add ripta/coding_agent_standards
```

Then install the plugin from it:

```text
/plugin install coding-standards@coding-standards
```

The `coding-standards@coding-standards` spelling is not a typo. The plugin and the marketplace share a name. The part
before `@` is the plugin from `claude/.claude-plugin/plugin.json`. The part after is the marketplace from
`.claude-plugin/marketplace.json`.

Choose **user** scope when prompted so the plugin is available in all your projects. A local clone works as the
marketplace source too (`/plugin marketplace add ~/projects/coding_agent_standards`), in which case updates track your
clone instead of GitHub.

Plugin skills and commands are namespaced: invoke them as `/coding-standards:<name>`. If you keep a copy of a skill in
`~/.claude/skills/`, or a command in `~/.claude/commands/`, both versions will appear -- delete the personal copy once
the plugin version works for you.

Then, once per machine, let sandboxed sessions write the standards' state directory. Run this from your own terminal.
It refuses to run inside a coding agent, and it shows the diff before asking to write `~/.claude/settings.json`:

```sh
python3 ~/.claude/coding-standards-current/scripts/setup_permissions.py
```

Re-run it after updating the plugin. It is safe to repeat. `--check` only reports. The link moves to a new plugin
version only when a session starts. `/reload-plugins` does not move it.

When your settings deny reading all of `~/.config`, the script replaces that deny with a sandbox deny and a hook. Both
keep `~/.config/coding_agent_standards` readable, which the deny alone cannot.

#### Updating

Installed plugins are cached copies, not live references. After changes land in the repo:

```text
/plugin marketplace update coding-standards
```

The plugin has no pinned version; Claude Code versions it by git commit SHA, so every update pulls the latest commit.

#### Active Development

To iterate on a skill without the cache in the way, launch Claude Code with the plugin loaded directly from source:

```sh
claude --plugin-dir ~/projects/coding_agent_standards/claude
```

Edit freely, then run `/reload-plugins` in the session to pick up changes immediately. Once satisfied, commit and push,
and installed copies catch up via `/plugin marketplace update`.

### Installing Mods

`mods/` holds mods: plugins built from TypeScript function hooks that can draw UI inside Claude Code. Each is its own
plugin in the same marketplace, so none of them ride along with `coding-standards`. The exception is the progress
mod, which serves `/work-queue` and the task-progress rule, and so ships inside `coding-standards`. Install a
`mods/` plugin by name:

```text
/plugin install gopher-spinner@coding-standards
```

`gopher-spinner` draws a pixel-art gopher in place of the spinner line while a turn runs. It hops during tool calls,
looks around while thinking, and blinks while replying. It replaces the whole line, so the elapsed time and token count
are not shown. It draws in the terminal only. `/gopher` opens a pane that plays every frame. Redraw the
gopher by editing the pixel rows in `hooks/frames.ts`.

`cg-rules` puts a `/cg-rules` pane over `cg rule`. It lists every approval rule by layer and section, adds and removes
rules in the project or global file, and keeps a restart notice up after each change. It also records each `cg_run` and
`cg_run_many` command you declined this session, and offers a one-click deny rule for each. It needs a `cg` that has
`cg rule` on the session's `PATH`, and an MCP server named `cg`. A change takes effect when `cg mcp` restarts.

Check a mod with `claude plugin validate mods/<name>` and `claude plugin test mods/<name>`. To iterate with hot reload,
launch with `claude --plugin-dir ~/projects/coding_agent_standards/mods/<name>`.

### Installing the Codex Plugin

The skills under `codex/` are packaged as a Codex plugin, also named `coding-standards`. Its manifest is
`codex/.codex-plugin/plugin.json`. The marketplace manifest is `.agents/plugins/marketplace.json` at the repo root,
pointing at `./codex`.

Codex discovers `~/.agents/plugins/marketplace.json` implicitly, but not a repo-local one. Register this repo once:

```sh
codex plugin marketplace add ~/projects/coding_agent_standards
codex plugin add coding-standards@coding-standards
```

Start a new thread afterward. That is the boundary where Codex picks up new skills.

Validate against Codex's ingestion contract before pushing a manifest change:

```sh
python3 ~/.codex/skills/.system/plugin-creator/scripts/validate_plugin.py codex
```

The generated shared-standards plugin has its own marketplace inside `dist/codex/`. `bin/install-codex` handles
installation and global baseline setup together. To install only the plugin after building:

```sh
codex plugin marketplace add ~/projects/coding_agent_standards/dist/codex
codex plugin add coding-standards-portable@coding-standards-portable
```

This marketplace travels with the generated bundle. A recipient can register an unpacked bundle instead of cloning
this repository. The source bundle is needed again for updates, but sessions read the installed snapshot.
The root marketplace continues to expose only the separately authored Codex skills.

Two differences from the Claude Code plugin are worth knowing:

- Codex requires strict semver in `version` and caches by it. There is no commit-SHA equivalent. Iterating locally means
  rewriting the version to `0.1.0+codex.<token>` and re-running `codex plugin add`. The generated plugin does this
  automatically with a content hash; `bin/install-codex` rebuilds and installs changed content.
- Codex supports trusted lifecycle hooks for manually installed desktop plugins. Hook-containing plugins cannot enter
  the public plugin directory. See the
  [official hook packaging documentation](https://developers.openai.com/plugins/build/plugins#bundled-mcp-servers-and-lifecycle-hooks).

### Installing into OpenCode

To build the portable subset of the Claude plugin for OpenCode, and link it into your OpenCode config, run:

```sh
bin/build-opencode --link
```

Requires Python 3, with no third-party packages and no Bun. The output goes into the gitignored `opencode/` directory.
`--link` symlinks its agents, its commands, and the progress plugin into `~/.config/opencode`, each as
`coding-standards`. It does not link the skills. List the absolute path of `opencode/skills` under `skills` in
`~/.config/opencode/opencode.json`. Set `XDG_CONFIG_HOME` and both move with it.

The progress plugin in `opencode-plugin/` provides the `work_queue_status`, `bug_sweep_status`, and
`land_branch_status` tools, and draws each run in the TUI. `/queue`, `/landing`, and `/sweep` open a run's panel, and
their `clear` argument dismisses it. Without the plugin, the built commands use OpenCode's `todowrite` checklist when it
is on, and otherwise show no progress. `todowrite` is experimental. Turn it on with `experimental.todo: true` in the
same file.

The plugin was tried on one OpenCode version, the one that `opencode-plugin/package.json` locks for `@opencode/plugin`.

Rebuild after a change, with or without `--link`. A running OpenCode reloads the plugin. A build without `--link` says
so when the commands are linked and the plugin is not. `--link` warns when the installed OpenCode differs from the
version the plugin was typechecked against, so run it again after upgrading OpenCode.

### Linting

Two linters ship as shared config plus a runner, one directory each. Both are copy-in rather than import, since neither
tool supports config inheritance.

```sh
cp ~/projects/coding_agent_standards/rumdl/rumdl.toml.template .rumdl.toml
~/projects/coding_agent_standards/rumdl/lint-markdown

cp ~/projects/coding_agent_standards/vale/vale.ini.template .vale.ini
~/projects/coding_agent_standards/vale/lint-prose
```

`rumdl/` checks markdown structure, including the 120-column prose width. `vale/` checks prose shape in markdown and in
code comments. They do not overlap. Each runner defaults to diff scoping against the base ref, so a repo with a backlog
can adopt them without a burn-down first. See `rumdl/README.md` and `vale/README.md`.

### Setup Validation

The Claude plugin checks setup at every session start, through `claude/hooks/check-setup.sh`. It prints one line naming
the plugin root, which rules use to run plugin scripts. It prints nothing else when all is well. Otherwise it names what
is missing:

- Settings entries that `setup_permissions.py` adds
- A project with no standards import in `CLAUDE.md` or `CLAUDE.local.md`
- An import of an old checkout path, a file the plugin lacks, or a standards path with no `@`. Each points to
  `/update-profile`
- A worktree missing the main checkout's `CLAUDE.local.md`
- A project whose standards import is not yet approved
- A hook command in the project's settings that runs the checkout instead of the plugin link
- In a `--plugin-dir` session, a missing or dangling plugin link

The generated Codex plugin follows the same pattern. `codex/hooks/check-setup.py` refreshes the installed link and
checks the baseline reference in global or project instructions. It prints nothing when setup is complete.
Otherwise it names the missing setup and the installed script that repairs it. Startup does not edit `AGENTS.md`.

Only a fresh start moves the link. A resumed, compacted, cleared, or forked thread keeps the snapshot it started with.
Such a thread only repairs a missing link and checks the snapshot the link names.

Check Codex setup without changing anything:

```sh
python3 ~/.codex/coding-standards-current/scripts/setup.py --check
```

Apply setup from the installed plugin, without rebuilding or having a source checkout:

```sh
python3 ~/.codex/coding-standards-current/scripts/setup.py
```

The setup script repairs the stable link and adds the global baseline reference while preserving existing instructions.
For project-only adoption, keep the reference in the project's `AGENTS.md` and use `--check`.
If the stable link is missing, run `scripts/setup.py` from the installed plugin path reported by `codex plugin add`.
Use the corresponding path under `CODEX_HOME` when that variable is set.
Setup does not modify Codex permissions or grant hook trust; trust review remains in Codex.

Verify discovery and trust through Codex's runtime, rather than calling the hook script directly:

```sh
python3 ~/.codex/coding-standards-current/scripts/verify_hooks.py
```

This starts a temporary app-server process and queries `hooks/list`. It does not run a model turn or change trust.
It fails when the installed startup hook is missing, disabled, or awaiting trust. Open `/hooks` in Codex CLI to
review and trust the standards hook, then rerun verification. Hook trust is tied to the current definition.
See the [official hook trust documentation](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks).

The generated package uses only `.codex-plugin/plugin.json`, with an explicit hook path. Codex CLI 0.164.0 loads
the skills but omits this plugin's hooks when a root `plugin.json` is also present. The build tests install an
isolated package and query the actual runtime so that a successful file build cannot hide this discovery failure.

Run the Codex integration tests with `python3 -m unittest discover -s codex/scripts` and
`python3 -m unittest discover -s codex/hooks`. Build tests run with `python3 -m unittest discover -s tests`.

### Paths

Two paths name the standards. Use each only for its job:

| Path | What it is | Who uses it | Changes when |
|------|------------|-------------|--------------|
| `~/.claude/coding-standards-current/` | Link to the installed plugin snapshot | Every project's imports, and opt-in hooks in settings | The plugin is updated and a session starts |
| `~/projects/coding_agent_standards` | The git checkout | Sessions working in this repo. Other projects send changes to its guardian | Every edit, committed or not |

Projects never import from the checkout, since it holds uncommitted work. Run `/update-profile` to point a project at
the link.

`~/coding-standards` is retired. `/update-profile`, `check-setup.sh`, and `setup_permissions.py` still recognize it,
but only to rewrite or dedupe old paths.

## License

[MIT](LICENSE)
