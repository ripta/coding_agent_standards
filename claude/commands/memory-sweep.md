---
description: (alpha) Sweep every memory directory, retier, expire, promote, and triage memories, and report rule churn
argument-hint: "[standards or specs repo paths for the churn report]"
allowed-tools: Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/memory.py:*), Read, Edit, Write, Glob, Grep, AskUserQuestion, ListAgents, SendMessage
---

This command is alpha. The user runs it by hand, about once a week, while the memory lifecycle is on trial.

Read `${CLAUDE_PLUGIN_ROOT}/rules/memory.md` and `${CLAUDE_PLUGIN_ROOT}/practices/memory-sweep-rules.md` first. The
first defines the rubric, the tiers, the instances, and the format. The second defines the thresholds, in "Thresholds",
and the promotion rules, in "Homes and Promotion". If either cannot be read, stop and tell the user the standards are
not available. Do not sweep from memory.

Run every script as `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/memory.py`. Its docstring describes each subcommand's
output.

`retier`, `trash`, and `note` each log one line as they run, and each needs a `--reason`. Give the reason that is true.
The trial review counts them. Run each as its answer is applied, so a session cut short loses nothing.

## 1. Report

Run `memory.py sweep`. Read the summary, then each directory's memories and problems.

## 2. Bookkeeping without asking

For each memory with `ready_pattern`, run `memory.py retier <file> pattern --reason threshold`. List each one in the
final report. Change nothing else without asking.

## 3. Questions

Ask through AskUserQuestion, up to four independent questions per call. Run the rounds back to back. Each question
names the memory, its directory's project, and its lesson in one line. A `ready_promote` memory goes through the
promotion table below instead, even when it is also `expired`.

- **expired**: keep it or trash it. To keep it, record a `confirmation (memory-sweep)` instance, then run
  `memory.py note <file> keep --reason expired`. When it is also `held`, set the hold's date to today, so the new
  instance does not reopen the offer. To trash it, run `memory.py trash <file> --reason expired`
- **contradicted**: show the contradiction and the scope as narrowed in-session. Offer to keep it or trash it. Run
  `memory.py note <file> keep --reason contradicted`, or `memory.py trash <file> --reason contradicted`
- **problems**: offer the fix for each problem that has one answer, such as an index line that names the wrong tier.
  Mend that line by hand, not with `retier`. A fix that trashes a memory uses `--reason deleted`

### The promotion table

The report's `promotions` lists every memory whose home is not `memory`, strongest first. Show one table of at most 10
rows per sweep. Do the reading yourself, so the user never has to open a memory:

1. Take memories from the top of the list. Read each one, and the section its `Home` names. Read past the first 10 only
   to fill the table, or to find duplicates of its rows
2. Merge memories that teach the same lesson into one row that names each file
3. Recommend one action per row:
   - **trash** when the home already says it. Quote the line that does
   - **move** for a pattern, a fact, or a lesson that came up on 2 or more days
   - **keep** for a one-case lesson, or when the memory is too narrow or too old for its home
4. Show the table in your reply: the project, the lesson in one line, the home, the number of days it came up, and the
   action with its reason. A fact carries no day count, so its row shows `fact` where the others show a number. Under
   the table, show the exact text each **move** would add
5. Ask once, for the whole table: apply it as recommended, change some rows, or apply nothing. Do not ask row by row.
   When a home has wider visibility, `${CLAUDE_PLUGIN_ROOT}/rules/disclosure.md` also needs its topics asked, as a
   `multiSelect` question with a `None` option. That is a second question in the same AskUserQuestion call. The table
   itself is still answered once

Apply the approved rows:

- **move**: write the lesson into its home, in that doc's voice, then trash the memory. When the home's repo is not the
  current one, take its path from the report's `project_path`, and ask only when nothing there names it. Follow
  `${CLAUDE_PLUGIN_ROOT}/rules/guardian-requests.md` for a repo that has a guardian. Trash the memory only once the
  guardian has applied the change. Commit only where the target repo's own instructions allow it. Otherwise leave the
  edit uncommitted, and name it in the report. Trash each file in the row with `--reason promoted`
- **keep**: hold it. When it is also `expired`, record a `confirmation (memory-sweep)` instance with the same date, and
  run `memory.py note <file> keep --reason expired`
- **trash**: trash it. Use `--reason redundant` when the home already says it. Otherwise use `contradicted` for a
  contradicted memory, `expired` for an expired one, and `deleted` for any other

Apply nothing when the user does not answer. Then say how many promotions remain. A sweep shows one table and never a
second.

### Holding and trashing

Hold by adding `Promotion: held <today> -- <reason>` after the `Scope` line. Then run
`memory.py note <file> hold --reason <why>`, where `<why>` is `one-case`, `narrow`, or `old` for a recommended keep.
Use `declined` when the user changed the row to keep. The log takes no other text.

Trash only with `memory.py trash <file> --reason <why>`, never `rm`. It moves the file to a dated trash directory, drops
its index line, and logs the reason.

## 4. Legacy triage

Triage one directory of `legacy` memories per sweep. Pick the directory with the most legacy memories, unless the
user names another in the arguments or an answer. Memories marked `untiered_new` go first. They were written since the
rule took effect, so each one is a miss to report.

Build one table: file, `type`, `suggested_tier`, a rubric home, a one-line scope, and whether it is a `HARD RULE`. A
home outside memory makes the memory a promotion candidate. Show the table in your reply, then ask for approval of the
whole table, with the rows to change. Apply the approved rows by adding the `Tier`, `Home`, and `Scope` lines and the
index prefix. Add a `Migrated: <today>` line after `Scope`, and no instances. The expiry clock starts at that date.

## 5. Rule churn

Run `memory.py churn --repo <path>` for each repo in the arguments. With none, use the standards checkout when the
current repo is one, and otherwise ask for its path once.

For each section in the output, classify each commit's edit to it, from `git -C <repo> show <sha> -- <file>`:

- **narrowing**: clarifies or tightens the rule
- **exception**: adds a special case or carve-out
- **reversal**: removes or inverts earlier text. Find when the removed text was added with
  `git -C <repo> log -S '<removed line>' --format='%h %ad' --date=short -- <file>`
- **restructure**: moves or rewords without changing meaning

Skip a commit already in `~/.local/state/coding_agent_standards/rule-churn.jsonl`. Append one line per new
classification there: `{"date", "repo", "file", "section", "sha", "class"}`.

Report a section with two or more exceptions in the log as a candidate to rewrite as a principle with examples. Report
one with two or more reversals as an open question for the user. Never edit a rule here.

## 6. Finish

Run `memory.py sweep --record` once every answer is applied. It saves today as the last sweep, and logs the summary for
the trial review. `memory.py evidence` prints that record for every sweep, and writes nothing.

The final report lists, in this order:

1. What was retiered, promoted, held, kept, and trashed, by file and directory, and how many promotions remain
2. The legacy rows migrated, and the directory triaged
3. Instance counts, and the `untiered_new` count with what it suggests
4. Churn candidates, with each section's classifications
5. Directories whose project path no longer exists, and indexes near the load cap
