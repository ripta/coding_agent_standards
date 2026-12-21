#!/usr/bin/env bash
#
# release-info.sh — emit structured data for cutting a git tag release.
#
# Usage: release-info.sh (--branch NAME [--remote NAME] | --target REV) [--component PATH | --list-components]
#
#   --remote NAME      The remote that holds the mainline. The script fetches it first, so the release
#                      sees the remote's newest commits and tags.
#   --branch NAME      The mainline branch. With --remote, the target is that remote's copy of it, never a
#                      local branch, so a tag never lands on a commit the remote lacks. Without --remote,
#                      the repo has no remote and the target is the local branch.
#   --target REV       Release REV instead of the mainline, such as HEAD on a maintenance branch.
#   (no component)     Release the whole repo. Only unprefixed tags count: vX.Y.Z, vYYYY.M.N, or the
#                      same without the leading "v". Tags that belong to a component are ignored.
#   --component PATH   Release one component of a monorepo. PATH is relative to the repo root, whatever
#                      directory this runs from. Its tags are PATH/vX.Y.Z or PATH/vYYYY.M.N, the Go
#                      module convention, so the tag prefix is always PATH followed by a slash. The
#                      commit count, the log, and the dirty check cover PATH only.
#   --list-components  Print only the @@COMPONENTS section. It skips the dirty check and every other
#                      check, so it works in any tree.
#
# `base_remote.py mainline` names the remote and the branch. The caller passes them in, because the
# script ships in builds that do not carry the shared scripts beside it.
#
# Every fact is computed from the target, never from HEAD. A snip commit at the target's tip is
# skipped, so the target is the commit under it. Snips in the range are left out of the count and
# the log, since they never land. A commit with the snip subject and a change is kept, and flagged.
#
# Auto-detects the project's tagging scheme from the latest tag:
#   - month  : vYYYY.M.N  where N is the Nth tag created in that month
#              (e.g. v2026.6.5 is the 5th release of June 2026, NOT a date)
#   - semver : vX.Y.Z      (bump recommendation is left to the caller)
#
# Output is line-oriented with @@SECTION markers; the consuming skill parses it.
# @@COMPONENT, present only with --component, repeats the path.
# @@COMPONENTS lists the component prefixes among the version tags reachable from the target, one per line.
# @@TARGET is the commit to tag, and @@TARGET_REF the ref it came from. @@HEAD_IS_TARGET says whether
# HEAD, past its own snips, is that commit. When it is not, @@HEAD_UNLANDED counts HEAD's commits the
# target cannot reach, and @@TREES_MATCH says whether the two trees are equal. @@FETCHED, @@FETCH_ERROR,
# @@MAINLINE_UPDATED, and @@LOCAL_AHEAD describe how fresh the mainline is.
# Tag names in @@LATEST_TAG, @@NEXT_TAG and @@NEXT_* carry the component prefix.
# This script never creates or pushes tags — it only reports.

set -euo pipefail

emit() { printf '%s\n' "$1"; }

die() {
  echo "error: $*" >&2
  exit 1
}

component=""
have_component=0
list_only=0
remote=""
branch=""
target_rev=""

while [ "$#" -gt 0 ]; do
  case "$1" in
    --component)
      [ "$#" -ge 2 ] || die "--component needs a path"
      component="$2"
      have_component=1
      shift 2
      ;;
    --component=*)
      component="${1#--component=}"
      have_component=1
      shift
      ;;
    --list-components)
      list_only=1
      shift
      ;;
    --remote | --branch | --target)
      [ "$#" -ge 2 ] && [ -n "$2" ] || die "$1 needs a value"
      case "$1" in
        --remote) remote="$2" ;;
        --branch) branch="$2" ;;
        --target) target_rev="$2" ;;
      esac
      shift 2
      ;;
    *)
      die "unknown argument: $1"
      ;;
  esac
done

[ "$list_only" -eq 0 ] || [ "$have_component" -eq 0 ] || die "--list-components takes no --component"
[ -n "$branch" ] || [ -n "$target_rev" ] \
  || die "name the mainline with --branch, and --remote when it has one (base_remote.py mainline prints both), or pass --target"
[ -z "$remote" ] || [ -n "$branch" ] || die "--remote needs --branch"

# Every path below is relative to the repo root, so git runs from there.
top=$(git rev-parse --show-toplevel 2>/dev/null) || die "not inside a git work tree"
cd "$top"

