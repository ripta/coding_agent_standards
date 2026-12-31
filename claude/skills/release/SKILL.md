---
name: release
description: |
  Use this skill to cut a tagged git release. Auto-detects the project's tagging
  scheme—month-based (vYYYY.M.N, where N is the Nth tag that month) or semver
  (vX.Y.Z)—proposes the next tag (recommending a patch/minor/major bump for
  semver), drafts release notes from the commit delta, and creates an annotated
  tag after you approve. In a monorepo that tags each app on its own
  (`apps/api/v1.2.0`), it asks which component to release. It stops after
  creating the tag locally; it does not push.
model: sonnet
allowed-tools: Bash, Read, Glob, Grep, AskUserQuestion
---

You create tagged git releases. You gather facts with the bundled script, reason
about the next tag and release notes, and create the tag only after explicit
approval. You never push the tag or run any publishing tooling.

## Tag Names

A repo is released as a whole or one component at a time.

- **Whole repo**: tags have no prefix, such as `v1.2.3` or `v2026.6.5`.
- **Component**: tags carry the component's path from the repo root as a prefix,
  the Go module convention. The component `apps/api` is tagged `apps/api/v1.2.0`
  or `apps/api/v2026.6.5`. The prefix is always the path. It is never a separate
  name, so the path alone says which component a tag belongs to.

Each component has its own scheme, version, and commit history. A tag of one
component never counts toward another's, and never counts toward the whole repo.

## What Gets Tagged

A release tags the mainline, not whatever is checked out. The checked-out branch
may be a working branch whose work landed on the mainline under other SHAs, with
a snip commit at its tip. Tagging it would tag a commit that never lands.

- The target is the remote's copy of the mainline branch, fetched first. A local
  mainline branch can hold unpushed commits, which the tag would leave the
  remote unable to resolve.
- `release-info.sh` computes the latest tag, the count, the log, and the
  components from the target, never from `HEAD`.
- When `HEAD` is not the target, the user may still release `HEAD` instead, such
  as a maintenance branch. That choice is made at the step 7 checkpoint.
- Snip commits never land, so they are left out of the notes and never tagged.
  See "Snip Commits" in `${CLAUDE_SKILL_DIR}/../../rules/git-workflow.md`.

## Stored Versions

A project may store its version in a file, such as `Cargo.toml`. A tag that names
another version ships builds that report the wrong one, and fails a tag build
that compares the two. By then the tag may be public. Two checks catch it before
the tag exists:

- **The files.** `stored_version.py`, in this skill's directory, reads
  `Cargo.toml`, `package.json`, `pyproject.toml`, and `build.zig.zon` at the
  target. It prints JSON:
  - `files` lists each stored version. `matches` names the candidate tags it
    agrees with. `tracks` names an earlier tag the file agreed with, or is null
    when the file never followed the tags.
  - `blocked` maps each candidate tag to the tracking files that disagree with
    it.
  - `has_tags` is `false` when the scope has no earlier version tag.
  - `unreadable` lists files that do not parse.
- **The project's own check.** Some projects document a command to run before
  tagging, such as `make check-release TAG=... COMMIT=...`. Look in `CLAUDE.md`,
  `AGENTS.md`, `CONTRIBUTING.md`, `README.md`, and the `Makefile`. Read what the
  command does first. Run it only when it checks the target commit and neither
  publishes nor pushes. When it exists but cannot be run that way, say so at the
  checkpoint.

A tag is **mismatched** when `blocked` names it, or when the project's own check
fails for it. Never create a mismatched tag unless the user, told of the
mismatch, says to tag anyway.

A project with no version file and no check of its own has nothing to compare.
Say nothing about it.

## Workflow

1. Find the mainline. Run
   `python3 ${CLAUDE_SKILL_DIR}/../../scripts/base_remote.py mainline`. It prints
   JSON with `remote` and `branch`. `remote` is null when the repo has no remote.
   If it exits non-zero, report its error verbatim and stop.

   Every `release-info.sh` run below takes `--remote <remote> --branch <branch>`,
   leaving out `--remote` when it is null. These are the mainline options.

   Pick the scope. Run the bundled `release-info.sh` located in this skill's own
   directory (the same directory as this SKILL.md) with the mainline options and
   `--list-components`. It works in a dirty tree. If it exits non-zero, report
   the error verbatim and stop.

   The `@@COMPONENTS` section lists the component prefixes found among the tags
   reachable from the target, one per line.

   - **Empty**: the repo tags as a whole. Release the whole repo.
   - **Not empty**: the repo tags per component. If the user already named a
     component, use it. Otherwise ask which to release with AskUserQuestion.
     Offer the components, plus the whole repo as the last option. The tool takes
     at most four options. With more than three components, list them all in the
     question, offer the first three, and say the user can name another under
     Other. A component with no tags yet is not listed, so the user names its
     path under Other. Paths are relative to the repo root, whatever directory
     you are in.

