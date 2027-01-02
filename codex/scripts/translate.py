"""Checked Codex adaptations of shared Claude workflows and role instructions.

Every platform-specific replacement must match exactly once. Source changes
require reviewing the adaptation rather than silently shipping stale behavior.
"""


def _worktrees(state_file):
    """Return the section that moves worktrees out of the checkout.

    Claude projects already ignore `.claude/worktrees/`, so the Claude skills keep their worktrees there. A Codex project
    usually ignores nothing under `.claude/`, so a worktree there shows up as untracked in the user's checkout.
    """
    return f"""## Worktrees

Create every worktree outside the user's checkout, under
`~/.local/state/coding_agent_standards/worktrees/<owner>-<repo>/`. Below, `<worktrees>` names that directory. Use
`$TMPDIR/worktrees/<owner>-<repo>/` when it cannot be written. Nothing then appears in the user's checkout, whatever
its gitignore says.

Record each worktree's path in {state_file}. On resume, use the recorded path, and never recompute it. A run that
another tool started may record a worktree inside the checkout. Resume it where it is.

"""


QUESTIONS = ("Use a supported question tool within its limits, or ask in chat.\nWait for explicit answers. An empty "
             "answer, preselected default, timeout, or tool permission grant is not consent.\n")


REPLACEMENTS = {
    'new-proposal': (
        ("""Invoked as `/new-proposal <description>`; the description is optional.""",
         """Invoke with `$new-proposal` and an optional description."""),
        ("""The description is passed as the skill's arguments. If arguments were provided, use them as the proposal's starting
description and move on.""",
         """Use the description in the user's request as the starting point."""),
        ("""with `python3 ${CLAUDE_SKILL_DIR}/../../scripts/proposals.py locate`, per
   "Lookup Rule" in""",
         """with `python3 ${CLAUDE_SKILL_DIR}/../../scripts/proposals.py locate` using
   Python 3.10 or later, per "Lookup Rule" in"""),
        ("""use Agent sub-tasks to scan for code, patterns, types, and conventions relevant to the proposal's
   domain, so the motivation and design are grounded in what exists.""",
         """scan for code, patterns, types, and conventions relevant to the proposal's domain. Use read-only
   Codex subagents when available and permitted, or inspect the code directly."""),
        ("""spawn the `adr-impact` agent (`coding-standards:adr-impact` under the plugin) on the description. Cite
   the ADRs it reports under Dependencies or Impacts. In the draft, list each conflict as an open design decision,""",
         """check the description against the project's ADRs using
   `${CLAUDE_SKILL_DIR}/../../references/agents/adr-impact.md`. Delegate to a read-only Codex subagent when available
   and permitted, or apply the same instructions directly. Cite the relevant ADRs under Dependencies or Impacts.
   In the draft, list each conflict as an open design decision,"""),
        ("""Make a single AskUserQuestion call. Every question the proposal needs goes in that one call, before you draft anything.""",
         """Collect every remaining question in one batch before drafting. Use a supported question tool within its
limits or ask in chat. With an asynchronous tool, wait for answers or an explicit skip before proceeding."""),
        ("""This is the one approval gate. Before writing the file, present a brief outline and confirm with AskUserQuestion:""",
         """Before writing the file, present a brief outline and request explicit approval in a supported question tool
or in chat. Include the following details."""),
        ("""Offer two approvals: write the draft, or write it and then critique it until it converges (Step 7). Mark neither as
recommended. The critique takes several agent passes, and only the user knows whether the draft warrants that now.""",
         """Offer to write the draft. When independent delegation is available and permitted, also offer to write and
critique the draft under Step 7. Present both choices without a recommendation."""),
        ("""the
`design-critic` agent (`coding-standards:design-critic` under the plugin) cannot run, say so and skip this step.""",
         """independent
delegation is unavailable, say so and skip this step. Give fresh Codex subagents the bundled role instructions in
`${CLAUDE_SKILL_DIR}/../../references/agents/design-critic.md` and
`${CLAUDE_SKILL_DIR}/../../references/agents/design-judge.md` as the loop calls for each role."""),
        ("""in `/proposal-reviewer`""", """with `$proposal-reviewer`"""),
        ("""to `/proposal-reviewer`""", """to `$proposal-reviewer`"""),
        ("""share a single AskUserQuestion call in""",
         """share a single question batch in"""),
        ("""using AskUserQuestion, on its own""", """in a question of its own"""),
        ("""component on its own, with AskUserQuestion, before the other items. They read the chosen directory. Then run `locate`
   again with `--start` set to a path in that component.""",
         """component on its own using a supported question tool or chat. Wait for the user's selection, then run
   `locate` again with `--start` set to a path in that component."""),
    ),
    'idea-intake': (
        ("""Invoked as `/idea-intake
  <ideas>`.""", """Invoke with `$idea-intake` and the ideas to capture."""),
        ("""Subagents classify and research one idea each. You split the input,
ask the user, check the subagents' evidence, and write the ideas file. Nobody else writes it.""",
         """You split the input, coordinate research, check the evidence, and write the ideas file.
When delegation is unavailable, classify and research the ideas yourself using the same brief and evidence checks."""),
        ("""Run `python3 ${CLAUDE_SKILL_DIR}/../../scripts/proposals.py locate`, per "Lookup Rule" in""",
         """Run `python3 ${CLAUDE_SKILL_DIR}/../../scripts/proposals.py locate` with Python 3.10+, per "Lookup Rule" in"""),
        ("""The ideas come from the skill's arguments. When there are none, ask for them on their own with AskUserQuestion. Nothing
else can be detected without them.""",
         """The ideas come from the user's request. When there are none, ask for them on their own and wait for input."""),
        ("""in the session's scratchpad""", """in a run-specific temporary directory outside the checkout"""),
        ("""Ask every question you can answer without research, in one AskUserQuestion call:""",
         """Collect the questions you can identify without research into one batch. Use a supported question tool within its
limits or ask in chat. Let the user skip questions:"""),
        ("""Before you ask, start Step 4's subagents for every idea that has no question. They run in the background while the
question is open. Do not hold them back.""",
         """Start research for the ideas that can proceed while answers are pending. Launch read-only subagents when available
and permitted, or research directly when the question interface lets work continue."""),
        ("""Skip the question when there is nothing to ask. When there are more than four questions, ask the four that unblock the
most ideas. Mark the rest `unclear` now, and carry their questions to Step 7. When the user does not answer, mark each
idea it asked about `unclear` the same way, and go on. The run never stops for an answer.""",
         """Skip the question when there is nothing to ask. Prioritize up to four questions that unblock the most ideas.
Carry the rest to Step 7 as `unclear`. Treat an explicit skip or a closed prompt without an answer as `unclear`.
An asynchronous tool's return leaves the question pending. Continue independent work while it is pending.
When a destination is missing, wait for the user's choice before writing there. Report any idea without a confirmed
destination in chat."""),
        ("""Start one subagent per idea, with the `general-purpose` type and the `sonnet` model. Run at most four at once. Start the
next as each one finishes. Each subagent is read-only. It never edits a file.""",
         """Use one read-only Codex subagent per idea when delegation is available and permitted. Use the session's model settings.
Run at most four at once within the session's slot limit. Start the next as each one finishes. When delegation is
unavailable, apply the brief below to each idea directly."""),
        ("""The subagent knows only its brief. Put all of this in it:""",
         """Give each subagent a self-contained brief. Use the same inputs for direct research:"""),
        ("""1. Read every cited `file:line`, proposal, and ideas heading yourself. When a result cites more than five, give them to
   the `citation-verifier` agent (`coding-standards:citation-verifier` under the plugin) instead.""",
         """1. Read every cited `file:line`, proposal, and ideas heading yourself. For more than five citations, you can delegate
   this check to a read-only Codex subagent using `${CLAUDE_SKILL_DIR}/../../references/agents/citation-verifier.md`."""),
        ("""When the evidence fails, run the subagent once more, with the failure in its brief. When it fails again,""",
         """When the evidence fails, research the failed claim once more. When it fails again,"""),
        ("""Write them in input order, at the end of the file.""",
         """Confirm the destination before writing. Replace a matching `unclear` section in place once it is resolved.
Append new sections in input order."""),
        ("""Gather every `unclear` idea's questions into one AskUserQuestion call, up to four questions. When there are more, ask in
rounds of four, with no pause between rounds.""",
         """Gather the remaining questions for `unclear` ideas. Ask in batches within the question tool's limits or in chat.
Use the same rules as Step 3 for pending and skipped questions."""),
        ("""Run the subagent again for each answered idea, with the answers in its brief.""",
         """Research each answered idea again using the user's answers."""),
        ("""When the user does not answer, write each idea as `unclear`, with its questions in the section. Do not wait. A later
  run that gets the same idea asks again""",
         """When the user skips a question or closes the prompt without an answer, write the idea as `unclear` with its questions
  if its destination is known. Update a matching `unclear` section in place. A later run that gets the same idea asks again"""),
        ("""- This skill has two question checkpoints, Step 3 and Step 7. That is a deliberate exception to the one-checkpoint rule
  in `${CLAUDE_SKILL_DIR}/../README.md`. Step 7's questions come from research, so they cannot be asked up front.
  Step 3 asks what it can, and Step 7 never blocks: an unanswered idea is written as `unclear`""",
         """- This skill has two question checkpoints. Step 3 asks what it can up front. Step 7 asks questions raised by research"""),
    ),
    'land-branch': (
        ("""When a tool whose name ends in `land_branch_status` is available, it shows the run's progress to the user. Skip this
section when the tool is absent.

- Call it whenever the step changes, with the step in `current.step`. The steps are `detecting` for Step 1, `planning`
  for Steps 2 and 3, `opening` while a batch opens, `waiting` while the watcher is armed, `fixing` while a batch is
  being fixed, and `confirming` for Step 6. Name the batch in `current.batch` for `opening` and `fixing`
- Before a run file exists, pass the planned batches in `batches`, each `not-started`. Pass an empty list until Step 2
  has a plan
- Once `land_batch.py init` has printed the run file, pass its path as `run_file`, and leave `batches` out. The tool
  reads the batches from the file, and reads them again after every tool call. A batch that changes status needs no
  call of its own
- A run that stacks has no such file. Pass every batch in `batches` on each call, with its status and its PR number.
  Call again whenever a batch changes status
- Say in `notes` why a batch stopped, or what it waits on, keyed by batch name. Each call replaces the notes, so
  repeat the ones that still hold
- On a resume, make the first call as soon as Step 1 item 3 finds the run file
- End with step `finished` once Step 6 is done, or `stopped` when the run stops under "Stopping"

""",
         """If `update_plan` is available, show one checklist step per batch once Step 2 has a plan, and update it
when a batch changes status. Map `not-started` to pending, `open` to in_progress, and `merged` to completed. Keep a
`stopped` batch pending, with the reason in the step text. Put the PR number in the step text once the PR is open.
Never mark an unmerged batch completed just to close the checklist. When `update_plan` is unavailable, report these
transitions in commentary. The run file remains the recovery source.

"""),
        ("""## Step 1: Detect, without asking""",
         _worktrees("the run file") + """## Step 1: Detect, without asking"""),
        ("""1. Run `pr_watch.py preflight` through `cg_run`, as `merge-fix-loop` describes, with no `--base` yet.""",
         """1. Run `pr_watch.py preflight` as `merge-fix-loop` "Scripts" describes, with no `--base` yet."""),
        ("""The user's next `/land-branch <branch>` is then""",
         """The user's next `land-branch` run on
   `<branch>` is then"""),
        ("""5. Write the plan to the scratchpad as JSON.""",
         """5. Write the plan as JSON to a file under `$TMPDIR`."""),
        ("""Put every question into one AskUserQuestion call. The plan approval is part of it.""",
         """Collect every question into one batch. The plan approval is part of it.\n""" + QUESTIONS.rstrip()),
        ("""It authorizes nothing else.""",
         """It authorizes nothing else.\nIt does not bypass the session's sandbox or command approvals."""),
        ("""<toplevel>/.claude/worktrees/stage-<topic> <snapshot>`,
    where `<toplevel>` is `git rev-parse --show-toplevel` in the user's checkout. A path relative to a subdirectory
    would put the worktree inside it. It is never pushed.""",
         """<worktrees>/stage-<topic> <snapshot>`. It is never pushed."""),
        ("""<toplevel>/.claude/worktrees/<topic>-<batch>""", """<worktrees>/<topic>-<batch>"""),
        ("""--worktrees <toplevel>/.claude/worktrees """, """--worktrees <worktrees> """),
        ("""Save preflight's output and the
verified plan to files in the scratchpad.""",
         """Save preflight's output and the
verified plan to files under `$TMPDIR`."""),
        ("""write a checks file in the scratchpad:""", """write a checks file under `$TMPDIR`:"""),
        ("""then runs `/land-branch` again.""", """then runs the `land-branch` skill again."""),
        ("""1. Write its PR title and body to files in the scratchpad.""",
         """1. Write its PR title and body to files under `$TMPDIR`."""),
        ("""`${CLAUDE_SKILL_DIR}/../../commands/pr-description.md`. Name the batches it lands""",
         """`${CLAUDE_SKILL_DIR}/../pr-description/SKILL.md`. Name the batches it lands"""),
        ("""re-entry command, `/land-branch <snapshot>`, which resumes from the run file. A squash merge leaves no trace of the
original commits""",
         """re-entry request: run the `land-branch` skill again with `<snapshot>`. It resumes from the run file.
A squash merge leaves no trace of the original commits"""),
        ("""Use the session scratchpad when the
directory cannot be written.""",
         """Use `$TMPDIR` when the
directory cannot be written."""),
    ),
    'branch-sweep': (
        ("""The script needs the network, `gh`, and writes to `.git/config`. The Bash sandbox blocks all three. Run it through
`cg_run`, which runs outside the sandbox. When cg is unavailable, run it through Bash with the sandbox disabled. Run
every other command one at a time, per""",
         """The script needs the network, `gh` with its credentials in `~/.config/gh`, and writes to `.git/config`. When the
session's sandbox blocks any of them, request escalated permissions through the session's approval mechanism. Run
every other command one at a time, per"""),
        ("""Then put every branch that could go into one AskUserQuestion call: those whose action is `ask`,""",
         """Then put every branch that could go into one question. Ask it in chat when no question tool is available. Those
are the branches whose action is `ask`,"""),
    ),
    'merge-fix-loop': (
        ("""## Scripts""",
         _worktrees("the `.loop.json` file") + """## Scripts"""),
        ("""`gh` reads its credentials from `~/.config/gh`, which the Bash sandbox blocks. Run every `gh` and `pr_watch.py` command
through `cg_run`, which runs outside the sandbox. Run them from the PR's worktree, so `gh` finds the repository. Without
a checkout, pass the global `--repo OWNER/NAME` before the subcommand, as in `pr_watch.py --repo OWNER/NAME snapshot`.
When cg is unavailable, run them through Bash with the sandbox disabled.""",
         """`gh` and `pr_watch.py` need network access and `gh`'s credentials in `~/.config/gh`. So do `git fetch` and
`git push`. When the session's sandbox blocks any of them, request escalated permissions through the session's
approval mechanism. Run them from the PR's worktree, so `gh` finds the repository. Without a checkout, pass the global
`--repo OWNER/NAME` before the subcommand, as in `pr_watch.py --repo OWNER/NAME snapshot`."""),
        ("""3. **The tool call.** Run `watch` through `cg_run` with `wait_timeout_ms` about 60 seconds above the script's timeout.
   If cg returns `timed_out`, resume it with `cg_wait`, and do not start a second watcher.""",
         """3. **The tool call.** When a tool whose name ends in `cg_run` is available, run `watch` through it with
   `wait_timeout_ms` about 60 seconds above the script's timeout. If it returns `timed_out`, resume it with `cg_wait`.
   Otherwise run `watch` with the session's shell tool. When the call returns with a running session ID, keep waiting
   on that same command with the corresponding tool. Never start a second watcher."""),
        ("""Use the
session scratchpad when that directory cannot be written.""",
         """Use
`$TMPDIR` when that directory cannot be written."""),
        ("""Put every question this run needs into one AskUserQuestion call. """,
         """Collect every question this run needs into one batch.\n""" + QUESTIONS),
        ("""which the user runs as `! gcloud auth login`.""",
         """which the user runs in their own terminal."""),
        ("""<toplevel>/.claude/worktrees/<topic> <commit>`, where
   `<toplevel>` is `git rev-parse --show-toplevel` in the user's checkout. A path relative to a subdirectory would put
   the worktree inside it. The user's branch""",
         """<worktrees>/<topic> <commit>`. The user's branch"""),
        ("""`${CLAUDE_SKILL_DIR}/../../commands/pr-description.md`, against the base. Write
   the body to a file in the scratchpad""",
         """`${CLAUDE_SKILL_DIR}/../pr-description/SKILL.md`, against the base. Write
   the body to a file under `$TMPDIR`"""),
        ("""`gh run view <run> --log-failed --job <job>`, through `cg_run`. The captured stdout is the log""",
         """`gh run view <run> --log-failed --job <job>`. Through `cg_run`, the captured stdout is
     the log. Otherwise send the output to a file under `$TMPDIR`, and read that file"""),
        ("""Skip its plan-mode step.""",
         """Skip its planning and approval step."""),
        ("""Write each reply to a file in the scratchpad""",
         """Write each reply to a file under `$TMPDIR`"""),
        ("""command, `/merge-fix-loop <number>`, which resumes from the state files.""",
         """request: run the `merge-fix-loop` skill again with `<number>`. It resumes from the state files."""),
        ("""Never hand a
  background subagent its own watcher or Monitor. Claude Code can drop the second report of a background subagent that
  still has background work running, and the loop then stalls with nothing left to wake it""",
         """Never hand a
  subagent its own watcher. This session owns the only watcher, so a lost or late subagent report cannot leave the
  loop with nothing to wake it"""),
        ("""- Run `gh`, `gcloud`, and `pr_watch.py` through `cg_run`.""",
         """- Run `gh`, `gcloud`, and `pr_watch.py` with network access, as "Scripts" says."""),
    ),
    'debug-ci': (
        ("""or enters plan mode to debug real failures.""",
         """or plans a debug session for real failures."""),
        ("""use AskUserQuestion:""",
         """ask the user with a supported question tool, or in chat:"""),
        ("""`gcloud builds log <build-id> --region=<region>` through `cg_run`. The run's
   captured stdout file is the log.""",
         """`gcloud builds log <build-id> --region=<region>`. Through `cg_run`, the run's
   captured stdout file is the log. Otherwise send the output to a file under
   `$TMPDIR`. That file is the log."""),
        ("""3. Enter plan mode via `EnterPlanMode` to conduct a full debug session:""",
         """3. Plan a full debug session. Do not edit any file until the user approves
   the plan:"""),
        ("""Use Explore agents if needed""",
         """Use read-only exploration subagents if needed"""),
    ),
    'release': (
        ("""Otherwise ask which to release with AskUserQuestion.
     Offer the components, plus the whole repo as the last option. The tool takes
     at most four options. With more than three components, list them all in the
     question, offer the first three, and say the user can name another under
     Other. A component with no tags yet is not listed, so the user names its
     path under Other.""",
         """Otherwise ask which to release with a supported question tool, or in chat.
     Offer the components, plus the whole repo as the last option. When the
     tool's option limit is lower than that list, list every component in the
     question, offer as many as fit, and accept another component's name in
     text. A component with no tags yet is not listed, so the user names its
     path in text."""),
    ),
    'proposal-reviewer': (
        ("Completes the proposal pipeline: research -> draft -> design review -> accepted.",
         "Follows the proposal pipeline from research through drafting and design review to acceptance."),
        ("Then ask the entry gates in one AskUserQuestion call:",
         "Ask the entry gates together, splitting only when the available question tool's limits require it:"),
        ("As soon as the call returns, update the proposal file for each decision.",
         "As soon as explicit user answers arrive, update the proposal file for each answered decision."),
        ("once a gate call returns with no decision\noverturned and nothing changed.",
         "once explicit gate answers confirm no decision\nwas overturned and nothing changed."),
        ("Write each round's decisions to the proposal file as soon as the call returns, so progress survives interruption",
         "Write each round's decisions to the proposal file as soon as explicit answers arrive, so progress survives interruption"),
        ("""## Workflow""",
         """## Codex tools

Use the session's exposed question tools within their supported mode and limits.
Otherwise ask in chat. Collect independent questions in one batch where supported;
split a round only when tool limits require it. Keep dependent questions in later rounds.
For multiple selections, accept candidate IDs in text when the tool has no multi-select.
Preserve the None option and contradiction checks. Always wait for explicit answers
before dependent work. An asynchronous question returning is not an answer. An empty
answer, preselected default, timeout, or tool permission grant is not consent.

Delegate using ordinary Codex subagents and the bundled role instructions:

- `${CLAUDE_PLUGIN_ROOT}/references/agents/adr-impact.md` for ADR conflicts
- `${CLAUDE_PLUGIN_ROOT}/references/agents/design-critic.md` for independent critique
- `${CLAUDE_PLUGIN_ROOT}/references/agents/design-judge.md` for convergence rulings
- `${CLAUDE_PLUGIN_ROOT}/references/agents/citation-verifier.md` for citation checks
- `${CLAUDE_PLUGIN_ROOT}/references/agents/reviewer.md` for the final ADR review

Read the relevant role before delegating. Give the child the role instructions or
their absolute path, the proposal and checkout paths, the absolute bundle path,
and its task. Inherit session model settings. Use fresh critics with only the
inputs the workflow permits; do not fork coordinator history into a blind review.
Use available spawn, wait, status, and messaging tools. Run independent scans in
parallel when capacity permits, otherwise sequentially. Release finished child
slots when supported. These references do not register custom agent types.
If a role cannot run, report it and follow the workflow's stated fallback. If the
judge cannot run, return the unresolved question to the user; do not invent a ruling.
Workflow authorization never bypasses session permissions or higher-priority instructions.

## Workflow"""),
        ("""3. Use Agent sub-tasks to scan the codebase for code relevant to the proposal's domain. Look for existing patterns,
   types, interfaces, and conventions that will inform design choices. Scans are lookup work. Spawn `Explore` with
   `model: sonnet` for them""",
         """3. Use read-only exploration subagents to scan the codebase for code relevant to the proposal's domain. Look for
   existing patterns, types, interfaces, and conventions that will inform design choices. If exploration delegation
   is unavailable, scan directly"""),
        ("""- Ask every question through the AskUserQuestion tool. Never ask a question as plain prose and wait for a typed reply.
  Batching changes how many questions go in one call. It never replaces the tool""",
         """- Ask using the Codex tools guidance above. Wait for explicit user answers before recording user decisions.
  Keep all entry gates and review gates, including when questions must be asked in chat"""),
        ("""A round
   is the first eligible questions in foundational order, up to four.""",
         """A round
   is the first eligible questions in foundational order, up to four, reduced to the available tool's limit when needed."""),
        ("""Do all three checks before asking. Then present every inconsistency, gap, and weak decision in one AskUserQuestion call.
When there are more than four, ask in successive calls of up to four. Resolve inconsistencies before continuing. In
autonomous mode, decide these instead, as "Autonomous Mode" describes.""",
         """Do all three checks before asking. Present every inconsistency, gap, and weak decision together, splitting only
when the available question tool's limits require it. Resolve inconsistencies before continuing. In autonomous mode,
decide these instead, as "Autonomous Mode" describes."""),
        ("whether to mitigate or accept. Batch these into one call, or successive calls of up to four.",
         "whether to mitigate or accept. Batch these within the available question tool's limits, or ask in chat."),
        ("Then ask in one AskUserQuestion call, or successive calls of up to four questions:",
         "Then ask together, splitting only when the available question tool's limits require it:"),
        ("decides. So it asks in rounds: one AskUserQuestion call per round of up to four independent questions.",
         "decides. So it asks in rounds, batching independent questions within the available question tool's limits."),
        ("""Never split a
  round into one call per question. Never merge dependent questions into one round""",
         """Split a
  round only when the available tool's limits require it. Never merge dependent questions into one round"""),
    ),
    'design-convergence': (
        ("""acceptable options, the `design-judge` agent rules. Under the plugin the agents are named
`coding-standards:design-critic` and `coding-standards:design-judge`.""",
         """acceptable options, the `design-judge` agent rules. Use ordinary Codex subagents with the bundled instructions at
`../references/agents/design-critic.md` and `../references/agents/design-judge.md`. Resolve these paths relative to this
document. Give each child the absolute bundle and checkout paths. Inherit session model settings. A fresh critic
receives only its allowed inputs, without coordinator history. If the critic cannot run, the caller falls back to
manual review. If the judge cannot run, ask the user to settle the unresolved question."""),
        ("""## Models

Use the deep model where the work is tracing a failure through code, and a cheaper one where it is lookup.

- **`design-critic` and `design-judge`: Opus**, as their frontmatter sets. Re-check passes stay on Opus too. Finding a
  defect in changed text, or one a fix caused elsewhere, takes the same tracing as the first pass
- **Codebase scans and inventories: Sonnet.** Spawn `Explore` with `model: sonnet` for questions like "where is X
  produced" or "map every caller of Y"
- **File:line citations: `citation-verifier`** (Haiku), for citations in the proposal and in critic output you are about
  to rely on. Do not spend a critic pass checking citations
- **Proposal format**: check it yourself against `proposals.md`. It is not a critique""",
         """## Delegation

Inherit the session's model settings for all subagents. Use read-only exploration subagents for codebase scans and
inventories. For file:line citations in the proposal and critic output, use the bundled instructions at
`../references/agents/citation-verifier.md`; do not spend a critic pass checking citations. Check proposal format
yourself against `proposals.md`. It is not a critique.

Resolve the standard named `rules/decision-making.md` against the bundle root, one directory above this document.
Use the caller's question handling and approval boundaries. This protocol never authorizes accepting a proposal,
creating ADRs, or committing without the caller's required user choice."""),
    ),
    'citation-verifier': (
        ("""- Read working-tree files with Read.
- Read a file at a revision with `git show <rev>:<path>`. Use Bash for nothing
  else. Never run a git command that changes state.""",
         """- Read working-tree files with the session's file-reading tools or read-only shell commands.
- Read a file at a revision with `git show <rev>:<path>`. Never run a command that changes state."""),
    ),
    'work-queue': (
        ("""It shows `DONE` in the status payload then, and not before.""",
         """It is `DONE` then, and not before."""),
        ("""## 7. Parallel rows
""",
         _worktrees("the state file") + """## 7. Parallel rows
"""),
        ("""`<toplevel>` is
`git rev-parse --show-toplevel` in the main checkout.

""",
         ""),
        ("""`Plan` has no Edit or Write tools. Bash can still write, so the brief is the
guard.""",
         """Nothing stops the subagent from writing, so the brief is the guard.
Skip the lookahead unless a child slot is free beside the implementer, the
reviewer, and the ADR check."""),
        ("""<toplevel>/.claude/worktrees/work-queue-<row slug> HEAD`""",
         """<worktrees>/work-queue-<row slug> HEAD`"""),
        ("""When `git check-ignore` says the main checkout
does not ignore `.claude/worktrees/`, add that directory to the `info/exclude`
that `git rev-parse --git-path info/exclude` names. Never edit `.gitignore` for
it.
""",
         """The worktree is outside the checkout, so no ignore entry is
needed.
"""),
        ("""Start by calling the EnterPlanMode tool, before any other action. Skip this
step if the session is already in plan mode.
""",
         """Plan first using read-only exploration. Do not edit project files, reports,
stage, commit, or stash until the user explicitly approves the complete plan.
Do not try to switch collaboration modes. Present the plan in chat and ask
for explicit approval; wait for the user's reply. A checklist update, question
default, empty answer, timeout, or tool permission grant is not run approval.
Use an available question tool only within its supported mode and limits;
otherwise ask in chat. For multiple selections, accept IDs in text.
Workflow approval never bypasses sandbox, command approval, or higher-priority
instructions. Request command permissions through the session's actual
approval mechanism when needed.
"""),
        ("""This session is the coordinator. It plans, delegates, triages, commits, and
keeps the session reports. It does not write code. Each milestone goes to a
fresh `implementer` agent, and each review to a fresh `reviewer` and
`adr-impact` agent. Under a plugin they are named
`coding-standards:implementer`, `coding-standards:reviewer`, and
`coding-standards:adr-impact`. Keeping the code out of this session's context is
what lets it hold the whole run without drifting.

""",
         """This session is the coordinator. It plans, delegates, triages, commits, and
keeps the session reports. It does not write code. Read the bundled role
instructions at `${CLAUDE_PLUGIN_ROOT}/references/agents/implementer.md`,
`${CLAUDE_PLUGIN_ROOT}/references/agents/reviewer.md`, and
`${CLAUDE_PLUGIN_ROOT}/references/agents/adr-impact.md` before delegating.
Each milestone gets a fresh ordinary Codex subagent with the implementer
instructions; each review gets fresh subagents with the reviewer and ADR
instructions. These are reference files, not registered custom agent types.

Use the session's exposed spawn, message, follow-up, wait, and status tools.
Tool names and schemas vary between Codex surfaces. Give each child its role
instructions or their absolute path, the checkout and bundle paths, its brief,
and the approved plan and authorization boundaries. Inherit model settings.
Explore with read-only subagents. Run reviews in parallel when slots permit;
otherwise run the reviewer and ADR check sequentially. Release finished child
slots when the exposed tools support it, retaining the implementer for fixes.
Before implementation, confirm there is capacity for the implementer plus
one reviewer child. If only one child slot is available and the session cannot
suspend and resume the implementer with its context intact, stop and explain
that two child slots are required. Do not close the implementer to make room
and silently replace it with a fresh context for milestone fix rounds.
If delegation or follow-up is unavailable, stop before implementation and
explain the missing capability. Do not silently replace independent review
with coordinator self-review.

"""),
        ("""${CLAUDE_PLUGIN_ROOT}/commands/work-on.md""",
         """${CLAUDE_PLUGIN_ROOT}/skills/work-on/SKILL.md"""),
        ("""Its
plan mode and plan approval happen once for the whole run, not per milestone,""",
         """Its
planning and explicit approval happen once for the whole run, not per milestone,"""),
        ("""those with the sandbox disabled, through the permission prompt. The plan
  names each one, so approving it covers them.""",
         """those through the session's command approval mechanism when required. The
  plan names each one, but run approval does not grant command permissions."""),
        ("""## 1. Plan mode: build the run""",
         """## 1. Build the run for approval"""),
        ("""the project's `CLAUDE.md` too. Every
   milestone runs the scope that item 8 picks before it commits.""",
         """the project's `AGENTS.md` and any applicable `CLAUDE.md` too. Every
   milestone runs the scope that item 8 picks before it commits."""),
        ("""`design-critic` agent
   (`coding-standards:design-critic`) for the reach check""",
         """subagent with the role instructions at
   `${CLAUDE_PLUGIN_ROOT}/references/agents/design-critic.md` for the reach check"""),
        ("""7. Front-load every question. Ask them together, in one batch, before calling
   ExitPlanMode.""",
         """7. Front-load every question. Collect them together before requesting
   approval, using chat or supported question tools within their limits."""),
        ("""Before any ExitPlanMode call, write the plan file and wait for that write to
succeed. Send the exit in a later response. An exit sent in the same response
runs even when the write fails. Write the plan as literal text, with no
variables or string methods. Auto mode refuses any other write to that file.

""",
         ""),
        ("""Call ExitPlanMode. That approval is the only gate in the run.""",
         """Present this complete plan and the run's authorization scope in chat. Ask the
user to approve it explicitly and wait for their reply. Do not start the run
while approval is pending. This is the run's single workflow approval gate;
command permission prompts remain separate. Record the approved plan and its
scope in the first run report after approval so a resumed run can recover it."""),
        ("""proposals instead, and hand off. Do not schedule in plan mode. Plan mode
cannot write, and scheduling has its own approval in `/schedule-proposal`.""",
         """proposals instead, and hand off. Keep discovery read-only. Scheduling has
its own approval in the bundled `schedule-proposal` skill."""),
        ("""does. That includes its one multi-select AskUserQuestion call.""",
         """does. Ask for the selected IDs in text when multi-select is unavailable."""),
        ("""When the user picks nothing, or there is nothing to offer, stop. Otherwise
call ExitPlanMode with a plan that implements nothing. It names the picks, in
the order `candidates` gave. It says the run will schedule them and then plan
again. Approving it only leaves plan mode, so `/schedule-proposal` can write.
It authorizes nothing in "What the user authorizes by approving the plan".

Once approved, run the handoff yourself. Do not print it as commands for the
user to type.

1. Invoke `/schedule-proposal` with the Skill tool, passing the picks, as in
   `/schedule-proposal PROJ-012 PROJ-015`. Under a plugin it is named
   `coding-standards:schedule-proposal`. Follow it through its own approval.
2. When it added no queue row, stop. Nothing in sections 2 to 6 runs.
3. Otherwise call EnterPlanMode and start section 1 again with this run's
   arguments. Run "When there is nothing to run" at most once per run. If
   `next` still finds no row, report that and stop.

""",
         """When the user picks nothing, or there is nothing to offer, stop. Otherwise
read `${CLAUDE_PLUGIN_ROOT}/skills/schedule-proposal/SKILL.md` and follow it
with the picked IDs, in the order `candidates` gave. This is scheduling only;
it authorizes nothing in "What the user authorizes by approving the plan".
Scheduling keeps its own layout approval. Do not invoke a Claude command or
assume a skill invocation tool exists: read and follow the bundled skill.

When it added no queue row, stop. Otherwise start section 1 again with this
run's arguments and obtain approval of the implementation plan. Run this
scheduling handoff at most once per run. If `next` still finds no row,
report that and stop.

"""),
        ("""When a tool whose name ends in `work_queue_status` is available, it shows the
run's progress to the user. Call it with the whole run right after
ExitPlanMode. Call it again whenever a milestone's run status or the current
step changes, and with step `finished` when the run is done. Skip it when the
tool is absent.

Pass each row in its `rows` array, with the row's range as `id`. Pass each
milestone with its `PROJ-NNN MN` ID, and a `DROPPED` milestone with run status
`DROPPED`. Use step `row-review` for a row review.

When rows run in parallel, set `current` on each row in flight, with the
milestone and step that row is on. A row's `current` wins over the run's own.
Use step `integrating` while the coordinator rebases, checks, and
fast-forwards that row. Mark a row's `current` `finished`, or leave it out,
once that row is done. With one row in flight, `current` on the run or on the
row reads the same. Send step `finished` on the run's own `current` only when
the whole run is done.

A rewritten history that the run recovers, per `runs.md` "The State File",
changes its SHAs. Pass the new short SHAs at the next `work_queue_status` call.

""",
         """If `update_plan` is available, show one checklist step per milestone after
approval and update it when progress changes. Map QUEUED to pending,
IN PROGRESS to in_progress, and DONE to completed. Keep HELD and BLOCKED
pending with their status and reason in the step text. Label DROPPED as
DROPPED and completed; it means no work remains, not that code was built.
During row and final reviews, explain which review is running. Never mark
unfinished work completed just to close the checklist. When `update_plan`
is unavailable, report these transitions in commentary. The full statuses
and reasons live in the run report, which remains the recovery source.

"""),
        ("""Set that row's `current` to
step `integrating` while it integrates, and call the status tool for that row as
section 2 says.""",
         """Say in commentary that the row is integrating, and again when it is done."""),
        (""""A pinned choice" section says. Do not
   re-enter plan mode, and do not present a plan for approval.""",
         """"A pinned choice" section says. Include the implementer reference and approved
   run scope. Do not request another milestone plan approval."""),
        ("""(`coding-standards:adr-impact`) on the working-tree diff,""",
         """with the bundled ADR instructions on the working-tree diff,"""),
        ("""   Send the fix and trace findings to the same implementer with SendMessage,
   so it keeps its context. It re-runs the local checks, rebuilds its patches,
   and reports again.

   While waiting on any agent, keep a fallback timer armed, such as a
   background `sleep 600`. A lost report or notification otherwise stalls the
   run with nothing to wake it. An agent that hangs or dies does the same.
   When the timer fires and the agent has not reported, check its liveness
   before re-sending anything. Never kill a command the agent started. A
   restarted test suite costs more than waiting for it.

   The agent's transcript is the notification's `<output-file>`. It is JSONL,
   and too large to read whole. Query it instead with
   `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/agent_liveness.py <output-file>`.
   Its `last` is the time of the latest entry. Its `pending` lists the tool
   calls that have no result yet. Act on the first case that applies:
   - The transcript ends with the agent's report. It finished, and its
     notification was lost. Read the report.
   - `last` moved since the previous check. The agent is alive. Re-arm the
     timer.
   - A pending call is to a tool whose name ends in `cg_run` or `cg_wait`. Find
     its run with `cg_list`, `state: running`, and this session's `session_id`
     from `cg_info`. Subagents share it. Match the run by its command. Two
     parallel rows run the same command, so match by the directory it ran in
     too. `agent_liveness.py` reports a pending call's `cwd` when the call
     names one. Read the run's output with `cg_stdout`, `from: tail`, and
     compare its elapsed time with `cg_stats` for the same command. Output that grew since the previous
     check, or an elapsed time within the usual range, means wait. Neither
     means the run is stuck. A `running` run with no `started_at` carries no
     liveness signal. Treat it as unknown.
   - A Bash call is pending. Wait. Without cg, the agent runs its checks
     through Bash, and a slow check looks the same as a stuck one. The Bash
     tool's timeout does not kill the command. It moves it to the background.
   - The agent's latest notification says it is waiting on its own background
     work, and `last` has not moved since. Wait. The agent resumes when that
     work finishes. Its output is the `<task-id>.output` file beside the
     transcript, where `<task-id>` is the ID the agent's last tool result
     names. Output that grows means it is still working.
   - Some other call is pending and `last` has not moved. Compare
     `git diff --stat` with the previous check, not `git status`. New edits to
     files that were already modified do not show in `git status`. When the
     milestone touches a submodule, compare
     `git submodule foreach --recursive 'git diff --stat'` too, since the
     superproject shows the submodule as one path. No change means it is
     stuck.
   - Nothing is pending and `last` has not moved. The agent is dead.

   Nudge a stuck or dead agent once with SendMessage. Ask it what it is
   waiting on. If the next check shows no progress, stop it with TaskStop.
   Stopping an agent also kills every background command it started. Never
   stop one that is waiting on its own background work.

   Spawn a fresh agent with the same brief. Tell it the working tree holds the
   stopped agent's partial work, and to continue from it. Record the restart
   in the session report.

   <!-- Workaround for bugs/20261005-subagent-second-report-dropped.md. Remove once that bug is fixed. -->
   A "finished" notification may say the agent's report was delivered
   earlier while a follow-up is still unanswered. That report is the old one.
   Read the end of the agent's transcript, the notification's `<output-file>`,
   for its answer to the follow-up.

""",
         """   Send the fix and trace findings as a follow-up to the same implementer,
   using the session's follow-up tool so an idle child resumes its turn.
   A message-only tool may not restart an idle child. It re-runs the local
   checks and reports again. Associate each report with its milestone and fix
   round; an old completion notification does not satisfy a new request.

   Wait with the session's agent wait tool using bounded timeouts of at most
   60 seconds, and keep the user informed during long work. A timeout does
   not mean failure or deadlock. Inspect exposed agent status and ask for a
   progress update when needed. Do not parse Claude transcripts or start a
   shell timer. Do not kill or duplicate a running check because it is slow.
   If a child fails, establish that its commands have finished before starting
   a replacement. If that cannot be established, stop dependent writes and
   report the unresolved work. A replacement receives the original brief,
   the current diff and partial work, and the approved scope. Record restarts
   in the session report. Review agents report only and never edit files.

"""),
        ("""- Awaiting deploy: its state is `awaiting deploy`. Its code is finished,
     and only the user can say the deploy is live. It is a question in item 7.""",
         """- Awaiting deploy: its state is `awaiting deploy`. Its code is finished,
     and only the user can say the deploy is live. It is a question in item 7.
     Until explicitly confirmed live, hold its row or milestone suffix.
     Approval of the run alone does not confirm a deployment."""),
    ),
    'work-on': (
        ("""Start by calling the EnterPlanMode tool, before any other action. Skip this
step if the session is already in plan mode.
""",
         """Plan first using read-only exploration. Do not edit project files, reports,
stage, commit, or stash until the user explicitly approves the complete plan.
Do not try to switch collaboration modes. Present the plan in chat and ask
for explicit approval; wait for the user's reply. A checklist update, question
default, empty answer, timeout, or tool permission grant is not run approval.
Use an available question tool only within its supported mode and limits;
otherwise ask in chat. For multiple selections, accept IDs in text.
Workflow approval never bypasses sandbox, command approval, or higher-priority
instructions. Request command permissions through the session's actual
approval mechanism when needed.
"""),
        ("""Once in plan mode, work on the proposal milestone in $ARGUMENTS by following""",
         """Work on the proposal milestone in $ARGUMENTS by following"""),
        ("""Then ask the user to choose before you call ExitPlanMode.""",
         """Then ask the user to choose before requesting plan approval."""),
        ("""   Before any ExitPlanMode call, write the plan file and wait for that write to
   succeed. Send the exit in a later response. An exit sent in the same response
   runs even when the write fails. Write the plan as literal text, with no
   variables or string methods. Auto mode refuses any other write to that file.

""",
         ""),
        ("""7. Once the user approves the plan, set the milestone's status to
   `IN PROGRESS`.""",
         """7. Present the complete plan in chat and wait for the user's explicit
   approval before any edits. Under an approved `work-queue` run, its plan
   and authorization cover this step; do not ask again per milestone.
   Once approved, set the milestone's status to `IN PROGRESS`."""),
        ("""`design-critic` agent (`coding-standards:design-critic` when installed as a
   plugin) for the reach check""",
         """subagent with the role instructions at
   `${CLAUDE_PLUGIN_ROOT}/references/agents/design-critic.md` for the reach check"""),
        ("""12. Review the change with the `reviewer` agent, named
    `coding-standards:reviewer` when installed as a plugin.""",
         """12. Spawn an ordinary Codex subagent with the instructions in
    `${CLAUDE_PLUGIN_ROOT}/references/agents/reviewer.md`."""),
        ("""same message, spawn the `adr-impact` agent
    (`coding-standards:adr-impact`) on the working-tree diff, and tell the
    reviewer it runs beside it. When `adr-impact` is not available, skip it and
    do not tell the reviewer.""",
         """same review round, spawn a fresh subagent with the instructions in
    `${CLAUDE_PLUGIN_ROOT}/references/agents/adr-impact.md` on the diff.
    Tell the reviewer the ADR check is covered separately. If slots are
    limited, run the two reviews sequentially. Give both the checkout and
    bundle paths and the approved scope. Reviews report only and never edit.
    If delegation is unavailable, stop before implementation and explain
    the missing capability. Use exposed message, follow-up, status, and wait
    tools within their schemas; a timeout is not failure. Wait in intervals
    of at most 60 seconds and send progress updates during long reviews."""),
        ("""5. Explore the codebase""",
         """5. Confirm the session exposes delegation for the independent reviews in
   step 12 before proceeding. Stop if it does not. Explore the codebase"""),
        ("""`--review-loop`, send the same reviewer a follow-up after applying fixes.""",
         """`--review-loop`, resume the same reviewer with a follow-up after applying
    fixes. Use a tool that starts an idle child turn, not just a queued message."""),
    ),
    'implementer': (
        ("""When a tool whose name ends in `cg_run` is available, run every check through
it, with `wait_timeout_auto` set. A timed-out response does not stop the
command. Resume waiting on it with `cg_wait` and its run ID. The coordinator
watches these runs to tell a slow check from a stuck one. A check run through
Bash is invisible to it. Never wrap a check in `timeout` or anything else that
kills it.

""",
         """Run checks with the session's shell execution tool in the named checkout.
When a command returns a running session ID, wait for that same command with
the corresponding tool. Report session IDs and progress when asked. Do not
start a duplicate check after a timeout, or wrap checks in a timeout that
kills them. All checks must finish before your report.

"""),
        ("""Before you report, wait for every background command and Monitor you started to finish, or stop it.""",
         """Before you report, wait for every background command you started to finish, or stop it."""),
        ("""<!-- Workaround for bugs/20261005-subagent-second-report-dropped.md. Remove once that bug is fixed. -->
If the report is refused because one was already delivered, send the full report with SendMessage to `main` instead.

""",
         """Return the full report for this milestone or fix round to the coordinator.
Identify the round so a prior report cannot be mistaken for this answer.

"""),
        ("""Do not ask the user anything. The user approved the run up front.""",
         """Do not ask the user anything. The coordinator supplies the approved run scope.
That scope does not bypass command permissions or higher-priority instructions."""),
    ),
    'schedule-proposal': (
        ("""Then ask which to schedule, with AskUserQuestion in one multi-select call. Offer the first three ready candidates,
   and mark the first "(Recommended)". End with a "Do not schedule" option. Say in the question that "Other" takes any
   IDs from the list, such as a waiting candidate together with what it waits on.""",
         """Then ask which IDs to schedule. Use a supported question tool or ask in chat. Recommend the first three ready
   candidates, marking the first "(Recommended)". Include "Do not schedule" and accept any IDs from the list in text,
   such as a waiting candidate together with what it waits on."""),
        ("""Make a single AskUserQuestion call. Every question the scheduling needs goes in that one call.""",
         """Collect every scheduling question in one batch. Ask in chat or use supported question tools within their limits."""),
        ("""Four questions is the cap. In a batch, each question covers every proposal, with one option per entry.""",
         """Respect the available question tool's limits. In a batch, each question covers every proposal.
Ask in chat when the tool cannot represent the batch or multiple selections."""),
        ("""No code reads, no Agent sub-tasks for codebase exploration,""",
         """No code reads, no subagents for codebase exploration,"""),
    ),
    'bug-sweep': (
        ("""This skill is the coordinator. Subagents triage and fix. You check their work, commit it, and roll back what fails.""",
         """This skill is the coordinator. Subagents triage and fix. You check their work, commit it, and roll back what fails.

Use the session's exposed spawn and wait tools. Tool names and schemas vary between Codex surfaces. Each subagent is
an ordinary Codex subagent, and it inherits the session's model settings. If delegation is unavailable, stop before
Step 5 and explain the missing capability. Do not triage or fix in this session instead."""),
        ("""When a tool whose name ends in `bug_sweep_status` is available, it shows the run's progress to the user. Skip this
section when the tool is absent. Only you call it. A call from a subagent is denied.

- Make the first call once Step 2 has written the run list. Pass every bug on it in `bugs`, in run order, each
  `pending`. Use a short `id`, such as the file name without its date and `.md`. Each call replaces the last, so send
  the whole list every time
- Call again whenever the step, a bug's status, or the known-red count changes. Pass the step in `current.step`, and
  the bug in `current.bug` when the step is about one bug. The steps are `baseline` for Step 3 and `approving` for
  Step 4. In Step 5 they are `triaging` for items 1 to 3, `critiquing` for item 4, `fixing` for item 5, `checking` for
  item 6, and `attributing` for item 7
- Mark the bug in hand `in-progress`. When item 8 records its outcome, mark it `fixed` for a fix that landed,
  `rolled-back` for a fix left in a stash, or the outcome word it ended on: `closed`, `already-closed`,
  `needs-design`, `by-design-candidate`, `purpose-unknown`, `unreachable`, `harm-unknown`, `inconclusive`, or
  `blocked`. A `fix-candidate` ends as one of the others
- Put the commit subject, or the stash name of a rolled-back fix, in the bug's `commit`. Put a few words the user
  should see in its `note`, such as why the run stopped on it
- Pass the number of known-red tests in `known_red`
- End with step `finished` once Step 6 is done, or `stopped` when the run stops under "Stopping early"
""",
         """If `update_plan` is available, show one checklist step per bug once Step 2 has written the run list. Update it
when a bug's outcome is recorded. Mark the bug in hand in_progress. Mark a bug completed once Step 5 item 8 records its
outcome, and put that outcome in the step text: `fixed` with the commit subject, `rolled-back` with the stash name, or
the outcome word it ended on. Never mark a bug completed before its outcome is recorded. When `update_plan` is
unavailable, report these transitions in commentary. The run file remains the recovery source.
"""),
        ("""to `bug-sweep-run.md` in the session's scratchpad.""",
         """to `bug-sweep-run.md` under `$TMPDIR`."""),
        ("""The options are `Start the sweep` and `Cancel`.""",
         """The options are `Start the sweep` and `Cancel`. Wait for an explicit answer. An empty answer, preselected
default, timeout, or tool permission grant is not approval."""),
        ("""Work the list oldest first. Run one subagent at a time, in the foreground.""",
         """Work the list oldest first. Run one subagent at a time, and wait for its report before starting the next."""),
        ("""Every brief that names `bug-triage` gives the absolute path of its directory. It also says that `${CLAUDE_SKILL_DIR}` in
that file means that directory, since a subagent reads the file raw.""",
         """Every brief that names `bug-triage` gives the absolute path of its `SKILL.md`. It also says to resolve that file's
relative paths against its directory."""),
        ("""Start a fresh `general-purpose` agent with model
   `sonnet`.""",
         """Start a fresh subagent."""),
        ("""Start a second fresh `general-purpose` agent with model
   `sonnet`.""",
         """Start a second fresh
   subagent."""),
        ("""Start a `design-critic` agent.""",
         """Start a fresh subagent with the role instructions at
   `${CLAUDE_PLUGIN_ROOT}/references/agents/design-critic.md`."""),
        ("""Otherwise start a fresh `design-critic` agent for the reach check.""",
         """Otherwise start a fresh subagent for the reach check, with the role instructions at
        `${CLAUDE_PLUGIN_ROOT}/references/agents/design-critic.md`."""),
        ("""- This skill runs only when the user types `/bug-sweep`. Its frontmatter sets `disable-model-invocation: true`, so an
  autonomous run elsewhere cannot start it. Do not remove that field.""",
         """- This skill runs only when the user invokes it explicitly. Its `agents/openai.yaml` disallows implicit
  invocation, so an autonomous run elsewhere cannot start it."""),
    ),
    'bug-triage': (
        ("""Otherwise start a fresh `design-critic` agent for the reach check.""",
         """Otherwise start a fresh subagent for the reach check, with the role instructions at
     `${CLAUDE_SKILL_DIR}/../../references/agents/design-critic.md`."""),
        ("""- Step 4 asks after verification on purpose, because what to offer depends on the outcome. This is an exception to
  the ask-once flow in `skills/README.md`. Step 1 asks only for a component when `locate` finds several, and for a
  build command it cannot find. Unattended mode asks nothing.""",
         """- Step 4 asks after verification on purpose, because what to offer depends on the outcome. Step 1 asks only for a
  component when `locate` finds several, and for a build command it cannot find. Unattended mode asks nothing."""),
    ),
    'test-audit': (
        ("""Present every batch in one AskUserQuestion call, with `multiSelect`, so the user picks which to apply. Each option's
description carries the coverage given up and the time and upkeep saved. When there are more batches than fit, offer
the batches with the most value, and list the rest in the report.""",
         """Present every batch at once, and let the user name each batch to apply. Use a supported question tool within its
limits, or ask in chat and accept batch IDs in text. Each batch carries the coverage given up and the time and upkeep
saved. When there are more batches than the tool can hold, ask in chat."""),
        ("""- This skill runs only when the user types `/test-audit`. Its frontmatter sets `disable-model-invocation: true`. An
  audit needs the user's judgment, so no autonomous run, such as an approved `/work-queue` run or an autonomous
  `/proposal-reviewer` run, may start it and then pause on it. Keep that field.""",
         """- This skill runs only when the user invokes it explicitly. Its `agents/openai.yaml` disallows implicit
  invocation. An audit needs the user's judgment, so no autonomous run, such as an approved `work-queue` run, may
  start it and then pause on it."""),
    ),
    'session-report': (
        ("""with the Write tool,
   which creates the parent directory. Bash cannot write there.""",
         """using the session's
   file-editing or shell tool, creating the parent directory only with the
   required filesystem permission."""),
        ("""The ID is `CLAUDE_CODE_SESSION_ID`. Read it with
`printenv CLAUDE_CODE_SESSION_ID`. When it is empty, leave the line out.""",
         """Use the session's ID when its environment exposes one. Otherwise leave the
line out, and amend only in the other two cases below."""),
    ),
}


