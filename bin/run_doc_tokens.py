"""The Claude-only tokens both builds reject.

Both builds copy `project-management/runs.md` without translating it, so both scan it with this one
list. The Codex build scans the items it translates with it too. The OpenCode build scans its items with
its own `TOKENS`, since its commands keep names this list holds, such as `$ARGUMENTS` and the status
tools. This list holds every pattern of that one.
"""

PATTERNS = (
    r"CLAUDE_[A-Z_]+",
    r"\$ARGUMENTS",
    r"EnterPlanMode",
    r"ExitPlanMode",
    r"SendMessage",
    r"TaskStop",
    r"[Pp]lan mode",
    r"plan-mode",
    r"AskUserQuestion",
    r"Agent tool",
    r"Agent sub-tasks?",
    r"WebSearch",
    r"WebFetch",
    r"`Explore`",
    r"coding-standards:",
    r"disable-model-invocation",
    r"scratchpad",
    r"\.claude/worktrees",
    r"Bash sandbox",
    r"Bash with the sandbox disabled",
    r"watcher or Monitor",
    r"! gcloud",
    r"/land-branch ",
    r"/merge-fix-loop ",
    r"general-purpose",
    r"`Plan` agent",
    r"<output-file>",
    r"agent_liveness",
    r"agent_liveness\.py",
    r"Skill tool",
    r"\bstatus tool\b",
    r"\b(?:work_queue|bug_sweep|land_branch|task)_status\b",
)
