---
description: Interview the user on the project's threat model, after researching it, and write threat-model.md
argument-hint: "[path in the component]"
---

Fill this project's threat model file. Research every topic first, then confirm each finding with the user. The file
holds only what the user confirmed.

Read "Threat Model" in `${CLAUDE_PLUGIN_ROOT}/project-management/tracking.md` now. It defines the file, its two lists,
the topics, and who may write a line. This command restates none of it.

## Step 1: Locate, without asking

1. Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proposals.py locate`. Pass `--start $ARGUMENTS` when the user named a
   path. When it lists several candidates, ask which component, with AskUserQuestion, and run it again with `--start`.
2. Read the file at `threat_model` when there is one. A topic that its `## Stated` list already covers needs no
   question, unless Step 2 finds evidence against the line.
3. When there is no file, it goes beside the proposals directory. When the project has no proposals directory, add
   that question to the first round in Step 3.
4. Read whether the project's rules allow commits on the user's behalf.

## Step 2: Research every topic, without asking

Do not come to the user empty-handed. Work through each topic in "Topics", and look for what already answers it. This
step only reads.

- **Code:** sign-in and session handling, role and permission checks, the routes that need no session, request and
  error logging, delete handlers, upload and fetch paths, link signing, and calls to outside services
- **Deployment:** config files, deploy manifests, and build files that show who reaches the service, the logs, and the
  data stores
- **Docs:** the README, the docs directory, the project's `CLAUDE.md` or `AGENTS.md`, and any security or privacy note
- **Specs:** ADRs, each proposal's Motivation, Risks, and Decision Log, and each bug file's `Harm:` and `Resolution:`
  lines. A closed bug often holds an answer the user already gave
- **Memory:** this project's memory directory, when the session has one

Leave secrets files unread. A finding from memory or from another repo follows
`${CLAUDE_PLUGIN_ROOT}/rules/disclosure.md` before it goes into a file with a wider audience.

Give each topic one of these results:

- **Found:** one sentence that answers the topic, with its source by file and line. Note anything the sources leave
  open, and any two sources that disagree
- **Nothing found:** where you searched
- **Does not apply:** the project lacks the feature, with the evidence, such as no route that issues a link

A finding is a draft. Your reading of the code is not the user's statement, and the code may not do what the user
intends.

## Step 3: Confirm with the user

Show every topic's result in your reply first, as a table of topic, finding, and source. Then ask.

Ask in rounds of AskUserQuestion, with up to four topics a round, one question a topic. Take the six needed topics
first. Run the rounds without pausing between them. Ask nothing about a topic that does not apply, or that the file
already covers with no evidence against it.

Each question quotes the finding and its source, so the user can check it. Its options are:

- **The finding as written.** List it first and mark it when the source states it directly.
- **One or two variants** that the open points allow, such as the same rule with an exception for operators. When two
  sources disagree, give one option for each.
- **Leave it unstated.**

For a topic with nothing found, offer the answers that fit the project's shape, and mark the one the nearest evidence
supports. Say in the question that nothing was found, and where you looked.

The user may answer in their own words. Their words win over the finding. When an answer raises a point that another
topic depends on, ask that topic after it, in a later round.

## Step 4: Write the file

Write the file in the format the section gives.

- A confirmed answer goes under `## Stated`, with today's date. Use the user's wording where they gave any.
- A topic the user left unstated goes under `## Not Stated`, with today's date, and names this interview as what asked.
- A topic that does not apply gets no line.
- Replace an existing line that the user changed. Keep every other line as it is.
- Never write a finding the user did not confirm.

## Step 5: Check the code against the answers

A confirmed statement can disagree with what Step 2 found the code does. That is now a bug with a sourced harm. Handle
each one by `${CLAUDE_PLUGIN_ROOT}/rules/found-bugs.md`. Do not fix one inside this command unless that rule says to.

## Step 6: Commit and report

When the project's rules allow commits, commit the file by path, in the repo that owns it. Otherwise say it is
uncommitted.

Report each line written, each topic left unstated, each topic that does not apply, and each bug found or filed.
