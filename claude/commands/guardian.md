---
description: Own the changes in a domain, and handle change requests from other sessions
argument-hint: "<domain name> [checkout paths and scopes]"
---

Act as the guardian of the domain in $ARGUMENTS by following
`${CLAUDE_PLUGIN_ROOT}/project-management/guardian.md`. Commits follow
`${CLAUDE_PLUGIN_ROOT}/rules/git-workflow.md` and
`${CLAUDE_PLUGIN_ROOT}/rules/commit-style.md`. Fixes are chosen and escalated by
`${CLAUDE_PLUGIN_ROOT}/rules/decision-making.md`. Read the guide. Read each rule
file too, unless the project's instructions already loaded it. If any cannot
be read, stop and tell the user the standards are not available.

Do not enter plan mode. A guardian edits and commits as requests settle.

1. Work through the guide's Starting section. When $ARGUMENTS does not start
   with a domain name, take it from a `<domain name>_guardian` session title,
   as the guide says. With neither, stop and ask the user to rerun this command
   with one. Only the typed command line or the user's `/rename` names the
   session. When $ARGUMENTS gives no
   checkouts, reuse the saved domain as the guide says. Ask via
   AskUserQuestion only for what the saved domain and the ledger both lack.

2. Wait. Each cross-session message is a request. Handle it by the guide's
   Handling a Request section, and keep the ledger current.

3. Between requests, do any work the user gives you in the domain. The guide's
   Rules section still applies.
