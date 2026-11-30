# `pr_watch.py preflight` reports a non-admin's unreadable classic protection as no protection

**Status:** fixed 2026-11-29

**Fixed:** 2026-11-29. `read_protection` in `claude/scripts/pr_watch.py` now reads `GET branches/{base}` when
`/protection` answers 404. A protected branch's required checks then reach `preflight` and `dependabot_sweep` for a
non-admin. The branch endpoint has no `strict` flag, so that read also records `protection_unreadable`, and
`strict_up_to_date` becomes null instead of false. A branch whose body shows no protection is still none. A failed
branch read is unreadable. Regression tests are in `claude/scripts/test_pr_watch.py`.

**Confirmed:** 2026-11-29. As a READ-only user, `python3 claude/scripts/pr_watch.py --repo cli/cli preflight
--read-only` reported `required_checks: []` and `protection_unreadable: []`. `gh api repos/cli/cli/branches/trunk` shows
3 required contexts. After the fix it reports all 3.

## Observed

For a user without admin rights on the base repo, `preflight` reports no classic protection and an empty
`protection_unreadable` list. Callers then treat the base as having no required checks from classic protection.
`merge-fix-loop` and `land-branch` would wait on the wrong set of checks.

## Cause

`read_protection` in `claude/scripts/pr_watch.py`, called by `preflight` with the `/protection` source, reads
`repos/{slug}/branches/{base}/protection`. A 404 or `Not Found` error
counts as "no classic protection", and any other error is recorded as unreadable. GitHub answers a signed-in
non-admin with 404 rather than 403, so "not readable" and "not protected" become the same answer.

`dependabot_sweep.base_protection` reads the same source through `read_protection`, so it shares the 404 test.
`read_protection` can already read the branch endpoint instead, where a 404 counts as unreadable.

## Repro

1. As a user with write but not admin rights, pick a repo whose default branch has classic protection with required
   status checks.
2. Run `gh api repos/<owner>/<repo>/branches/<base>/protection`, and note the status code.
3. Run `python3 claude/scripts/pr_watch.py preflight --repo <owner>/<repo>`.

Expected: `protection` holds the required checks, or `protection_unreadable` names branch protection. Actual: step 2
returns 404, and `protection` lacks the classic required checks with nothing marked unreadable.

## Fix

`GET repos/{slug}/branches/{base}` returns `protection.required_status_checks` without admin rights. Reading the
required checks from it would remove the dependence on `/protection` for that field. Design call: whether `preflight`
switches to the branch endpoint for required checks, or keeps `/protection` and also reads the branch endpoint to tell
"none" from "hidden".