SNIP_SUBJECT="8< --- snip ---"

# A snip has one parent and the same tree as it, and its subject starts with the marker.
is_snip() {
  local commit="$1" subject parents
  subject=$(git log -1 --format=%s "$commit")
  [ "${subject#"$SNIP_SUBJECT"}" != "$subject" ] || return 1
  parents=$(git rev-list --parents -n1 "$commit" | wc -w)
  [ "$parents" -eq 2 ] || return 1
  [ "$(git rev-parse "$commit^{tree}")" = "$(git rev-parse "$commit^^{tree}")" ]
}

# Prints the first commit at or under REV that is not a snip, then the count of snips skipped.
past_snips() {
  local commit skipped=0
  commit=$(git rev-parse --verify --quiet "$1^{commit}") || return 1
  while is_snip "$commit"; do
    commit=$(git rev-parse "$commit^")
    skipped=$((skipped + 1))
  done
  printf '%s %s\n' "$commit" "$skipped"
}

fetched="none"
fetch_error=""
if [ -n "$remote" ]; then
  if fetch_out=$(git fetch --quiet "$remote" 2>&1); then
    fetched="true"
  else
    fetched="false"
    fetch_error=$(printf '%s\n' "$fetch_out" | grep -v '^warning:' | head -n1)
    [ -n "$fetch_error" ] || fetch_error="git fetch $remote failed"
  fi
  target_ref="refs/remotes/${remote}/${branch}"
elif [ -n "$branch" ]; then
  target_ref="refs/heads/${branch}"
else
  target_ref=""
fi

mainline_ref="$target_ref"
if [ -n "$target_rev" ]; then
  target_ref="$target_rev"
fi
read -r target skipped_snips < <(past_snips "$target_ref") \
  || die "cannot resolve '$target_ref' to a commit; check the mainline name, or fetch it"

head_sha=$(git rev-parse --verify --quiet HEAD^{commit}) || die "HEAD has no commits"
read -r head_past _ < <(past_snips HEAD)
head_is_target="false"
[ "$head_past" = "$target" ] && head_is_target="true"

# Component prefixes among the reachable version tags: apps/api for apps/api/v1.2.3. Tags that are
# not versions, such as docs/v1/notes, do not name a component.
components=$(git tag --merged "$target" -l '*/v[0-9]*' | sed -nE 's#/v[0-9][^/]*$##p' | LC_ALL=C sort -u)

emit_components() {
  if [ "$have_component" -eq 1 ]; then
    emit "@@COMPONENT"
    emit "$component"
  fi
  emit "@@COMPONENTS"
  if [ -n "$components" ]; then
    emit "$components"
  fi
}

if [ "$list_only" -eq 1 ]; then
  emit_components
  emit "@@END"
  exit 0
fi

tag_prefix=""
if [ "$have_component" -eq 1 ]; then
  while [ "${component%/}" != "$component" ]; do
    component="${component%/}"
  done

  # A tag name cannot hold a space, a glob character, "..", or an empty path segment. That also
  # makes the component safe to use as a --match glob below.
  git check-ref-format "refs/tags/${component}/v0" 2>/dev/null \
    || die "component '$component' is not a path that can prefix a tag name"
  git cat-file -e "${target}:${component}" 2>/dev/null \
    || die "component '$component' not found in the target ${target_ref}; give a path relative to the repo root"

  tag_prefix="${component}/"
fi

# Runs git with the component as the trailing pathspec, when there is one.
scoped() {
  if [ -n "$component" ]; then
    git "$@" -- "$component"
  else
    git "$@"
  fi
}

# The working tree can only change what is tagged when the tag goes on HEAD.
if [ "$head_is_target" = "true" ] && [ -n "$(scoped status --porcelain)" ]; then
  if [ -n "$component" ]; then
    die "working tree is dirty under $component; commit or stash changes first"
  fi
  die "working tree is dirty; commit or stash changes first"
fi

