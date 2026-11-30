# Testing Practices

A test is a proof. It shows that a contract holds and names the regression it would catch. These principles say what a
test must prove and what it may cost. Commands and runner flags belong in the language docs and profiles.

## What a Test Proves

- Prove a caller-visible contract through its production owner. Test the code that owns the behavior, through the
  boundary its callers use.
- Fix external I/O with fixtures: recorded responses, files, and fake servers. Never fix internal decisions with mocks.
  A mock of an internal collaborator proves only that the code calls it.
- Compute expected values independently. An expected value derived from the code under test proves nothing.
- Prefer focused integration tests and independent unit contracts. Avoid mocked internal decisions and whole-product
  boots.
- Name the credible regression the test catches, and what it cannot prove. The test's name or doc comment carries both.
- Use synthetic content in fixtures and captures. Keep credentials, tokens, and real user data out of them.
- Reaching for many private controls in tests is a sign of fragmented ownership. Fix the ownership. Do not add
  test-only exports.
- For requests, paid calls, recovery paths, defaults, and performance claims, read the scenario contracts first. These
  are the tests and documents that state the expected behavior. Read them before changing the code or its proof.

## The Value Gate

Before adding a test, answer four questions:

1. What protected behavior, invariant, or independent contract does it cover?
2. What credible regression makes it fail?
3. Why do the existing tests miss that regression?
4. Which test is the primary owner of this contract? Each contract has one, at the strongest boundary that can prove it.

A new test is not always the best answer:

- When the new test covers what an older one proves, retire the older one.
- A second layer for the same contract earns its place only with a distinct transport or lifecycle.
- Prefer tables and shared fixtures to near-copies of one test. Consolidate repeated setup.
- Duplication is acceptable when it buys isolation. Say what it isolates.
- When the idiom for tables or fixtures is unclear in a language, document it in that language's doc or the project's.

The more a test costs, the higher its value bar. Cost is never a reason by itself to refuse a test. A test that takes
seconds must prove a contract that no cheaper layer can. Record that value in or beside the test. A test of a
concurrency mechanism can earn its cost. Exhaustively running every concurrency option is closer to a benchmark, and
belongs with the benchmarks.

## Working in Slices

- Work in vertical slices: failing behavior, then a coherent repair, then a passing proof.
- A regression test must fail on the original defect. See "Before Implementing" in `claude/rules/work-discipline.md`.
- Refactor only under green tests.
- When consolidating coverage, keep every distinct contract. Merging two tests must not drop what either proved.

## Cost

These rules apply to every project:

- Inject clocks. Do not add real timers, real sleeps, or long polls.
- Fix shared state. Do not serialize tests or pin them to workers to hide it.
- When tests need ports, document which tests claim which ports, so two tests never overlap.
- Build long end-to-end compositions in a release tier. Slow debug builds inflate their cost.

### Choosing the Check Scope

A fixed rule to run the full suite before every change is the wrong default at both ends. It costs too much for a small
fix that CI will check anyway. It is no stronger than a scoped run for a change with no test. Weigh what a run costs
against the risk of skipping it. Choose the scope when the change is approved, so the person approving sees it.

A project's own stated check rule wins, per `rules/precedence.md`. "Run `make ci` before reporting work done" is such a
rule. Without one, the heuristic below is the default.

The heuristic reads the project's instructions. It never reads auto memory, which is machine-local and unreviewed. When
a memory hint conflicts with the heuristic, the heuristic wins. Guidance another developer would need belongs in the
project's instructions.

#### Output

The output is a named list of suites or test targets, each with its reason. The run shows the list at approval, or in
its report. It also shows the worst case: the full suite, its recorded cost, and each suite that needs the screen left
alone. The approval names those suites, so the person knows the machine will be busy.

Once the change exists, the run executes the approved list plus whatever the actual changed files add. It never runs
less than was approved. It says what widened and why, and asks nothing new.

#### Factors

The heuristic reads these:

- The tests the changed files reach, from the suite map
- Whether the change reaches security, authentication, access boundaries, persisted data, migrations, or wire formats
- Whether CI gates a suite on the changed paths, so a merge needs it to pass
- A suite's recorded cost
- The project's first-try CI failure rate, once a threshold exists

A guard such as a flag is not a factor. It limits what reaches users at run time. It does not change whether a skipped
test would catch a break in the guarded code. There is no extra trigger for shared code either. A change to widely used
code reaches many tests, so its list grows on its own.

#### Building the list

A fixed rule builds the list, in this order:

1. Start from the scoped set. It holds every suite the suite map says reaches a changed path. A suite the map does not
   name reaches every file. The regression test, and any test the fix agent names, are added to the set. Names only add.
   A wrong name costs time, never coverage.
2. Leave a reached suite to CI when it is gated and its recorded cost is above the cheap threshold. The regression test,
   the tests named one by one, and any suite the approved list named still run locally. Say which suites went to CI.
3. Add each suite the scoped set skips that CI does not gate, so nothing goes unchecked.
4. When the change reaches security, authentication, access boundaries, persisted data, migrations, or wire formats,
   take the full suite and require tests. The reach check below decides.
