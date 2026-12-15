# A killed statusline refresh leaves its temp files and lock behind for good

**Status:** open

## Observed

The statusline's cache directory, `${TMPDIR}/claude/`, collects files that nothing reads or removes. One machine held
29 empty `*.txt.<pid>.start` stamps dated 2026-12-06 to 2026-12-11, one `*.txt.<pid>` temp segment, and two lock
directories, one of them from 2026-12-01. All of them used the old `statusline-git-*` names, so the current code never
reads them. The current `statusline-gitseg-*` files use the same pattern, so they collect the same way.

The files are small and harmless to the line. They only accumulate until the OS clears `$TMPDIR`.

## Cause

`refresh_git_segment` in `claude/scripts/statusline.sh` creates `${out}.$$.start` and writes `${out}.$$`, then renames
the temp and removes the stamp at its end. A refresh killed in between leaves both, since a `SIGKILL` runs no trap. A
lock directory goes the same way when its job dies before `rm -rf "$lock"`. A later refresh takes the lock over, but
under a renamed cache file, as happened here, the old lock is never touched again.

The usage and Bedrock caches write `.$$` temps the same way, and can leave them too.

## Repro

1. Run `bash claude/scripts/statusline.sh` with a payload whose `workspace.current_dir` is a git repo, and with no git
   segment cached, so the refresh runs.
2. Kill the background refresh with `kill -9` while it runs `git status`. A slow repo makes the window wide.
3. `ls ${TMPDIR}/claude/` shows `statusline-gitseg-<md5>.txt.<pid>.start` left behind.

Expected: the directory holds only live caches and locks. Actual: the stamp stays until `$TMPDIR` is cleared.

## Fix

Sweep orphans at the start of each refresh: remove a `*.<pid>` or `*.<pid>.start` file whose PID is not alive, and a
lock directory older than the 600s cap whose PID is gone. Design calls:

- Where the sweep runs: every draw, which costs a directory listing each time, or only inside a background refresh
- Whether files from renamed schemes, such as `statusline-git-*`, are swept by name, or left for the OS
