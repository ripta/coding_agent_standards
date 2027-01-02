# GitHub Actions

Rules for workflows that hold a write token, and a template that reruns jobs no runner took.

## Workflows That Hold a Write Token

A `pull_request` run from a fork gets a read-only token and no secrets. `workflow_run` and `pull_request_target` runs
are different. They run in the base repo's context, with its secrets and any write permission the workflow asks for,
even when a stranger's fork PR set them off. Code from the PR must never run there.

- Never check out the PR, such as with `ref: ${{ github.event.workflow_run.head_sha }}`. With no `ref`, `workflow_run`
  checks out the default branch
- Use `actions/checkout` v7 or later. It refuses to check out a fork's PR from these triggers, unless
  `allow-unsafe-pr-checkout` is set. Never set it
- Treat artifacts and caches from a PR's run as the PR's code. Never run a file from one
- Pass event values through `env:`. Never put `${{ }}` in a `run:` line, since a branch name or a PR title can hold
  shell code
- Start from `permissions: {}`, and grant each job only what it needs. A permission that is not listed is `none`
- Set `persist-credentials: false` on the checkout
- Pin every action to a full commit SHA, with its version in a comment. Use as few third-party actions as you can
- Give the job no secrets beyond the `GITHUB_TOKEN`

GitHub has no permission for reruns alone. `actions: write` also covers cancelling runs, deleting logs and caches, and
starting or disabling workflows. So the rules above matter even for a job that only reruns. See GitHub's
[permission list](https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps).

### Check Them in CI

Run [zizmor](https://docs.zizmor.sh/) on `.github/workflows/` in CI, with a pinned version, such as
`uvx zizmor@1.34.0 --offline .github/workflows/`. It flags risky triggers, event values in `run:` lines, unpinned
actions, broad permissions, and kept credentials.

It flags every `workflow_run` trigger, safe or not. Silence a safe one on its own line with
`# zizmor: ignore[dangerous-triggers]` and the reason. A silenced trigger hides a later edit that checks out the PR, and
zizmor does not report that checkout by itself. The v7 checkout still refuses a fork's PR. Review every edit to such a
workflow for it.

## Rerunning Jobs No Runner Took

GitHub cancels a hosted-runner job when no runner takes it in time, and never retries it. macOS runners are the usual
case. The check shows as failed, though nothing in the PR was tested. It can happen many times in a row.

In the cases observed, hosted macOS jobs were cancelled after about 15 minutes. GitHub's docs say 45. Do not build a
fixed time into anything.

### Recognizing One

All four signs must hold:

- The job's conclusion is `cancelled`
- It has no runner
- It has no steps
- An annotation on its check run says "The job was not acquired by Runner"

The first three also fit a queued job that a newer push cancelled, so the annotation is required. The annotation alone
is not enough either. A job's own steps can write one with any text. A note about capacity constraints proves nothing,
since both kinds of job carry it.

Read the annotation with `gh api repos/{owner}/{repo}/check-runs/<job>/annotations`. The job's log is empty, and
`gh run view --log-failed` still exits 0.

### The Template

`practices/templates/github-actions/` holds a workflow and its script:

1. Copy `rerun-unstarted.yml` to `.github/workflows/`, and `ci-rerun-unstarted.sh` to `scripts/`
2. List the CI workflows by `name` under `workflows:`
3. Name each job that only gathers other jobs' results in `GATHER_JOBS`. Such a job fails whenever another one does, and
   the script would take it for a real failure
4. Merge both to the default branch. GitHub runs a `workflow_run` workflow from there only, so a PR cannot try out its
   own change

Keep the script as copied, and set its options in the workflow. A newer copy can then replace it. Its tests are beside
it, and run it against a fake `gh`.

Add it only to a repo that loses jobs this way. Each CI run that does not pass starts one short Linux job, and each
rerun uses runner time again. The repo's owner pays for both on a private repo past its free minutes.

### When It Reruns

- It reruns only when every job that did not pass shows all four signs. `--failed` would also rerun a real failure
  beside them, and could hide a flake
- Any doubt leaves the run alone, such as an answer from GitHub it cannot read
- It skips a closed PR, a head that is no longer the newest, and a run someone already reran
- It stops at attempt 15, which `MAX_ATTEMPTS` changes. GitHub allows 50 reruns of one run, and none more than 30 days
  after its first attempt

A PR can add a job that no runner will ever take, and use up those attempts. The cap is what bounds that.

### Traps

- GitHub's list of a commit's PRs, and the `pull_requests` field of a run, both leave out a PR from a fork. Search the
  open PRs by head SHA instead
- Events from `GITHUB_TOKEN` usually start no workflow. A rerun is different. When the rerun finishes, `workflow_run`
  fires again, so the chain goes on with no personal token
