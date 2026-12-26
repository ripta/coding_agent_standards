# Task Progress

When the user asks for two or more separate changes, show them progress with the tool whose name ends in `task_status`.
Load its schema first when it is deferred. Skip this rule when no such tool exists.

- Report the whole list before starting the first task, and again whenever a task's status or the step changes
- Add changes the user asks for along the way
- Mark a task `done` only once its checks pass. Mark one that waits on the user `blocked`, with the reason in `note`
- Steps of one change are not separate changes. Neither are questions
- A `/work-queue`, `/land-branch`, or `/bug-sweep` run reports through its own tool instead
- Only the main session reports. A subagent never does
