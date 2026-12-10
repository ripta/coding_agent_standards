# Git Workflow

## Committing

- Do not run `git commit`, `git add`, or `git push` unless the user explicitly asks.
  The user reviews every change and commits it themselves, so when work is complete,
  stop and yield control
- A project's own instructions may authorize committing without being asked. That grant overrides the bullet above,
  per `precedence.md`. It covers commits only, never pushes
- Asking for work whose purpose is to push, such as landing a branch through PRs, is the explicit ask. It covers
  pushes to agent-owned branches only. See "Branches the Agent Owns"
- Exception: when a commit you made breaks `commit-style.md` and has not been pushed, reword it without asking. Keep
  its tree, author, and date unchanged. This never covers pushed commits or other people's commits
- When committing, name the paths in the commit itself: `git commit -- <paths>`. Staging by path and then running a
  bare `git commit` also commits whatever else is staged. Another session sharing the checkout may have staged its own
  files. Never use `git add -A`, `git add .`, or `git commit -a`. A path that another repo owns commits there. See
  "Submodules and Other Repos"
- When committing is allowed, check `git status` in each repo your work touched before reporting work done. Commit
  every file your own work left, or add an ignore line for a generated artifact such as `__pycache__/`. Leave files you
  did not make alone. Another session sharing the checkout may still be working on them
- A file your work edited is yours to commit, even when another session edited it too. Read its whole diff. When the
  other edits are finished and consistent, such as index rows for files already committed, commit the file whole. When
  they look unfinished, ask the user. Never stage part of a shared file to leave the rest out, and never leave the file
  uncommitted

## Branches the Agent Owns

A branch the agent created for its own work is agent-owned. Examples are a worktree's branch, a staging branch, a PR
branch a skill opened, and a parallel row's branch in a `/work-queue` run. Every other branch is the user's, including
the checked-out branch and the mainline.

Name an agent-owned branch with the repo's branch prefix, then its parts, such as a topic and a batch. The prefix is
`agent/` unless `~/.config/coding_agent_standards/branches.json` saves another for the base repo. Set one when the
project names branches another way, or when the host rejects `agent/` names. One such host has a ruleset that forbids
any slash in a branch name. The prefix ends with its separator, and the same character joins the parts. `agent/`
names `agent/<topic>/<batch>`, and `me.agent.` names `me.agent.<topic>.<batch>`. `pr_watch.py preflight` reports the
prefix as `branches.prefix`, and the key it is saved under as `branches.key`. It also names each ruleset that would
reject a branch named with it.

- When the user asks for work that needs a branch, such as landing a PR, the agent creates its own. It never pushes the
  user's branch to do that work
- On an agent-owned branch, the agent may commit, push, and rebase onto the base without asking, within the task that
  created it
- Bring a branch up to date by rebasing it onto its base. Never merge the base into a branch. Merges run one way only:
  the branch into the base
- Every rebase passes `--committer-date-is-author-date`. Without it, each replayed commit takes now as its committer
  date. Cherry-pick has no such option. After a cherry-pick, run `git rebase --committer-date-is-author-date <start>`,
  where `<start>` is the commit the picks went onto. The flag keeps through `git rebase --continue`. A `--exec` step
  that amends a commit must set `GIT_COMMITTER_DATE` to the commit's author date itself
- Create an agent-owned branch with `--no-track`, such as `git worktree add --no-track -b <branch> <path> <start>`.
  A branch started from a remote-tracking ref otherwise tracks that ref
- Push an agent-owned branch by full refspec: `git push -u origin refs/heads/<branch>:refs/heads/<branch>`. A short
  name is not safe. Under `push.default=upstream`, it pushes to the branch's upstream. That upstream can be the mainline
  or a parent branch. `origin` in these commands is the remote the branch pushes to. In a fork checkout, that is the
  fork, and the mainline comes from another remote. `pr_watch.py preflight` names both
- Push a rebased agent-owned branch with
  `git push --force-with-lease=<branch>:<sha> origin refs/heads/<branch>:refs/heads/<branch>`. The `<sha>` is the remote
  head the rebase started from. A bare `--force-with-lease` checks against the remote-tracking ref, and any `git fetch`
  moves that ref. It can then overwrite a push the agent never saw. Never use a bare `--force`
- Once the branch's PR has merged, or its work is confirmed on the target, delete it with `git branch -D`. A squash
  merge stops `git branch -d` from seeing the work, so the merge record is the evidence. Delete the remote branch too
- A `/work-queue` run may give a parallel row its own agent-owned branch in a worktree. It never pushes that branch. It
  rebases the branch onto the checked-out branch, then fast-forwards the checked-out branch to it. The plan the user
  approves authorizes that one fast-forward. It removes the worktree and the branch with the plain commands in
  "Worktrees". See `commands/work-queue.md` section 7
- Never push to, reset, rebase, or delete a user's branch. `git fetch` is fine. `git pull` into a user's branch is not

## Snip Commits

A snip commit marks the end of a run of work that is ready to land. Its subject starts with `8< --- snip ---`, and it
has no change of its own: its tree equals its parent's tree. A commit with such a subject and a change is not a snip.
Flag it to the user, and never drop it.