def apply_keyed(text, name):
    """Apply the replacements keyed to `name`. Each must match exactly once."""
    for old, new in REPLACEMENTS.get(name, ()):
        if text.count(old) != 1:
            raise ValueError(f"{name}: stale Codex adaptation for {old[:80]!r}")
        text = text.replace(old, new, 1)
    return text


def translate(text, name):
    text = apply_keyed(text, name)

    # These run after the keyed replacements and do not fail on a miss. A test pins the ones that match
    # `work-queue` and `work-on`.
    if name in ("work-queue", "work-on", "schedule-proposal", "bug-triage", "bug-sweep", "release", "risk-assessment"):
        text = text.replace("Use Explore agents", "Use read-only exploration subagents")
        text = text.replace("the built-in `Plan` agent", "a read-only exploration subagent")
        text = text.replace("`Plan` agent", "read-only exploration subagent")
        text = text.replace("AskUserQuestion", "available user-question")
        text = text.replace("multi-select question", "question accepting IDs in text")
        text = text.replace("project's `CLAUDE.md`", "project's `AGENTS.md` and applicable `CLAUDE.md`")
    if name == "adr-impact":
        text = text.replace("project's `CLAUDE.md`", "project's `AGENTS.md` and applicable `CLAUDE.md`")
    if name == "proposal-reviewer":
        for role in ("adr-impact", "design-critic", "citation-verifier", "reviewer"):
            text = text.replace(f" (`coding-standards:{role}` under the plugin)", "")
        text = text.replace("Agent sub-task", "Codex subagent task")
        text = text.replace("WebSearch/WebFetch", "the available web search and page-reading tools")
        text = text.replace("AskUserQuestion", "available user-question")
        text = text.replace("multiSelect", "multiple-selection")
    return text
