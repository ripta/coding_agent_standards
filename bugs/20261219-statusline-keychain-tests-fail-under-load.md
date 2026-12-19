# Statusline tests that read the keychain stub fail when the machine is busy

**Status:** open

**Validation:** the first test's cause is confirmed by a delayed stub. The second test's cause is read from the code, not
reproduced.

## Observed

`make ci` failed twice on 2026-12-19, on a different test each time, with the load average between 20 and 26 on 14 cores:

- `test_a_hung_keychain_read_is_killed` raised `FileNotFoundError` for `security.pid`, in the default Python run
- `test_a_fetch_records_a_sample_and_its_limits` raised `OperationalError: unable to open database file`, in the Python
  3.9 run

Each test passed in the other runs that day. The first also passed 5 times out of 5 alone.

## Cause

`run_with_timeout 3` in `claude/scripts/statusline.sh` kills the keychain read after 3 seconds of real time. The tests
replace `security` with a shell stub. On a busy machine the stub may not run within those 3 seconds.

- In the first test, the cap kills the stub before it writes its PID file. The script behaves correctly, and the test
  cannot tell.
- In the second test, a killed stub gives no token. No fetch then runs, and no history database is written. Other tests
  that take their login from the stub can fail the same way.

## Repro

1. In `test_a_hung_keychain_read_is_killed`, put `sleep 4; ` before `echo $$` in the stub.
2. Run `uvx --with pyyaml pytest -q claude/scripts/test_statusline.py -k hung_keychain`.

Expected: the test passes, since the read was still cut short and its process is gone. Actual: `FileNotFoundError` for
`security.pid`.

## Fix

The tests must not depend on how fast a stub starts. Design calls:

- How a test controls the cap: an environment variable that sets it, or a test that sources `run_with_timeout` and calls
  it directly. A variable adds a setting that only tests use. Raising the cap only hides the failure, and makes a real
  hang last longer
- Whether the first test accepts a missing PID file as proof that nothing is left running
