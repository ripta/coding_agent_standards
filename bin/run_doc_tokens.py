"""Claude-only tokens the run doc must not hold.

Both builds copy `project-management/runs.md` without translating it, so both scan it with this one
list. It holds every pattern of each build's own list, which each build still applies to the items it
translates.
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
    r"Agent sub-tasks",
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
    r"\b(?:work_queue|bug_sweep|land_branch)_status\b",
)
