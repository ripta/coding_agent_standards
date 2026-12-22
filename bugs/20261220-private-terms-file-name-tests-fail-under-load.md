# Private-terms file-name tests fail when the machine is busy

**Status:** open

**Validation:** not confirmed. The cause is read from the code, not reproduced with a delayed stub.

## Observed

`make ci` on 2026-12-20 failed four cases of `test_a_new_file_whose_name_holds_a_term_is_denied` in
`claude/hooks/test_private_terms.py`. The load average was about 10, from other sessions' test runs. Each reason read
"a repo whose visibility is unknown" where the test expects "a public repo". All five cases passed when the test ran
alone minutes later.

A work-queue run on 2026-12-21 saw `test_a_staged_term_is_denied_in_a_public_repo` fail the same way, in the Python 3.9
run of `make ci`. The reason read "visibility is unknown". The file passed twice on rerun under Python 3.9. The test
also stubs `gh`, so the cause below covers it, and the bug reaches beyond the file-name cases.

## Cause

`host_visibility` in `claude/hooks/private-terms.py` runs `gh repo view` with `timeout=5`, a real-time cap. The test
replaces `gh` with a stub that reports the repo public. On a busy machine the stub may not answer within 5 seconds. The
lookup then returns None, and the hook reports the visibility as unknown.

This is the same shape as `20261219-statusline-keychain-tests-fail-under-load`: a wall-clock cap on a stubbed command.

## Repro

1. Put `sleep 6;` at the start of the `gh` stub the test installs.
2. Run `uvx --with pyyaml pytest -q claude/hooks/test_private_terms.py -k a_new_file_whose_name_holds_a_term_is_denied`.

Expected if the cause is right: every case fails with "visibility is unknown".

## Fix

The test must not depend on how fast a stub starts. Design calls, shared with the statusline bug:

- How a test controls the cap: an environment variable that sets it, or a test that calls the lookup directly
- Raising the cap only hides the failure, and makes a real hang last longer