5. When the full suite's recorded cost is under the cheap threshold, take the full suite.

Step 2 is the only step that removes a suite. Steps 3 to 5 only add. A reached test is then checked before merge,
locally or by CI, as long as the map's gates are right.

The cheap threshold is 5 minutes of measured suite time. A project may state its own in its instructions.

#### The suite map

A project names its suites in a fenced YAML block under a `## Test Suites` heading in its `CLAUDE.md`, or in a file that
`CLAUDE.md` names. Each entry has these keys:

```yaml
- name: unit
  command: make test-unit
  paths: ["src/**", "tests/unit/**"]
  check: "test (ubuntu-latest)"
  check_paths: ["src/**", "tests/unit/**"]
  screen: false
```

- `name` is how the list refers to the suite.
- `command` runs the suite.
- `paths` are the globs the suite covers. They are the only limit on its reach.
- `check` is the required check that runs the suite in CI. Leave it out when CI does not gate the suite.
- `check_paths` are the globs the check runs on. A path filter in the workflow sets them.
- `screen` is true when the suite needs the screen left alone.

Unknown keys are ignored. A map the run cannot read counts as no map, and the run says so. A project with no map, or a
map with no `check` entries, gets the full suite. Every suite counts as reached, and none counts as gated. The run says
so, and suggests writing the map.

To find a suite the map does not name, the run lists the project's own test targets, such as the Makefile's targets or
the test scripts in its package manifest. A suite found that way and missing from the map reaches every file.

A language's reverse-dependency tooling may add single tests inside a suite. It never removes one. A dependency graph
misses tests that cross a process boundary, such as a suite that launches the app, or a test that runs a script with
`--help`. It also misses tests that read data files.

#### When a suite counts as gated

A suite counts as gated only when all of these hold:

- The map names the required check that runs it, and the paths that check runs on
- Every changed path falls within the check's paths
- The mainline's protection lists that check as required
- The check name matches exactly, including the job name of a matrix job
- The first-try factor allows it

The run reads protection from `pr_watch.py preflight --read-only`'s report. The flag keeps the read from changing the
checkout in a fork. Under `--read-only`, a need that names a change the mode skipped does not stop the protection read.
Such a change is a remote to add or a `gh repo set-default` to run. A check missing from a read with unreadable parts
never counts as gated, and the run says the gate was unreadable. A suite whose CI gate the run cannot show counts as not
gated, and the run says so.

The first-try factor is the last condition in that list. Above the project's first-try failure threshold, no suite
counts as gated, so a suite above the cheap threshold is not left to CI.

A first try is attempt 1 of every `pull_request` and `pull_request_target` run on a code PR's first head SHA. A fork
PR's `action_required` attempt does not count, so the approved attempt 2 is that run's first try. A first try fails
when a required check those attempts produced concluded `failure` or `timed_out`. A cancelled or unmeasured first try is
left out of the rate. So is a failed one whose SHA later passed. The window is the last 50 merged code PRs within 90
days.

The run reads the rate from `python3 <root>/scripts/ci_metrics.py analyze --tables <dir> --anchor <now> --json`, where
`<root>` is the plugin root. The `first_try` object of its report holds the rate. `<dir>` is the output directory that
the project names in its instructions. `CLAUDE.local.md` serves when the directory is machine-local. The anchor is the
run's current time in UTC, written `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SSZ`. The approval names it, so the figure can be
reproduced. The run adds `--repo OWNER/NAME`
before `analyze` when the tables hold more than one repository. It does the same when they hold none.

Each of these counts as no data:

- `analyze` exits with an error, such as unreadable protection
- `first_try.status` is `no_rate`, such as when no costly runner class is marked
- `first_try.status` is `not_applicable`, such as on a repo with no required checks
- The project names no directory, or the directory holds no tables
- The data is older than 30 days, measured against the anchor. The run reads its age from
  `first_try.collected.data_age_days`, which counts from the end of the last collected range. It uses
  `collected.collected_at` when no range is recorded
- `first_try.collected.covers_window` is false, so the collected data starts after the window start or has a gap, and
  the rate covers the wrong PRs. A null value, which means the coverage is unknown, counts the same. Coverage does not
  depend on the anchor. Data collected before the anchor still covers the window, and its age is the separate check
  above

With no data, the factor does not apply. Missing data is not read as CI being absent, so the gate test stays as the
other conditions leave it. The approval or the report says the factor was skipped, and why.

Until a project states a threshold, the factor does not apply either, whatever the data holds. A rate above the
threshold removes the gate from every suite. When that moved the default, the approval names the rate, its numerator and
denominator, and its window.

In a submodule or polyrepo layout, the run reads the protection and the map of the repo that owns the changed paths.

#### The reach check

A project may name path globs for security reach and persisted-data reach in its instructions. When it names none, the
run starts a fresh `design-critic` once the change exists. It gives the critic the changed files. It does not tell the
critic what verdict to expect.

