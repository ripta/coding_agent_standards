---
name: persona-panel
description: |
  Show each of several hats the variants of a design, one hat and one variant per agent, blinded to which variant is the treatment, then report what each hat did and where the hats disagree. Only the user's `/persona-panel` command starts it. It is not for a single design with no alternative, a code review, or one persona's opinion.
argument-hint: "<the variants, the hats, and the questions>"
disable-model-invocation: true
allowed-tools: Agent, AskUserQuestion, Bash, Read, Write
---

# Persona panel

This skill runs a panel of hats. A hat is a composition of lenses, such as a role and a situation. Each hat sees
one variant of a design and answers questions about what it would do. The hats never see which variant is the
treatment, and never see each other's answers.

The skill is a coordinator. The `coding-standards:persona` agent answers. The script `panel.py` in this skill's
directory holds every mechanical check, so the checks do not drift between runs.

Run this skill from the main session only. It starts agents, and a subagent cannot. Never call the persona agent
from another skill.

## Rules

- No brief names the treatment. Each agent sees one variant across all cases, under neutral labels.
- Pass each brief to its agent verbatim. Add no text to it.
- Keep all run state in the session's scratchpad directory, never in the repo. A file in the repo shows up in every
  hat's git status block. When no scratchpad exists, use `$TMPDIR`.
- Read lenses only through `${CLAUDE_PLUGIN_ROOT}/personas/`. The lens format is in
  `${CLAUDE_PLUGIN_ROOT}/personas/README.md`. `panel.py plan` reads the lens files and inlines them. The agent has
  no tool to read a file.
- Compare only after every agent has finished.
- The comparison is written unblinded, and the report says so. Every report carries the false-validation note.
- A run with fewer than two variants is out of scope. `panel.py plan` refuses it with the reason.

## Step 1: Detect without asking

1. Run `python3 "${CLAUDE_SKILL_DIR}/panel.py" version`. When it refuses, stop and show its message.
2. From the request, collect the hats as lens lists, the variants and their cases, the caller's questions, and the
   mode. The mode is `panel`, which starts one agent per hat and variant. The other mode is `control`, which starts
   one agent per variant, with every hat's lenses in one brief. Use `control` only when the request asks for it.
3. Read an artifact as text. A binary or oversize artifact is refused by the script, with its reason.

## Step 2: Vet the questions

The brief asks three sets of questions in order. A fixed core of behavior questions comes first. The situation
lens adds its own. The caller's come last. Every question asks what the hat would do, not what it thinks.

- Restate an opinion question as a behavior question, such as "What would you do after reading this alert?"
- A question about one variant that names its content needs a neutral form. Suggest one, such as "Did anything
  confuse you, or pull your attention from the incident?"
- A question that compares variants cannot be answered by one hat. Mark it `"comparative": true` in the spec. It
  stays out of every brief, and the comparison answers it.

`panel.py plan` tests each question against the difference between the variants, word by word. It misses a
paraphrase of the treatment. Read every question yourself for a hint of the treatment before you accept it.

## Step 3: Plan, and ask once

Write the spec as JSON in the scratchpad. The spec's format is at the top of `panel.py`. Then run
`python3 "${CLAUDE_SKILL_DIR}/panel.py" plan SPEC --run-dir RUN_DIR`, with SPEC and RUN_DIR as scratchpad paths.

It resolves every lens before it writes any brief. A missing lens stops the run there, and nothing improvises a
hat. It refuses an artifact that names the treatment and a run directory inside a git work tree. A refusal writes
nothing, so running it again is safe.

When it refuses questions, it lists every one in a single refusal. Write a restatement for each. Ask them all in one
AskUserQuestion call. Run `plan` again only once the caller accepts each. A silent rewrite would change the
caller's question without the caller seeing it.

When `plan` succeeds, a lens may still hold a word that also names variant content. The report carries that as a
caveat. Read the caveat when you write the summary.

## Step 5: Run the canary

1. Run `python3 "${CLAUDE_SKILL_DIR}/panel.py" canary-brief`.
2. Start one `coding-standards:persona` agent with that output as its whole prompt.
3. Write its reply to a file in the scratchpad, then run
   `python3 "${CLAUDE_SKILL_DIR}/panel.py" canary REPLY --run-dir RUN_DIR`.
4. When the canary fails, stop and show why. A tool beyond the harness's own, or any instruction block that is not a
   managed policy file, means the hats would hold more than the design allows. Keep a managed policy caveat. The
   report carries it.

## Step 6: Start the agents

Start one `coding-standards:persona` agent for each brief file, all at once. Read the brief file and pass its text
as the prompt. Add nothing. Write each reply, unchanged, to the file named `reply-NN.md` that matches `brief-NN.md`
in the run directory.

## Step 7: Check for leaks

Run `python3 "${CLAUDE_SKILL_DIR}/panel.py" leaks RUN_DIR`. Each hat quotes its git status and environment blocks.
The script tests those quotes against the difference between the variants. The report lists every leak by hat and
variant.

## Step 8: Write and present the report

1. Write `summary.md`, `comparison.md`, and `disagreement.md` in the run directory.
   - The summary says what each hat did.
   - The comparison answers each comparative question from the quoted answers.
   - The disagreement file is a table of where the hats differ.
2. Run `python3 "${CLAUDE_SKILL_DIR}/panel.py" report RUN_DIR`. The script writes the caveats, the side-by-side
   quotes by real variant, and each hat's full answers.
3. Present the report. A hat that did not finish is named in it, and the summary header says the panel is partial.

The agent count and run time go to stderr from `report`. Never write them into the report, and never show them
beside it. They differ by arm and would name the arm. Keep them for the record, and give them to the user only
after the user has judged the report.
