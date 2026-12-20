# Long Waits

Never fire and forget. Work you start is yours to watch until it ends. That covers a command, a test suite, a CI run, a
subagent, and a background watcher. Any of them can hang, die, or block on something without telling you.

A long wait is one that may last more than 10 minutes, or whose length you do not know.

## Before the Wait

- Arm an independent wake-up before any long wait. Use a recurring timer, such as `CronCreate`, about every 20 minutes
- Never count on a tool's own timeout or completion notice as the only wake-up. A timeout can fail to fire, and a
  notice can be lost
- Let no wait go unchecked for more than 30 minutes. A skill or a project may set a shorter interval. Never stretch it
  because the work is slow
- Choose an interval that leaves room for a late timer. A recurring `CronCreate` job can fire up to half its period late
- A timer may fire only while the session is idle. Keep every blocking call under 30 minutes too
- Never end a turn on a detached run that sends no completion notice, such as `cg_run` with `wait=false`, unless a timer
  is armed
- When no timer tool exists, wait in blocking calls of under 30 minutes, and check between them

Arming a timer is not polling. Do not hold the turn open with `sleep` loops or repeated status calls. Arm the timer,
then do other work or end the turn.

## At Each Check

Look for progress, not for life. A process that is still running may still be hung.

- Compare real state with the last check. Output grew, the newest test name changed, or a CI job moved to its next step
- Check that the watcher itself is alive. Restart it when it is gone
- Look for a block: a permission prompt, a question, a lock, a port, or a full disk. A subagent's permission prompt can
  be silent to the session that started it
- Compare the elapsed time with earlier runs when there is a history, such as `cg_stats`
- No progress across two checks in a row is a suspected hang. Investigate it then. Do not wait for a third
- Work that is known to run silently needs another signal, such as CPU time or its usual duration

## When It Is Stuck

- Find what it waits on before acting. Read its output, and inspect the process or the agent's transcript
- Clear the block when you can. Tell the user at once when only they can clear it
- Stop only work that you started, and only with evidence that it is stuck. Restarting a slow suite costs more than
  waiting for it
- A hung test is a failing test. Follow "Test Failures" in `rules/work-discipline.md`

## After the Wait

Delete the timer once the work ends or you stop watching it. Name any timer still armed in your report.

A skill with its own waiting procedure, such as `/work-queue` or `merge-fix-loop`, says how to check its own work. This
rule covers what it leaves out.
