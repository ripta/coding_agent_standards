# The Codex runtime-discovery test fails when the `codex` CLI hangs

**Status:** open

## Observed

`make ci` on 2026-12-24 failed `test_installed_startup_hook_is_discovered_by_codex` in `tests/test_build_codex.py`, in
both the default and the Python 3.9 run. The error was `subprocess.TimeoutExpired`: `codex plugin marketplace add` did
not return within 30 seconds. Every other check passed.

The test failed the same way four times in a row, alone and in the full suite. It also failed alone in a clean worktree
of HEAD, so no uncommitted change caused it.

`codex --version` did not return within 20 seconds on the same machine, twice. It printed nothing. The CLI was
`/opt/homebrew/bin/codex`.

The CLI was waiting on a macOS quarantine prompt. The prompt shows only in the desktop UI, so a terminal session saw a
silent hang. Once the user answered it, `codex --version` returned at once and `make ci` passed.

## Cause

The test runs the real `codex` CLI whenever `shutil.which("codex")` finds one. It is the `skipUnless` guard above the
test. A CLI that is installed but hangs is not skipped, so the test fails on its 30-second cap. The failure says nothing
about the bundle the test built.

## Repro

1. Confirm the CLI hangs: `codex --version` prints nothing for 20 seconds.
2. Run `uvx --with pyyaml pytest -q tests/test_build_codex.py -k test_installed_startup_hook_is_discovered_by_codex`.

Expected: the test passes, or is skipped because the CLI cannot be used. Actual: it fails after 30 seconds with
`TimeoutExpired`.

## Fix

The hang was the machine's, not this repo's. The test still gave no hint of that. It reported a timeout, with nothing
to say the CLI never answered.

Design call for the test: what it does when the CLI is installed but does not answer.

- Skip when a short `codex --version` probe fails or times out. A broken CLI then hides the runtime check without a
  failure
- Keep failing, with a message that says the CLI did not answer. `make ci` then stays red on a machine whose CLI is
  broken
