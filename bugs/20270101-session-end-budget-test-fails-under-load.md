# The session-end budget test fails when Python starts slowly

**Status:** open

**Validation:** the mechanism is confirmed by a delayed `python3`. That machine load slowed the observed run is likely,
but not measured.

**Purpose:** the test proves that the hook returns within SessionEnd's budget while another process holds the effort's
lock, per the docstring of `claude/hooks/test_coordination_session_end.py`.

**Reach:** anyone who runs `make ci` on a busy machine.

**Harm:** a run that changed nothing in this area fails, and its author loses a `make ci` run to the rerun. The failure
also says nothing about the lock, which is what the test is for.

## Observed

`make ci` failed once on 2027-01-01, in the default Python run.
`test_the_hook_returns_within_the_budget_while_the_lock_is_held` measured 1.86 seconds against its limit of 1.5. The
change under test touched no hook or script. The same test passed in three other `make ci` runs that hour, and in a
rerun of the same commit. Alone, it takes 0.36 seconds.

## Cause

The test compares the hook's whole wall-clock time with `BUDGET`. That time includes starting `bash`, `jq`, and
`python3`. A slow start fails the test even when the hook never waits on the lock.

`20261219-statusline-keychain-tests-fail-under-load` and `20261220-private-terms-file-name-tests-fail-under-load` have
the same shape.

## Repro

1. Write a `python3` stub that runs `sleep 1.6`, then `exec /usr/bin/python3 "$@"`. Put its directory first on `PATH`.
2. Run `pytest -q claude/hooks/test_coordination_session_end.py -k returns_within`.

Expected: the test passes, since the hook did not wait on the lock. Actual: `assert 2.22 < 1.5`.

## Fix

The test must tell a wait on the lock from a slow start. One design call:

- The test can assert that the hook returned while the lock was still held, with a long timeout that only catches a
  hang. It then no longer proves the 1.5 second budget
- The test can compare the time with the lock held to the time with it free. It then stays a timing test
- Raising `BUDGET` only hides the failure, and lets the limit drift from the real budget
