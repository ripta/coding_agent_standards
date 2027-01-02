# Baseline Profile

Minimal standards applied to all projects.

@../rules/precedence.md
@../rules/decision-making.md
@../rules/work-discipline.md
@../rules/found-bugs.md
@../rules/response-style.md
@../rules/git-workflow.md
@../rules/commit-style.md
@../rules/pr-style.md
@../rules/sentence-structure.md
@../rules/writing-voice.md
@../rules/shell-discipline.md
@../rules/long-waits.md
@../rules/task-progress.md
@../rules/guardian-requests.md
@../rules/research-limits.md
@../rules/disclosure.md
@../rules/memory.md
@../practices/code-review.md
@../practices/testing.md

## On Demand

Most sessions never touch these, so they stay out of startup context. The plugin's `standards-on-demand.py` hook names a
doc the first time a session reads or changes a file, or calls a tool, that matches it. Some docs match no file or tool,
so the hook never names them. Read each doc before the work its entry names, even when no hook names it.

- `~/.claude/coding-standards-current/project-management/glossary.md` before working on proposals, ADRs, or the queue
- `~/.claude/coding-standards-current/project-management/proposals.md` before working on proposals, ADRs, or the queue
- `~/.claude/coding-standards-current/project-management/plans.md` before working on proposals, ADRs, or the queue
- `~/.claude/coding-standards-current/project-management/tracking.md` before working on proposals, ADRs, or the queue
- `~/.claude/coding-standards-current/project-management/design.md` before working on proposals, ADRs, or the queue
- `~/.claude/coding-standards-current/practices/makefile.md` before working on a Makefile
- `~/.claude/coding-standards-current/practices/check-scope.md` before choosing which tests a change runs
- `~/.claude/coding-standards-current/practices/agent-branches.md` before naming or deleting a branch, or dropping snips
- `~/.claude/coding-standards-current/practices/memory-sweep-rules.md` before sweeping or promoting memories
- `~/.claude/coding-standards-current/practices/published-artifacts.md` before publishing an image or package
- `~/.claude/coding-standards-current/practices/github-actions.md` before working on a GitHub Actions workflow
- `~/.claude/coding-standards-current/practices/media-generation.md` before generating media with a paid service
