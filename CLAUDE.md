# Coding Agent Standards

This repository contains personal coding standards, best practices, and Claude Code configuration for use across
projects.

## Structure

- `.claude/` - Project-local Claude Code config for this repo (skills, settings)
- `.opencode/` - Project-local OpenCode config for this repo. `/convert-to-opencode` adds a `claude/` item to
  `bin/build-opencode`
- `claude/` - Claude Code skills, commands, hooks, rules, and project management standards exported for use by other
  projects (via `--add-dir` or `@import`), and packaged as the `coding-standards` plugin
- `claude/commands/` - Slash commands. Keep them thin: a command reads its rules from `${CLAUDE_PLUGIN_ROOT}/rules/` or
  `${CLAUDE_PLUGIN_ROOT}/project-management/` instead of restating them. Every command carries frontmatter with at least
  a `description`, plus `argument-hint` when it takes arguments
- `claude/knowledge/` - Standards for knowledge repositories, such as the LLM wiki layout, and the templates a wiki
  copies. The wiki tool itself is `claude/scripts/wiki.py`, beside its import helpers `mediawiki2md.py` and
  `obsidian2md.py`
- `claude/project-management/` - Plans, proposals, design, tracking, and commit chunking standards, the eras
  that name past styles, the guardian protocol, and the coordination protocol. Lives under `claude/` so it ships with
  the plugin
- `claude/practices/` - Cross-cutting practices (testing, error handling, security, Makefiles). Lives under `claude/`
  so it ships with the plugin
- `claude/languages/` - Language-specific coding standards. Lives under `claude/` so it ships with the plugin
- `claude/personas/` - Lens files (roles, situations, org contexts, altitudes) that the `persona` agent composes into a
  hat. Lives under `claude/` so it ships with the plugin
- `claude/profiles/` - Composable project profiles that import from the above. Lives under `claude/` so it ships with
  the plugin
- `codex/` - Codex skills that have no Claude Code equivalent, packaged as a separate Codex plugin. A skill belongs here
  only when it depends on something Codex has and Claude Code does not
- `mods/` - Claude Code mods (function-hook plugins that can draw UI). Each is its own opt-in plugin listed in
  `.claude-plugin/marketplace.json`, so projects using `coding-standards` do not get them. A mod that serves a
  `claude/` command ships inside `claude/` instead, so everyone who gets the command gets the mod. Its hooks module is
  `claude/hooks/<name>.tsx`, its state contract is `claude/types/index.d.ts`, and its tests are in `claude/tests/`
- `opencode-plugin/` - OpenCode plugin that provides the run status tools and draws them in the TUI. It imports
  `claude/hooks/run-progress/` through a symlink. `bin/build-opencode` copies it into `opencode/`, and `--link`
  installs it. `make test-opencode-plugin` typechecks and tests it under Bun
- `ci/` - The toolchain image and the skip check that `cloudbuild.yaml` uses
- `bugs/` - Bugs this repo works around, mostly in Claude Code. Each lists its repro and which workarounds to remove
  once it is fixed

## Usage

Import a profile from a project's `CLAUDE.md` or `CLAUDE.local.md`:

```markdown
@~/.claude/coding-standards-current/profiles/go-service.md
```

For projects you don't own, use `CLAUDE.local.md` (auto-gitignored):

```markdown
@~/.claude/coding-standards-current/profiles/oss-contrib.md
```

Two paths name the standards. Use each only for its job:

| Path | What it is | Who uses it | Changes when |
|------|------------|-------------|--------------|
| `~/.claude/coding-standards-current/` | Link to the installed plugin snapshot | Every project's imports, and opt-in hooks in settings | The plugin is updated and a session starts |
| `~/projects/coding_agent_standards` | The git checkout | Sessions working in this repo. Other projects send changes to its guardian | Every edit, committed or not |

Projects never import from the checkout, since it holds uncommitted work. `~/coding-standards` is retired. The tools
still recognize it, but only to rewrite or dedupe old paths.

The plugin's SessionStart hook, `claude/hooks/check-setup.sh`, checks that the machine and the project are set up.

## Repository Layouts

These standards serve projects in several layouts:

- a monorepo with one app per directory
- a monorepo whose parts are git submodules
- a polyrepo, one repo per component
- hybrids of these

Check every standard, skill, and script against each layout before changing it. Do not assume a fixed directory
layout or a committed config file. Do not treat "same repo" as "ships together". Components in one repo may deploy
independently. Components in separate repos may ship together.

## Checks

Run `make ci` before reporting work done. `make help` lists the narrower targets. `tests/test_standards.py` checks
facts one file states about another, such as quoted paths, script subcommands, and shared vocabularies. When a check
fails, fix the prose or the code it points at. Change the check only when the rule it encodes changed.

The baseline profile has a startup budget. `tests/baseline_sections.json` records its section sizes, and the cap is
their total plus a fixed headroom, which `tests/baseline_snapshot.py` sets. `make update-baseline-snapshot` rewrites the
snapshot. Run it after the baseline shrinks, or to raise the cap for text that must govern every session. A raise gives
its reason in the commit body.

## Committing

Commit finished changes per `git-workflow.md`, by path at the end of the task, once `make ci` passes. Landing still
waits for the user.

## Landing

`main` on GitHub takes changes only through a PR whose Cloud Build check passed. Nobody can bypass that, so never push
to `main`. When the user asks to push or land work, use `/land-branch`. Turn on auto-merge when the PR opens.

- CI runs `make ci` as root on Linux. A test that needs file modes to refuse root carries the
  `skipif(os.geteuid() == 0)` marker
- A tool a test needs is installed in `ci/Dockerfile`, in the same PR
- A build on `main` skips the checks when a PR build already passed on the same files. A full build there means that
  PRs combined, or that the skip check could not tell. When it fails, fix `main` before landing anything else

## Python Floor

Hooks, commands, and skills run the plugin's scripts with whatever `python3` comes first on `PATH`. On macOS that can be
the system Python 3.9. Every script must run on 3.9:

- A module that writes `X | None` or `list[str]` in annotations starts with `from __future__ import annotations`
- Do not use features newer than 3.9, such as `match`, `zip(strict=True)`, or `tomllib`
- `make test-python-floor` runs the pytest suites under 3.9, and `make ci` includes it

## Standards for This Repo

This repo imports the baseline profile from the working tree. The profile imports its rules by relative path, so they
read the edits made here. A project imports it through `~/.claude/coding-standards-current/`, which reads the
installed plugin instead. The profile's On Demand list and the plugin's hook name installed-plugin paths. Read the
working tree's copy under `claude/` instead.

@claude/profiles/baseline.md