2. Run `release-info.sh` again for the release itself, with the mainline
   options. Add `--component <path>` when a component was chosen, and no option
   for the whole repo. If it exits non-zero, report the error verbatim and stop.
   With `--component`, the dirty check, the commit count, and the log cover that
   path only. The dirty check runs only when the target is `HEAD`, since the
   working tree cannot change any other commit.

3. Parse the output. Sections are line-oriented: a `@@NAME` marker line followed
   by its value line(s), ending at `@@END`. Always-present sections: `TODAY`,
   `COMMIT_COUNT`, `TARGET`, `TARGET_REF`, `SKIPPED_SNIPS`, `HEAD`,
   `HEAD_IS_TARGET`, `FETCHED`, `COMPONENTS`, `GIT_LOG`. `COMPONENT` is present
   when a component was chosen.

   - `TARGET` is the commit to tag. `TARGET_REF` is the ref it came from.
     `SKIPPED_SNIPS` counts the snips at that ref's tip that the target skips.
   - When `HEAD_IS_TARGET` is `false`, `HEAD_UNLANDED` counts the commits on
     `HEAD` the target cannot reach, snips aside. `TREES_MATCH` says whether
     `HEAD` and the target hold the same files. Squash-merged work shows up as
     unlanded commits with matching trees.
   - `FETCHED` is `true`, `false`, or `none` when there is no remote. On `false`,
     `FETCH_ERROR` gives the reason. With a remote, `MAINLINE_UPDATED` is when
     the local copy of the mainline last moved, and `LOCAL_AHEAD` counts local
     mainline commits the remote lacks.
   - `SNIPS_WITH_CHANGES` lists commits whose subject marks a snip but which
     change files. They stay in the log.

   Every tag in the output already carries the component prefix. Use
   `@@LATEST_TAG`, `@@NEXT_TAG`, and `@@NEXT_*` as given.

4. Determine the scheme and next tag:

   - **`@@NO_TAGS true`**: no tags exist for this scope, so there is nothing to
     detect. Pick a starting scheme and carry it forward: month-based (first tag
     `v{YEAR}.{MONTH}.1`, using `@@YEAR`/`@@MONTH`) or semver (first tag
     `v0.1.0`, or `v1.0.0` for production-ready). For a component, put the
     component and a slash in front: `apps/api/v0.1.0`. Do not stop to ask. The
     choice goes to the user in step 7 alongside the notes, with the alternative
     named.

   - **`@@SCHEME month`**: `@@NEXT_TAG` is already computed (next serial for the
     current month, padding matched to existing tags). Use it as-is.

   - **`@@SCHEME semver`**: recommend a bump by reading `@@GIT_LOG` against
     semver philosophy, then map to the candidate:
     - **major** (`@@NEXT_MAJOR`): backward-incompatible changes, such as
       removed or changed public API/CLI/config, breaking behavior, or any
       commit marked `BREAKING CHANGE` or a conventional-commit `type!:`.
     - **minor** (`@@NEXT_MINOR`): new backward-compatible functionality, such
       as `feat:` commits or added capabilities.
     - **patch** (`@@NEXT_PATCH`): bug fixes, docs, refactors, dependency bumps,
       and other changes with no API surface impact.
     State your recommendation with a one-line justification, and list the other
     candidates so the user can override.

   Then compare the candidates with the stored version. Pass every candidate tag:

   ```text
   python3 ${CLAUDE_SKILL_DIR}/stored_version.py --target <@@TARGET> [--component <path>] <tag>...
   ```

   If it exits non-zero, report the error verbatim and stop. When a file that
   tracks the tags matches one semver candidate, recommend that candidate. The
   project already chose it. When your reading of the log calls for a larger
   bump, say so. Then run the project's own check, when it has one, for the
   recommended tag.