# Sets range_out to the non-snip commits of a log range, newest first. A commit with the snip
# subject and a change stays, and is added to snips_with_changes unless the first argument is
# --quiet. It runs in the current shell, never in $(...), so those variables survive.
snips_with_changes=""
range_out=""
range_commits() {
  local flag=1 commit subject
  if [ "$1" = "--quiet" ]; then
    flag=0
    shift
  fi
  range_out=""
  while IFS=$'\t' read -r commit subject; do
    [ -n "$commit" ] || continue
    if [ "${subject#"$SNIP_SUBJECT"}" != "$subject" ]; then
      if is_snip "$commit"; then
        continue
      fi
      [ "$flag" -eq 0 ] || snips_with_changes="${snips_with_changes}${commit}"$'\n'
    fi
    range_out="${range_out}${commit}"$'\n'
  done < <(scoped log --format='%H%x09%s' "$@")
}

count_lines() {
  printf '%s' "$1" | grep -c . || true
}

# One git call for the whole log, in the order given. Only snip subjects cost extra calls, above.
range_log() {
  [ -n "$1" ] || return 0
  printf '%s' "$1" | git log --no-walk=unsorted --stdin --format='%s%n%b---'
}

emit_target() {
  emit "@@TARGET"
  emit "$target"
  emit "@@TARGET_REF"
  emit "$target_ref"
  emit "@@SKIPPED_SNIPS"
  emit "$skipped_snips"
  emit "@@HEAD"
  emit "$head_sha"
  emit "@@HEAD_IS_TARGET"
  emit "$head_is_target"
  if [ "$head_is_target" = "false" ]; then
    emit "@@HEAD_UNLANDED"
    range_commits --quiet "${target}..${head_sha}"
    emit "$(count_lines "$range_out")"
    emit "@@TREES_MATCH"
    if git diff --quiet "$target" "$head_sha"; then emit "true"; else emit "false"; fi
  fi
  emit "@@FETCHED"
  emit "$fetched"
  if [ "$fetched" = "false" ]; then
    emit "@@FETCH_ERROR"
    emit "$fetch_error"
  fi
  if [ -n "$remote" ]; then
    emit "@@MAINLINE_UPDATED"
    updated=$(git reflog show -n1 --date=iso-strict --format=%gd "$mainline_ref" 2>/dev/null \
      | sed -nE 's/.*@\{(.*)\}$/\1/p')
    emit "${updated:-unknown}"
    emit "@@LOCAL_AHEAD"
    if git rev-parse --verify --quiet "refs/heads/${branch}" >/dev/null; then
      emit "$(git rev-list --count "${mainline_ref}..refs/heads/${branch}")"
    else
      emit "0"
    fi
  fi
}

emit_snips_with_changes() {
  if [ -n "$snips_with_changes" ]; then
    emit "@@SNIPS_WITH_CHANGES"
    printf '%s' "$snips_with_changes"
  fi
}

