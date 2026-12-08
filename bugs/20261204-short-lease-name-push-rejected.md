# A force-with-lease push with a short branch name was rejected though the lease matched

**Status:** open

**Triaged:** 2026-12-08 (not reproducible on git 2.56.0 locally; see investigation notes)

**Validation:** not confirmed. The short-name push succeeded in a local repro on git 2.50.1, with a local branch of the
same name. The report came from git 2.56.0, and its stderr kept only the last line, so the rejection reason is unknown.

## Observed

A rebased agent-owned branch was pushed by hand to a fork over SSH, with the command `rules/git-workflow.md` "Branches
the Agent Owns" gives:

```sh
git push -q --force-with-lease=agent/<a>/<b>:<sha> origin refs/heads/agent/<a>/<b>:refs/heads/agent/<a>/<b>
```

It failed with `error: failed to push some refs`, for two branches in the same loop. `git ls-remote origin` then showed
each remote head equal to its lease SHA, a full 40-hex SHA taken before the rebase. The same command with
`--force-with-lease=refs/heads/agent/<a>/<b>:<sha>` succeeded for both, with no fetch or push in between. The checkout
also held a local branch of the same name, and an `upstream` remote.

## Repro

Not reproduced. On git 2.50.1:

1. Create a bare remote, push a commit to `refs/heads/agent/x/y`, and note its SHA
2. Amend the commit, and check out a local branch `agent/x/y` at the new commit
3. Run `git push --force-with-lease=agent/x/y:<old sha> origin refs/heads/agent/x/y:refs/heads/agent/x/y`

Expected per the report: rejected. Actual: a forced update. Git matches the lease's short name against the remote ref
the same way it matches the full name.

The next attempt needs git 2.56.0 and the push's full stderr, in particular the bracketed reason, such as
`(stale info)` or `(remote rejected)`. Check `push.useForceIfIncludes` and any pre-push hook too.

## Investigation Notes

2026-12-08, on git 2.56.0 (Homebrew), the version the report came from. Every run used local scratch repos, a bare
remote at a path URL, a local branch `agent/x/y`, and an `upstream` remote. The lease was the pre-amend SHA, equal to
the remote head. Each push used the short lease name and the full destination refspec.

- Plain push, after a fetch: forced update, rc 0.
- With `push.useForceIfIncludes=true`: forced update, rc 0.
- With `-q`, no fetch, so no remote-tracking ref: rc 0.
- With `-q`, `push.default=upstream`, and the local branch tracking `upstream/main`: rc 0.

None reproduced the rejection. The two untested differences are the SSH transport, and a hosting-side hook or ruleset
that rejects the update. A hook rejection would show as `(remote rejected)` and would not depend on the lease spelling,
which fits poorly with the full-ref retry succeeding. Capture the push's full stderr on the next occurrence.

When it reproduces, write the full ref in the lease, `--force-with-lease=refs/heads/<branch>:<sha>`. That covers
`rules/git-workflow.md`, `skills/merge-fix-loop/SKILL.md` in two places, and `land_batch.py open`. The full ref is never
ambiguous, so the change costs nothing on versions where the short name works.

## Workarounds

Retry the push with the full ref in the lease.