- Leave snips out of everything that lands. They never go into a PR, a merge, a chunk, or a batch
- A snip is redundant when the commit right before it is also a snip. Only the first snip of such a run marks anything.
  A snip with other commits before it is not redundant. Neither is a snip sitting directly on the base
- Each snip ends a chunk of work. Choosing the next chunk or batch to land starts from the snips. See
  `project-management/commit-chunking.md`
- A rebase can put snips next to each other, when the work between them already landed. After any rebase you run,
  drop the redundant snips right after it, in the same task. This does not grant a rebase. A user's branch is rebased
  only when the user asks
- `scripts/snips.py` in the plugin does both. Run it as `python3 <root>/scripts/snips.py`, where `<root>` is the
  plugin root that the `coding-standards:` line at session start names. Do not build the path from the
  `coding-standards-current` link. `list --base <base>` reports the snips, the redundant ones, and any
  commit with the snip subject that is not empty. `drop --base <base> --redundant` drops the redundant snips from the
  checked-out branch, and `--all` drops every snip. `<base>` must be an ancestor of HEAD, such as the commit the rebase
  just moved onto. A drop leaves the tip's tree unchanged. When it reports `tree_matches` false, stop and tell the user.
  `drop` refuses a range with merge commits

## Destructive Operations

- Do not run `git reset --hard`, `git checkout .`, `git clean -f`, `git push --force`, or `git branch -D` unless the
  user explicitly requests it. The exceptions are `git branch -D` on a merged agent-owned branch, and a pinned
  `--force-with-lease` push of a rebased agent-owned branch. Both are in "Branches the Agent Owns"
- Warn the user before any operation that discards uncommitted changes

## Worktrees

- Commit inside a worktree by path, the same as in the main checkout
- Integrate a worktree's branch before removing the worktree. Confirm it with `git branch --merged <target>`
- Remove a worktree with plain `git worktree remove`, and its branch with `git branch -d`. Both refuse when work would
  be lost. Never add `--force`, and never use `-D`, unless the user explicitly requests it, or "Branches the Agent Owns"
  or "Submodules and Other Repos" allows it
- A branch integrated by cherry-pick is not merged, so `git branch --merged` omits it and `git branch -d` refuses it.
  Confirm it with `git cherry <target> <branch>` instead. When every commit shows `-`, its work is on the target. Clean
  up without asking: remove the worktree with plain `git worktree remove`, then delete the branch with `git branch -D`.
  A commit that shows `+` is not on the target, so keep the branch and tell the user
- At an exit prompt, choose to keep a worktree that still holds work. Removing it deletes that work along with the
  directory and branch
- A new worktree needs its submodules populated. A worktree that holds them comes down with `--force` only when its
  status is clean and no submodule clone in it holds a stash or a commit that no remote has. See "Submodules and Other
  Repos"

## Submodules and Other Repos

A path belongs to the repo that tracks it. That repo can differ from the one you work in. A submodule is a repo of its
own. A directory can also be a symlink into another checkout, such as a `spec/` linked to a central specs repo. Git does
not follow such a link.

- Find a path's owning repo with `git -C <dir of the path> rev-parse --show-toplevel`. Run it on the real path, which
  `realpath` gives, so a symlink resolves first. Give that repo paths relative to its own root
- Commit each path in its owning repo, with `git -C <owning repo> commit -- <paths relative to it>`. A change that spans
  repos is one commit per repo
- Commit a change inside a submodule in the submodule first. The superproject's pointer bump is its own commit in the
  superproject, made after
- Run `status`, `diff`, `stash`, `check-ignore`, and `rm --cached` on a path inside a submodule with
  `git -C <submodule>`. From the superproject, `git status` shows the submodule as one modified path, and a pathspec
  into it fails. To account for the files an edit changed, read the submodule's own status
- Every new worktree of a repo that has submodules runs `git submodule update --init --recursive`. Without it the
  submodule directories stay empty, and checks run beside no code
- Git refuses plain `git worktree remove` on a worktree that holds submodules, clean or not, because the worktree's git
  directory keeps their clones. `--force` deletes those clones. Remove the worktree with `--force` only once both checks
  pass. This is the one case where "Worktrees" allows `--force`
  - First, `git status --porcelain --ignore-submodules=none --untracked-files=normal` prints nothing in the worktree.
    Run it again inside each submodule, nested ones too. Your git config can hide a change from the superproject's
    status. `status.showUntrackedFiles`, `diff.ignoreSubmodules`, and `submodule.<name>.ignore` do. The options override
    them only in the repo they run in
  - Second, every submodule clone in the worktree's git directory has an empty `git stash list`. Also,
    `git log --exclude=refs/stash --all --not --remotes` prints nothing there. That lists each commit that a branch, a
    tag, a note, another local ref, or HEAD reaches and no remote-tracking branch does. The walk includes nested
    submodules and any clone a `git submodule deinit` left behind. The status cannot see a stash or a commit that only a
    clone holds
  - When either check fails, stop and name each stash and commit that the removal would delete. A commit that only a
    reflog still names is not caught, as with any worktree removal
- Landing stops when a bumped submodule commit is not reachable on that submodule's remote. It also stops when the
  range depends on another repo's unmerged work. Name the repo that must land first. Never open or drive a PR in that
  repo as part of the landing