today=$(date +%Y-%m-%d)
year=$(date +%Y)
month=$((10#$(date +%m)))

# The exclude keeps a nested component's tags out, so apps/api does not take apps/api/sub/v9.0.0.
if [ -n "$tag_prefix" ]; then
  latest_tag=$(git describe --tags --abbrev=0 --match "${tag_prefix}v[0-9]*" \
    --exclude "${tag_prefix}*/*" "$target" 2>/dev/null) || latest_tag=""
else
  latest_tag=$(git describe --tags --abbrev=0 --match 'v[0-9]*' --match '[0-9]*' \
    --exclude '*/*' "$target" 2>/dev/null) || latest_tag=""
fi

# --- No tags yet: caller decides scheme and first tag ------------------------
if [ -z "$latest_tag" ]; then
  emit "@@NO_TAGS"
  emit "true"
  emit "@@TODAY"
  emit "$today"
  emit "@@YEAR"
  emit "$year"
  emit "@@MONTH"
  emit "$month"
  range_commits "$target"
  commits="$range_out"
  emit "@@COMMIT_COUNT"
  emit "$(count_lines "$commits")"
  emit_target
  emit_components
  emit_snips_with_changes
  emit "@@GIT_LOG"
  emit "$(range_log "$commits")"
  emit "@@END"
  exit 0
fi

range_commits "${latest_tag}..${target}"
commits="$range_out"
commit_count=$(count_lines "$commits")
if [ "$commit_count" -eq 0 ]; then
  if [ -n "$component" ]; then
    die "no commits under $component since ${latest_tag}; nothing to release"
  fi
  die "no commits since ${latest_tag}; nothing to release"
fi
git_log=$(range_log "$commits")

# Preserve a leading "v" prefix if the project uses one.
prefix=""
core="${latest_tag#"$tag_prefix"}"
if [ "${core:0:1}" = "v" ]; then
  prefix="v"
  core="${core#v}"
fi

# Scheme heuristic: a first component that looks like a calendar year (>=2000)
# means the month-based scheme; anything else is treated as semver.
first="${core%%.*}"
scheme="semver"
if [[ "$first" =~ ^[0-9]+$ ]] && [ "$first" -ge 2000 ]; then
  scheme="month"
fi

# --- Month-based scheme ------------------------------------------------------
if [ "$scheme" = "month" ]; then
  highest_serial=0
  ref_tag=""
  while IFS= read -r tag; do
    [ -z "$tag" ] && continue
    IFS='.' read -r ty tm ts <<< "${tag#"${tag_prefix}${prefix}"}"
    [[ "$ty" =~ ^[0-9]+$ && "$tm" =~ ^[0-9]+$ && "$ts" =~ ^[0-9]+$ ]] || continue
    if [ "$((10#$ty))" -eq "$year" ] && [ "$((10#$tm))" -eq "$month" ]; then
      s=$((10#$ts))
      if [ "$s" -ge "$highest_serial" ]; then
        highest_serial=$s
        ref_tag="$tag"
      fi
    fi
  done < <(git tag -l "${tag_prefix}${prefix}${year}.*")

  # Detect zero-padding from a representative tag (this month's, else the latest
  # tag overall). A segment is "padded" when a single-digit value is written
  # with a leading zero. Default to no padding when ambiguous, since some
  # tooling rejects zero-padded segments.
  padded="false"
  detect_from="${ref_tag:-$latest_tag}"
  IFS='.' read -r _dy dm ds <<< "${detect_from#"${tag_prefix}${prefix}"}"
  if { [ "${#dm}" -eq 2 ] && [ "$((10#$dm))" -lt 10 ]; } \
     || { [ -n "${ds:-}" ] && [ "${#ds}" -eq 2 ] && [ "$((10#$ds))" -lt 10 ]; }; then
    padded="true"
  fi

  next_serial=$((highest_serial + 1))
  if [ "$padded" = "true" ]; then
    next_tag=$(printf "%s%s%s.%02d.%02d" "$tag_prefix" "$prefix" "$year" "$month" "$next_serial")
  else
    next_tag=$(printf "%s%s%s.%d.%d" "$tag_prefix" "$prefix" "$year" "$month" "$next_serial")
  fi

  emit "@@SCHEME"
  emit "month"
  emit "@@LATEST_TAG"
  emit "$latest_tag"
  emit "@@PADDED"
  emit "$padded"
  emit "@@NEXT_TAG"
  emit "$next_tag"
  emit "@@TODAY"
  emit "$today"
  emit "@@COMMIT_COUNT"
  emit "$commit_count"
  emit_target
  emit_components
  emit_snips_with_changes
  emit "@@GIT_LOG"
  emit "$git_log"
  emit "@@END"
  exit 0
fi

# --- Semver scheme -----------------------------------------------------------
IFS='.' read -r maj min pat <<< "$core"
pat="${pat%%-*}"   # drop prerelease suffix, e.g. 1.2.3-rc1
pat="${pat%%+*}"   # drop build metadata, e.g. 1.2.3+build
for part in "$maj" "${min:-0}" "${pat:-0}"; do
  [[ "$part" =~ ^[0-9]+$ ]] \
    || die "latest tag ${latest_tag} is not a version; expected ${tag_prefix}[v]MAJOR.MINOR.PATCH"
done
maj=$((10#${maj:-0}))
min=$((10#${min:-0}))
pat=$((10#${pat:-0}))

emit "@@SCHEME"
emit "semver"
emit "@@LATEST_TAG"
emit "$latest_tag"
emit "@@NEXT_MAJOR"
emit "${tag_prefix}${prefix}$((maj + 1)).0.0"
emit "@@NEXT_MINOR"
emit "${tag_prefix}${prefix}${maj}.$((min + 1)).0"
emit "@@NEXT_PATCH"
emit "${tag_prefix}${prefix}${maj}.${min}.$((pat + 1))"
emit "@@TODAY"
emit "$today"
emit "@@COMMIT_COUNT"
emit "$commit_count"
emit_target
emit_components
emit_snips_with_changes
emit "@@GIT_LOG"
emit "$git_log"
emit "@@END"
