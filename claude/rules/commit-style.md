# Commit Style

## Precedence

Repository standards come first. Determine the format in this order, and stop at
the first one that answers:

1. An explicit standards document in the repository -- `CONTRIBUTING.md`, a
   commit convention doc, or the project's own `CLAUDE.md`
2. The repository's history, when no such document exists. Read
   `git log --format='%s'` and match the observed subject style
3. "Defaults" below, only when the repository has no convention

History is a repository standard. Read it before every commit session:

- Run `git log --format='%s' -50` on the branch's upstream, such as `origin/main`.
  Always keep the limit, since some repos hold millions of commits. Do not filter
  by path, which can show too few commits to judge
- Leave out unpushed commits. Another session may have written them in a style
  the repo does not use. The pushed history wins

The Subject, Body, and Forbidden Openers sections hold whatever the format. Only
an explicit standards document overrides them.

## Defaults

- Format: `scope: description` (e.g., `auth: handle expired tokens`)
- Wrap body lines at 72 characters. A line that cannot break may run longer,
  such as a URL, a code snippet, or quoted output
- Use imperative mood: "add feature" not "added feature"

## Subject

- Name the actual change, unlike "Tidy the results after review"
- Keep it to 72 characters at most, even when the history runs longer

## Body

- Default to no body. Add one only for a reason or a consequence the subject and
  diff do not show
- Write one to three sentences, about 50 words. Go longer only for a migration,
  a compatibility break, or a risk that is not obvious
- Open with what the change does or enables. Old behavior gets at most one
  clause, after that, and only when the reason is unclear without it
- Leave out lists of behaviors, test runs, check scope, review history, and side
  fixes. An unrelated side fix gets its own commit
- Name the command, flag, or symbol a reader would search for, not incidental
  internals
- Do not reference proposal or milestone IDs, or phase numbers from older
  projects

## Forbidden Openers

Never open a subject line or a body by narrating the world before the change, in
past or present tense. Forbidden: "Previously, ...", "X was Y", "X can't /
couldn't do Y", "Operators had to ...", "The system required ...".

## Examples

Not "Preflight said gcloud was ok for a login whose ...", but:

```text
Force a credential refresh before preflight calls gcloud ok

Catch an expired refresh token before the run starts. `gcloud auth
list` never checks credentials, and other commands can pass on a
cached access token for up to an hour.
```

From zaz, cut from 135 words:

```text
zaz-daemon: stop a running task on a manual restart, and rerun it

Make a restart take effect at once during a hung or stale run. The
stopped run records no outcome and notifies nobody. Restarts from
file changes and dependencies still queue.
```
