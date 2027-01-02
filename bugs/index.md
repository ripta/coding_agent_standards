# Bugs

Bugs this repo works around, most often in Claude Code itself. Each file is named `YYYYMMDD-short-name.md`, where the
date is when the bug was first observed. Each file carries a `**Status:**` line (`open`, `fixed`, or
`not-reproducible`), a repro, and the workarounds to keep or remove once it is fixed. `/bug-triage` re-verifies the
oldest open one.

| Bug | Status | Summary |
|---|---|---|
| [20261005-subagent-second-report-dropped](20261005-subagent-second-report-dropped.md) | open | A subagent's second report is refused after a follow-up joins a run kept open by background work |
| [20261027-fmt-hook-formats-wrong-repo](20261027-fmt-hook-formats-wrong-repo.md) | fixed | The format hook runs `make fmt` over the session's whole repo, whichever file was edited |
| [20261027-rumdl-fix-rewrites-unflagged-text](20261027-rumdl-fix-rewrites-unflagged-text.md) | fixed | rumdl's fix mode rewrites fenced markdown examples, and joins lines on a false MD038 |
| [20261115-skills-assume-origin-is-the-base-repo](20261115-skills-assume-origin-is-the-base-repo.md) | fixed | Four skills take the base repo from `origin`, which is the fork in a fork checkout |
| [20261115-work-queue-band-test-missing-iscollapsed](20261115-work-queue-band-test-missing-iscollapsed.md) | fixed | The work-queue progress band test fails, because `AbovePrompt` now requires `isCollapsed` |
| [20261116-work-queue-band-test-needs-newer-harness](20261116-work-queue-band-test-needs-newer-harness.md) | fixed | The work-queue band test fails on a harness older than the one its fixtures were fixed for |
| [20261121-preflight-may-read-unreadable-protection-as-none](20261121-preflight-may-read-unreadable-protection-as-none.md) | fixed | `pr_watch.py preflight` reports a non-admin's unreadable classic protection as no protection |
| [20261122-find-base-remote-takes-a-lone-fork-remote](20261122-find-base-remote-takes-a-lone-fork-remote.md) | fixed | `find_base_remote` returns a lone fork remote as the base repo, so tracker-sync reads the fork |
| [20261129-codex-bundle-docs-name-unshipped-tools](20261129-codex-bundle-docs-name-unshipped-tools.md) | fixed | The Codex bundle's guardian and wiki docs name scripts the bundle does not ship |
| [20261129-codex-bundle-lacks-ci-metrics](20261129-codex-bundle-lacks-ci-metrics.md) | fixed | The Codex bundle ships no `ci_metrics.py`, which its `practices/testing.md` tells a run to call |
| [20261129-codex-work-queue-integration-names-status-tool](20261129-codex-work-queue-integration-names-status-tool.md) | fixed | Codex's `/work-queue` integration step still names the Claude status tool |
| [20261129-memory-sweep-flags-migrated-memories](20261129-memory-sweep-flags-migrated-memories.md) | fixed | `memory.py sweep` flags every memory that legacy triage migrated as "no instances" |
| [20261129-opencode-work-queue-keeps-claude-liveness](20261129-opencode-work-queue-keeps-claude-liveness.md) | fixed | OpenCode's `/work-queue` keeps the Claude agent-liveness procedure, and its leftovers grep misses it |
| [20261129-opencode-work-queue-reads-raw-claude-skills](20261129-opencode-work-queue-reads-raw-claude-skills.md) | fixed | OpenCode's `/work-queue` reads the raw Claude skills instead of their OpenCode builds |
| [20261130-memory-sweep-ignores-hub-links](20261130-memory-sweep-ignores-hub-links.md) | fixed | `memory.py sweep` reports a memory linked from a hub file as having no index line |
| [20261204-short-lease-name-push-rejected](20261204-short-lease-name-push-rejected.md) | open | A force-with-lease push with a short branch name was rejected though the lease matched; not confirmed |
| [20261207-compaction-drops-mid-run-user-message](20261207-compaction-drops-mid-run-user-message.md) | open | A context compaction drops a user message sent mid-run, so `/work-queue` keeps doing what the user questioned |
| [20261208-opencode-build-fails-when-out-path-says-scratchpad](20261208-opencode-build-fails-when-out-path-says-scratchpad.md) | fixed | The OpenCode build fails when its output path contains "scratchpad" |
| [20261208-opencode-land-branch-reads-raw-pr-description](20261208-opencode-land-branch-reads-raw-pr-description.md) | fixed | OpenCode's `land-branch` reads the raw Claude `pr-description.md` instead of its OpenCode build |
| [20261214-statusline-killed-refresh-leaves-files](20261214-statusline-killed-refresh-leaves-files.md) | open | A killed statusline refresh leaves its temp files and lock behind for good |
| [20261219-statusline-keychain-tests-fail-under-load](20261219-statusline-keychain-tests-fail-under-load.md) | open | Statusline tests that read the keychain stub fail when the machine is busy |
| [20261219-exit-plan-mode-accepts-missing-plan](20261219-exit-plan-mode-accepts-missing-plan.md) | open | `ExitPlanMode` asks the user to approve a plan whose write failed |
| [20261220-private-terms-file-name-tests-fail-under-load](20261220-private-terms-file-name-tests-fail-under-load.md) | open | Private-terms file-name tests report an unknown visibility when the machine is busy; not confirmed |
| [20261220-architecture-workflow-cleanup-hits-rm-hook](20261220-architecture-workflow-cleanup-hits-rm-hook.md) | open | architecture-exploration's workflow mode can misreport whether assembly finished; not confirmed |
| [20261221-memory-sweep-log-omits-expired-and-promoted](20261221-memory-sweep-log-omits-expired-and-promoted.md) | fixed | The sweep log never records which memories a sweep expired or promoted |
| [20261222-built-commands-keep-claude-only-wording](20261222-built-commands-keep-claude-only-wording.md) | open | The built `work-on` and `work-queue` keep Claude-only wording, and Codex `work-on` names an unbuilt command |
| [20261222-codex-copied-docs-name-unshipped-files](20261222-codex-copied-docs-name-unshipped-files.md) | open | Docs the Codex bundle copies raw name files the bundle does not ship |
| [20261224-codex-runtime-test-fails-when-codex-hangs](20261224-codex-runtime-test-fails-when-codex-hangs.md) | open | The Codex runtime-discovery test fails with a timeout when the installed `codex` CLI hangs |
| [20270101-session-end-budget-test-fails-under-load](20270101-session-end-budget-test-fails-under-load.md) | open | The session-end hook's budget test fails when Python starts slowly, as on a busy machine |
| [20270101-statusline-backfill-test-fails-across-an-hour](20270101-statusline-backfill-test-fails-across-an-hour.md) | open | A statusline backfill test fails when the hour changes while it runs |
| [20270101-opencode-lists-the-skills-readme-as-a-skill](20270101-opencode-lists-the-skills-readme-as-a-skill.md) | open | OpenCode lists the built `skills/README.md` as a skill named `README` |
| [20270101-memory-rules-disagree-on-who-deletes](20270101-memory-rules-disagree-on-who-deletes.md) | open | One memory rule lets only `/memory-sweep` delete a memory, and another has a requested promotion delete it |
