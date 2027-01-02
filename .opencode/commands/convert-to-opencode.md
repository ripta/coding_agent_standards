---
description: Add a claude/ agent, command, or skill to the OpenCode build
---

Convert these items from `claude/` for OpenCode: $ARGUMENTS

Every conversion goes through `bin/build-opencode`. It copies items from
`claude/` into the gitignored `opencode/` directory and rewrites them for
OpenCode. Never edit `opencode/` by hand, because the next build replaces it.
Do not change files in `claude/` to suit OpenCode. Put every rewrite in the
build script. If a source change would honestly improve the Claude version as
well, ask the user before you make it.

Commits `4ba6496` (the initial build) and `c42e1fc` (/work-queue) are worked
examples. Read `git show c42e1fc` before you start.

## The snapshot

The output carries its own copy of what the built items read, so no item reads
the checkout. The build copies `rules/`, `project-management/`, `knowledge/`,
`practices/`, `languages/`, `scripts/`, `rumdl/`, and `skills/README.md` into
`opencode/`. The scripts ship without their tests. The copied files stay as they
are in `claude/`. Only agents, commands, and skills are translated. An edit to a
copied doc reaches OpenCode after a rebuild.

The output also holds the progress plugin as `opencode/plugin/`, copied from
`opencode-plugin/` with the shared module from `claude/hooks/run-progress/`.
Only `package.json` and the TypeScript files go. The build fails when the plugin
imports a file that copy does not hold. Only an item named after one of the
module's run kinds may name a status tool. Such an item needs a fallback to
`todowrite` for a user without the plugin.

The build works in a staging directory beside the output. It swaps the result in
only after every check passes, so a failed build leaves the previous output in
place.

## 1. Find the items

If no items were named, list every agent in `claude/agents/`, command in
`claude/commands/`, and skill in `claude/skills/` that is missing from the
`AGENTS`, `COMMANDS`, and `SKILLS` arrays in `bin/build-opencode`. Ask the user
which to convert with the question tool.

For each name, find out what kind it is: `claude/agents/<name>.md`,
`claude/commands/<name>.md`, or `claude/skills/<name>/SKILL.md`. If the name
matches more than one, ask the user which one they mean. If an item is already
in an array, say so and only rebuild and check it (steps 4 and 5).

## 2. Read the source and its dependencies

Read the whole source file. For a skill, also read every file in its directory.
List what it depends on:

- Agents it launches, such as `coding-standards:<agent>` or `subagent_type`.
- Commands or skills it runs or reads, such as `commands/work-on.md`.
- Files it reads through `${CLAUDE_PLUGIN_ROOT}` or `${CLAUDE_SKILL_DIR}`.

If an agent, command, or skill it depends on has not been converted yet, ask
the user whether to convert that one too. Without it, the converted item
breaks in OpenCode. If it reads a file outside the snapshot and the built
items, add that file to the output. The build fails on an output path that does
not exist.

## 3. Audit for Claude-only behavior

Find every construct that OpenCode does not support or handles differently.
`bin/build-opencode` already handles these for every file:

- Frontmatter: drops `allowed-tools` and `argument-hint`. For agents, drops
  `name`, turns `tools` into `permissions` deny rules, and adds
  `mode: subagent`. Turns `model` aliases into full model IDs. Drops `model`
  from skills.
- Paths: `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_SKILL_DIR}` become absolute
  paths into the output. So does a doc named in backticks without a root, such
  as `practices/testing.md`.
- Names: `AskUserQuestion` becomes `question`, "Agent tool" becomes "subagent
  tool", and `coding-standards:` becomes `coding-standards/`.
- In skills, `$ARGUMENTS` becomes a phrase pointing at the user's request,
  because OpenCode skills take no arguments. OpenCode commands do expand
  `$ARGUMENTS` and `$1`, `$2`, and so on, so leave those as they are in
  commands.

Look for these, which still need a rewrite:

| Claude construct | OpenCode handling |
| --- | --- |
| `EnterPlanMode` / `ExitPlanMode` | No plan mode tool. Plan first and hold edits until the user approves the plan with the question tool. See the /work-on and /work-queue rewrites. |
| `SendMessage` to a running agent | Call the subagent tool again with that agent's `sessionID`. |
| `<!-- Workaround for bugs/... -->` | If the bug is in Claude Code, remove the workaround and its comment. |
| `WebFetch` / `WebSearch` | `webfetch` / `websearch` |
| `TodoWrite` / task tools | No equivalent. Ask for a checklist in the reply instead, or drop the instruction. |
| `Monitor` / `run_in_background` | The shell tool with `background: true`. |
| `Skill tool` | The `skill` tool, which takes the skill ID. |
| `@path` in a command | Not expanded in OpenCode command templates. Tell the agent to read the file. |
| `` !`cmd` `` in a skill | Only commands expand it. In a skill, tell the agent to run the command. |
| Hooks, mods, statusline | No equivalent without an OpenCode plugin. Stop and ask the user. |
| "Claude Code" behavior in prose | Rewrite it if OpenCode behaves differently. Leave it if it only names the tool. |

Check anything that is not covered here against the OpenCode V2 docs. Load the
`opencode` skill for the docs index. Do not guess.

If a construct cannot be translated without losing what the item is for,
stop. Tell the user the problem and ask whether to drop the item, cut it down,
or keep it Claude-only.

## 4. Update the build script

Edit `bin/build-opencode`:

1. Add each item to its array. Keep `SKILLS` alphabetical.
2. Put a rewrite in `convert_body` if it applies to any file. Otherwise add a
   block for that file after the copy loops, next to the /work-on and
   /work-queue blocks. Start it with a short comment saying why OpenCode needs
   the change. Write it with `rewrite` for literal text, or `rewrite_spans` for
   a regex span or a repeated match. Both fail the build on a miss. Write into
   `$STAGE`, and name `$OUT` in any path the item carries.
3. Add every new Claude-only token to `TOKENS`, so a future source edit that
   brings one back fails the build. Add it to `bin/run_doc_tokens.py` too. Both
   builds scan the copied `project-management/runs.md` with that list, and the
   Codex build scans its translated items with it.

## 5. Build and check

Run `bin/build-opencode` and fix it until it exits cleanly. Then, for each
item:

1. Run `diff -u` between the source and the generated copy. Confirm that every
   change was on purpose and that the rewritten text reads naturally.
2. Confirm that every path in the generated copy that the build could not
   check exists. The build checks only paths under the output.
3. Confirm that the frontmatter matches the OpenCode V2 field list for its
   kind: agents, commands, or skills.

Do not run `bin/build-opencode --link`. It installs the agents, commands, and
progress plugin into the user's config. Once the global config is set up, new
items show up after a rebuild: it links `opencode/agents`, `opencode/commands`,
and `opencode/plugin`, and lists `opencode/skills` under `skills`. If
`~/.config/opencode` is not set up that way, tell the user. Do not change it.

## 6. Report

Do not commit. Report:

- Which items were converted, plus any dependencies converted with them.
- Each rewrite that goes beyond the standard ones, and the reason for it.
- Anything that was dropped or cut down in the translation.
- A suggested commit message in the repo's style, such as
  `Translate /work-queue for OpenCode`.