The critic answers one question: do the changed files reach security, authentication, access boundaries, persisted
data, migrations, or wire formats? The verdict is binary: "finds a reach" or "finds none". A reach takes step 4. The
check runs after the change, since the files a change would touch are only a guess.

#### Where cost comes from

A run takes a suite's cost from these sources, in order:

1. A cost the project states in its instructions
2. `cg_stats` history for the suite's command, in the same directory, from runs that exited 0
3. The run's own measured runs

In a worktree, read the history of the same command in the main checkout. Pass its path as `cwd` to `cg_stats`.

When no source has a cost, the run takes the full suite through `cg_run`, so its duration enters history. Unknown cost
errs toward the larger run. A first run records a suite's cost this way. A sweep's baseline duration times the suite
without the build, so a run that builds first times the build apart. When `cg` is absent and the run measured a suite,
its report gives the time. It suggests stating that time in the project's instructions.

CI job durations are not a source, since CI runs on other hardware. `make test-cost` measures only changed files, each
alone. It is not a suite's cost.

### Per-File Budgets

A per-file budget is opt-in. Adopt it once the suite's cost matters: runs take minutes, the suite has thousands of test
files, or a run saturates the machine's cores. A small project does not need one.

A project that adopts it:

- Declares a default target time per test file.
- Lets a carve-out shorten or lengthen that default for one file. The project picks the carve-out's form: a config
  file, a sidecar file, or a comment or directive in the test. Its tooling must be able to parse it.
- Gives each lengthening carve-out the contract it proves and why no cheaper layer can prove it.
- Measures every new or changed test file alone, with no parallelism. It records wall time, and CPU time and peak
  memory where available. Only those files run alone. The full suite keeps its parallelism.

The `make test-cost` target implements this. See "Measuring Changed Tests" in `practices/makefile.md`.

The measurements track trends. No single number needs to be accurate. Record them where the work is reported: during
milestone work, that is the session report. Any form works, such as a table, a chart, a log file, or a benchmark run.

Match the depth to the work. A garbage collector benefits from committed benchmarks and sample numbers. An API
project's tests may need only the enforced budget. Record justified net growth in cost separately, with its reason.

## Failures

A failing test is a defect. "Test Failures" in `claude/rules/work-discipline.md` sets when a failure blocks the work.

- Make a bounded attempt to reproduce it, in the original shard order first.
- Identify its owner. Fix the product, fixture, shared-state, or ordering bug.
- A proven repair adds a regression test. When another owner already fixed the cause, cite that fix.
- A passing rerun does not prove a fix.
- Never hide a failure with retries, longer timeouts, weaker assertions, broader mocks, or changed baselines.

## Flaky Tests

- Reproduce the failure in the original shard order before running the test alone. A failure that appears only in
  order usually means an earlier test file leaked shared state.
- Classify the cause: fixture state, a missing completion signal, or a product race. Repair whatever produces it.
- When removing something turned the suite red, read the accepted tradeoffs in the PR that removed it before restoring
  it.
- Choose a repeat count for the failure mode you reproduced. A fixed quota of clean runs proves little.

## Auditing

An audit weighs coverage against cost. Coverage means testing every permutation of state or input. Cost means suite
runtime and the upkeep of more tests. An audit removes low-value proofs as a coherent batch, and keeps one owner for
each contract.

An audit never chases a deletion count. Its point is to understand that tradeoff, not to delete tests. Run one with
`/test-audit`.

## Golden File Tests

- Store expected output alongside test input: `*.stdout.golden`, `*.stderr.golden`
- Provide an update mechanism: `update-golden` build step or flag
- Validate golden files don't contain failure markers (e.g., `FAIL:`)
- Support per-test configuration via sidecar files (`.flags`, `.stdin`, `.exitcode`)

## Testability Patterns

- Use dependency injection; never call global state directly in tested code
- Return release/cleanup callbacks from setup functions

## Organization

- Unit tests live next to the code they test (same file in Zig/Rust, `_test.go` in Go)
- Integration tests in a dedicated `tests/` directory
- Test helpers grouped in a shared test utility (not duplicated across test files)

## Running the App by Hand

A test runner owns the process it starts, so it sees a crash. Launching the app by hand to check a change gives no such
guarantee. A crash in a detached process goes unnoticed.

- Start the app so the shell owns it. Run it in the foreground, or in the background with stdout and stderr sent to a
  log file and the PID saved.
- Avoid launchers that detach the process and drop its output, such as macOS `open`.
- After interacting with the app, check that the process is still alive. If it exited, read its exit status and the log.
- Scan the log for crash output: Go `panic:` or `fatal error:`, Rust `panicked at`, Python `Traceback`.
- A crash during a manual check is a failure. Report it with the trace. Do not report the change as verified.

## What to Test

- Public API behavior, not internal implementation details
- Error paths and edge cases
- Concurrency mechanisms, such as tracking in-flight operations and verifying cleanup. The value gate's cost bar
  applies
- Run the checks that "Choosing the Check Scope" picks before completing any work. A project's own stated rule wins