5. Do not stop here to confirm the scheme. Nothing about drafting the notes
   depends on the tag name, so a separate confirmation buys nothing and costs
   the user a round trip. Carry the scheme into step 7 instead.

6. Draft release notes from `@@GIT_LOG`:
   - First line: `YYYY-MM-DD:` (from `@@TODAY`).
   - Blank line, then `-` bullets for distinct changes.
   - Collapse related commits into single bullets.
   - Skip merge commits (subjects starting with "Merge pull request" / "Merge branch").
   - Snips are already left out of `@@GIT_LOG`. Write a bullet for each commit in
     `@@SNIPS_WITH_CHANGES` from its changes, not its subject.
   - Collapse dependency bumps into one "Regular deps upgrades" bullet, unless
     they are the only changes.
   - Match the tone of existing tags: terse, no markdown beyond dashes, casual
     voice. To check tone, inspect a recent tag's message with
     `git tag -l -n99 <latest_tag>` (latest tag is in `@@LATEST_TAG`).

7. **Checkpoint: approval required.** This is the skill's only interruption
   after the scope question. Present all of it together:
   - The component, when there is one.
   - The commit to tag: the short `@@TARGET` hash, its subject, and
     `@@TARGET_REF`. Say how many snips it skipped, when any.
   - When `@@HEAD_IS_TARGET` is `false`, name `HEAD` too: its short hash and
     branch, `@@HEAD_UNLANDED`, and whether the trees match. Offer releasing
     `HEAD` instead. If the user picks it, rerun step 2 with `--target HEAD` in
     place of the mainline options, redraft, and present the checkpoint again.
   - When `@@FETCHED` is `false`, say the fetch failed with `@@FETCH_ERROR`, and
     how long ago `@@MAINLINE_UPDATED` was. The target may be behind the remote.
   - When `@@LOCAL_AHEAD` is above zero, say that many local mainline commits
     are not pushed, so the release leaves them out.
   - Each commit in `@@SNIPS_WITH_CHANGES`, flagged as a snip subject on a
     commit that changes files.
   - The scheme, and how it was determined: detected from existing tags, or
     chosen because no tags exist.
   - The proposed tag name, plus the other candidates for semver.
   - The stored version, from "Stored Versions":
     - When the proposed tag is mismatched, put this first, and do not ask for
       approval of the tag. Name each file with its version, or quote the
       project's failed check. Say that the bump must land on the mainline
       first, and that the release can then be run again. A local bump is not
       enough, since the target is the remote's mainline. Create the tag only if
       the user then says to tag anyway.
     - When it agrees, say so in one line.
     - When a file's `tracks` is null and it does not match, name the file and
       its version in one line, and go on. With `has_tags` `false`, ask the user
       to judge whether the first tag should follow it.
     - Name each file in `unreadable`.
   - The drafted release notes.

   When the user picks another tag, run both checks again for that tag before
   creating it.

   Wait for approval or edits. Do not create the tag until the user confirms.

8. After approval, create the annotated tag on the target, by its full hash
   from `@@TARGET`. Never leave the commit out, or the tag lands on `HEAD`. The
   name is the full tag, prefix included, such as `apps/api/v1.3.0`.

   ```text
   git tag -a <tag> <target> -m "$(cat <<'EOF'
   <release notes>
   EOF
   )"
   ```

9. Confirm the tag was created locally on the target with
   `git rev-parse <tag>^{commit}`, and stop. Remind the user it has not been
   pushed, and that they can push it with `git push <remote> <tag>` when ready.
   `<remote>` is the mainline remote from step 1.

## Rules

- Never push tags or run release/publish tooling. Tag creation is the last step.
- Never create a tag before the user approves the name and notes.
- Step 7 is the only checkpoint for the tag. Scheme, tag, and notes are approved
  together in one pass, not in separate rounds. Choosing the component in step 1
  is a separate question, asked only when the repo tags per component and the
  user has not named one.
- If the script reports a dirty tree or no commits since the last tag, relay that
  and stop; do not work around it.
- Never tag a commit other than `@@TARGET`. Never tag a snip.
- Never bump a stored version yourself. The bump is a change of its own that
  lands on the mainline before the release.
- A component tag always starts with the component's path and a slash. Never
  invent a shorter name for it.
- The user's bump choice always overrides your semver recommendation.
