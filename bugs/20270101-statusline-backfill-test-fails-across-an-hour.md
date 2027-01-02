# A statusline backfill test fails when it runs across the top of an hour

**Status:** open

**Validation:** traced in the code. The observed values are exactly one hour apart. Nobody has forced the hour to change
mid-test.

**Purpose:** the test proves that a fetch after a month away starts from the last hour it recorded, per its docstring.

**Reach:** anyone who runs `make ci` or `make test-python-floor` while the clock passes a full hour. CI runs them too.

**Harm:** a run fails with nothing broken. Its author loses a `make ci` run to the rerun, and the time to find out why.

## Observed

`test_a_backfill_resumes_from_the_hour_fetched_through` in `claude/scripts/test_statusline.py` failed once in
`make ci` on 2027-01-01, in a run that crossed 20:00. The next run passed.

```text
assert [(1798858800,)] == [(1798862400,)]
```

The two values are exactly one hour apart.

## Cause

The script records the hour it runs in. The test's last
assertion calls `_this_hour()` again, after the script ran. When the hour changes in between, the test expects an hour
the script never saw.

Other tests in that file also call `_this_hour()` more than once. They have not been seen to fail this way.

## Repro

Run the test so that the hour changes between `_run_bedrock` and the assertion, such as by replacing `_this_hour` with
a function that returns the next hour on its last call.

- Expected: the test passes, whatever the hour
- Actual: the stored hour is one behind the expected one

## Fix

Take the hour once at the start of the test, and hold the script's clock to the same hour. Without a clock the script
can be given, accept the hour before or after the run. Check the other callers of `_this_hour()` for the same pattern.
