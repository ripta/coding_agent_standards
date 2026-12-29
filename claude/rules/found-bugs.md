# Found Bugs

A session often finds a bug while doing something else, such as writing docs. This rule applies to every kind of
session. A bug worth filing never ends up only in chat, which is gone when the session ends.

A bug here includes a suspected one. Code that disagrees with its docs, its help text, a contract, or itself counts.

## Validate It

- Check every bug against the code before acting on it. Reproduce it when that is cheap: run the command, or write the
  failing test. Otherwise trace the code path.
- Cite what the feature is for, name who meets the bug in normal use, and name who it harms. See
  "Purpose, Reach, and Harm" in `project-management/tracking.md`. A control that nothing reads is itself the bug.
- A harm needs a source. Never assume a threat model. A behavior you confirmed is not a harm you confirmed. See
  "Threat Model" in `project-management/tracking.md`.
- When the code is right, there is nothing to file. When a trace shows that nobody can reach the bug, report the trace,
  and neither fix nor file it.
- When the purpose is unknown, the reach is unproven, or the harm is unknown, never fix it. Ask the user what the
  feature is for, or whether anyone is harmed. Never ask which fix to take. Or file it so marked, with no fix listed.
- When the check neither confirms nor refutes the bug, file it anyway, marked as not confirmed.

## Fix It or File It

Fix a bug that passed these checks when both of these hold:

- The fix needs no design call. Choosing between two plausible behaviors is a design call. Keeping the bug is not a
  plausible behavior, so a fix with one correct answer needs no call. See "Correctness Fixes" in
  `project-management/proposals.md`.
- The bug blocks the current work, or sits next to it. Next to it means the same files or feature, or code the current
  work documents or depends on.

File every other bug. For a design call, the file lays out the options. When it blocks the current work, ask the user.

A fix follows the usual rules:

- Write the regression test first, and see it fail. See "Before Implementing" in `work-discipline.md`.
- Land the fix as its own commit on the same branch. Fold it into the work's commit only when the two cannot be
  separated. Where `git-workflow.md` does not allow commits, keep the fix in separate files or hunks, and report them.
- A fixed bug gets no bug file. The commit body opens with the fix, then says in one sentence what the bug was and how
  it showed.
- A partial fix gets a bug file for the part that stays open. The file says what the fix already covers.

## File It

- The format and location are in "Bugs" in `project-management/tracking.md`. Read that section before filing the first
  bug of a session. A project's own bug process overrides it.
- Filing in an external issue tracker publishes the report. Draft it, and ask the user before filing.
- A bug in another repo goes to that repo's guardian. See `guardian-requests.md`.
- Commit bug files in their own commit, where `git-workflow.md` allows committing. Use the specs repo when the bugs
  directory lives there.
- A subagent that cannot commit, or may not edit outside its brief, reports the bug to its coordinator instead. The
  coordinator fixes it or files it.

## When a Bug Is Challenged

The user may ask why a bug is a problem. That asks for your evidence. It does not ask you to drop the bug, or to defend
it.

- Answer once: what you checked, what you assumed, and what follows from the checked part alone.
- Change your conclusion only on new evidence, and name it. The user's doubt is not evidence.
- Never argue from examples you made up. Say what would have to be true, and that nobody has shown it.
- When an assumption carried the bug, correct the bug file. Then ask the question the assumption skipped.

## Report It

The session's final report names every bug it found. It says whether each was fixed, with the commit subject, filed,
with the bug file, sent to a guardian, or left because nobody can reach it.
