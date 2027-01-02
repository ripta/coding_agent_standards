"""Cross-file checks on the standards' own prose.

Each test pins a fact one file states about another: a path that must exist, a script
subcommand that must be defined, a vocabulary two files must agree on. Judgment about whether a
rule is still right stays with audits and the reviewer agent.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import baseline_snapshot
import pytest
import yaml
from heading_citations import RUN_DOCS, headings_of, prose_lines, unresolved_citations

ROOT = Path(__file__).resolve().parents[1]
CLAUDE = ROOT / "claude"
SCRIPTS = CLAUDE / "scripts"

INSTRUCTION_DIRS = (
    "agents", "commands", "skills", "rules", "project-management", "knowledge", "hooks",
    "practices", "languages", "profiles", "personas",
)
INSTRUCTION_FILES = sorted(p for d in INSTRUCTION_DIRS for p in (CLAUDE / d).rglob("*.md"))

SPAN = re.compile(r"`([^`\n]+)`")

# Claude Code's model aliases. A dated model ID goes stale at the next release.
MODEL_ALIASES = {"opus", "sonnet", "haiku", "opusplan", "inherit"}


def rel(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def spans(path: Path):
    """Yield (line number, content) for each inline code span outside fences."""
    for number, line in prose_lines(path):
        for match in SPAN.finditer(line):
            yield number, match.group(1)


def frontmatter(path: Path) -> dict:
    text = path.read_text()
    if not text.startswith("---\n"):
        return {}
    end = text.index("\n---\n", 4)
    return yaml.safe_load(text[4:end]) or {}


# -- paths ----------------------------------------------------------------------------------

PATH_PREFIXES = (
    "claude/", "rules/", "project-management/", "skills/", "agents/", "commands/", "hooks/",
    "scripts/", "knowledge/", "practices/", "languages/", "profiles/", "settings/", "types/",
    "bugs/", "vale/", "rumdl/", "personas/",
)
PLUGIN_ROOT = re.compile(r"^\$\{CLAUDE_PLUGIN_ROOT\}/|^\$\{CLAUDE_SKILL_DIR\}/\.\./\.\./")
SKILL_DIR = re.compile(r"^\$\{CLAUDE_SKILL_DIR\}/")


def unresolved_paths(path: Path):
    for number, content in spans(path):
        candidate = PLUGIN_ROOT.sub("claude/", content)
        candidate = SKILL_DIR.sub(f"{rel(path.parent)}/", candidate).rstrip(".,:;)")
        if not candidate.startswith(PATH_PREFIXES) or re.search(r"[<>*{}$\s]", candidate):
            continue
        roots = (ROOT, CLAUDE, path.parent, CLAUDE / "knowledge" / "templates" / "wiki")
        if not any((root / candidate).exists() for root in roots):
            yield f"{rel(path)}:{number}: {content}"


@pytest.mark.parametrize("path", INSTRUCTION_FILES, ids=rel)
def test_quoted_paths_resolve(path: Path) -> None:
    assert list(unresolved_paths(path)) == []


def test_a_bare_lens_path_is_checked_and_a_plugin_root_path_resolves(tmp_path: Path) -> None:
    doc = tmp_path / "skill.md"
    doc.write_text("Read `personas/roles/ghost.md` and `${CLAUDE_PLUGIN_ROOT}/personas/README.md`.\n")
    unresolved = list(unresolved_paths(doc))
    assert len(unresolved) == 1 and "roles/ghost.md" in unresolved[0]


# The plugin, the Codex bundle, and an OpenCode snapshot all ship `claude/` as their root. A
# `claude/rules/x.md` citation resolves in this checkout, so the check above passes it, but it
# points at nothing once installed. A line that says the path is in the coding standards repo means
# the checkout on purpose.

CHECKOUT_PATH = re.compile(r"^claude/[A-Za-z0-9_]")


def checkout_paths(path: Path):
    for number, line in prose_lines(path):
        if "coding standards repo" in line:
            continue
        for match in SPAN.finditer(line):
            if CHECKOUT_PATH.match(match.group(1)):
                yield f"{rel(path)}:{number}: {match.group(1)}"


@pytest.mark.parametrize("path", INSTRUCTION_FILES, ids=rel)
def test_shipped_paths_are_cited_from_the_plugin_root(path: Path) -> None:
    assert list(checkout_paths(path)) == [], (
        "cite the path from the plugin root, such as `rules/work-discipline.md`, "
        "or say it is in the coding standards repo"
    )


# -- script commands ------------------------------------------------------------------------

SCRIPT_CALL = re.compile(
    r"\b(proposals|detect_era|pr_watch|batch_plan|land_batch|branch_sweep|dependabot_sweep|ci_metrics|update_profile|guardian_rules|obsidian2md|coordination|personas|snips)\.py(?: ([a-z][a-z-]*))?((?: --[a-z][a-z-]*)*)"
)


def script_help(script: str, subcommand: str | None) -> str:
    args = [sys.executable, str(SCRIPTS / f"{script}.py")]
    if subcommand:
        args.append(subcommand)
    result = subprocess.run([*args, "--help"], capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else ""


def script_calls():
    seen = set()
    for path in INSTRUCTION_FILES:
        for number, line in prose_lines(path):
            for match in SCRIPT_CALL.finditer(line):
                script, subcommand, flags = match.groups()
                if script == "detect_era":
                    flags = f" {subcommand}{flags}" if subcommand and subcommand.startswith("--") else flags
                    subcommand = None
                key = (script, subcommand, flags)
                if key not in seen:
                    seen.add(key)
                    yield pytest.param(script, subcommand, flags.split(), id=f"{rel(path)}:{number}")


@pytest.mark.parametrize(("script", "subcommand", "flags"), list(script_calls()))
def test_named_script_commands_exist(script: str, subcommand: str | None, flags: list[str]) -> None:
    help_text = script_help(script, subcommand)
    assert help_text, f"{script}.py {subcommand or ''} is not a command"
    for flag in flags:
        assert flag in help_text, f"{script}.py {subcommand or ''} has no {flag}"


# -- frontmatter ----------------------------------------------------------------------------

SKILLS = sorted(CLAUDE.glob("skills/*/SKILL.md"))
AGENTS = sorted(CLAUDE.glob("agents/*.md"))
COMMANDS = sorted(CLAUDE.glob("commands/*.md"))


@pytest.mark.parametrize("path", SKILLS + AGENTS + COMMANDS, ids=rel)
def test_frontmatter_parses_and_describes(path: Path) -> None:
    meta = frontmatter(path)
    assert isinstance(meta.get("description"), str) and meta["description"].strip()
    if "model" in meta:
        assert meta["model"] in MODEL_ALIASES


@pytest.mark.parametrize("path", SKILLS + AGENTS, ids=rel)
def test_name_matches_its_file(path: Path) -> None:
    expected = path.parent.name if path.name == "SKILL.md" else path.stem
    assert frontmatter(path).get("name") == expected


@pytest.mark.parametrize("path", COMMANDS + SKILLS, ids=rel)
def test_arguments_come_with_a_hint(path: Path) -> None:
    if "$ARGUMENTS" not in path.read_text():
        return
    meta = frontmatter(path)
    assert "argument-hint" in meta or path.name == "SKILL.md"


# -- shell discipline -----------------------------------------------------------------------

COMMAND_WORDS = (
    "awk", "cat", "cd", "echo", "find", "gcloud", "gh", "git", "grep", "ls", "make", "node",
    "python3", "rm", "rumdl", "sed", "uv", "uvx", "vale",
)
CHAIN = re.compile(r" (&&|\|\||\||;) ")


@pytest.mark.parametrize("path", INSTRUCTION_FILES, ids=rel)
def test_inline_commands_are_not_chained(path: Path) -> None:
    chained = [
        f"{rel(path)}:{number}: {content}"
        for number, content in spans(path)
        if content.split(" ", 1)[0] in COMMAND_WORDS and CHAIN.search(content)
    ]
    assert chained == [], "rules/shell-discipline.md forbids chaining in one invocation"


# -- the base repo's remote -----------------------------------------------------------------
#
# In a fork checkout `origin` is the user's fork, and the repo PRs land in is usually `upstream`.
# An instruction that reads the base repo, its default branch, or a PR from `origin` then works on
# the fork. `pr_watch.py preflight` names the right remote as `remotes.mainline`.
#
# This catches a skill that goes back to reading `origin` by one of these commands. It cannot catch
# prose that names `origin` some other way.

ORIGIN_AS_BASE = re.compile(
    r"git remote get-url origin|refs/remotes/origin/HEAD|git fetch origin|origin/<baseRefName>"
)


@pytest.mark.parametrize("path", INSTRUCTION_FILES, ids=rel)
def test_the_base_repo_is_not_read_from_origin(path: Path) -> None:
    found = [
        f"{rel(path)}:{number}: {content}"
        for number, content in spans(path)
        if ORIGIN_AS_BASE.search(content)
    ]
    assert found == [], "read the base repo's remote from `pr_watch.py preflight`'s `remotes.mainline`"


# -- agent branch commands ------------------------------------------------------------------
#
# These run the commands the skills and rules document against a throwaway origin. A text match
# could not show where a push lands, or that a lease still binds once the refspec is spelled out.
#
# The fixture is the setup that reroutes a push: `push.default=upstream`, and a branch tracking
# the mainline. A branch started from a remote-tracking ref gets that tracking by default, and a
# refspec with no colon then goes to the upstream instead of the branch's own name.

BRANCH = "agent/topic/batch"


def documented(prefix: str, needle: str) -> list[tuple[str, str]]:
    return [
        (f"{rel(path)}:{number}", content)
        for path in INSTRUCTION_FILES
        for number, content in spans(path)
        if content.startswith(prefix) and needle in content and "--delete" not in content
    ]


FIRST_PUSHES = documented("git push -u", "<branch>")

# The test clone has one remote, so the remote a branch pushes to is `origin`. In a fork checkout the
# skills push to the fork instead, but the refspec must still land on the branch.
PUSH_REMOTE = {"<push-remote>": "origin"}


def fill(command: str, **values: str) -> list[str]:
    for placeholder, value in {**PUSH_REMOTE, **{f"<{k}>": v for k, v in values.items()}}.items():
        command = command.replace(placeholder, value)
    return shlex.split(command)[1:]
LEASE_PUSHES = documented("git push --force-with-lease", "<branch>")
WORKTREE_ADDS = documented("git worktree add", " -b ")


def run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(cwd),
        "XDG_CONFIG_HOME": str(cwd),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }

    return subprocess.run(["git", *args], cwd=cwd, env=env, check=check, capture_output=True, text=True)


def remote_head(origin: Path, branch: str) -> str:
    return run_git(origin, "for-each-ref", "--format=%(objectname)", f"refs/heads/{branch}").stdout.strip()


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    origin = tmp_path / "origin.git"
    origin.mkdir()
    run_git(origin, "init", "-q", "--bare", "-b", "main")

    work = tmp_path / "work"
    work.mkdir()
    run_git(work, "init", "-q", "-b", "main")
    run_git(work, "remote", "add", "origin", str(origin))
    run_git(work, "config", "push.default", "upstream")
    run_git(work, "commit", "-q", "--allow-empty", "-m", "base")
    run_git(work, "push", "-q", "origin", "refs/heads/main:refs/heads/main")

    return work


def branch_tracking_mainline(work: Path) -> None:
    run_git(work, "checkout", "-q", "-b", BRANCH, "--track", "origin/main")
    run_git(work, "commit", "-q", "--allow-empty", "-m", "batch")


def test_the_scan_finds_each_kind_of_command() -> None:
    assert FIRST_PUSHES and LEASE_PUSHES and WORKTREE_ADDS


@pytest.mark.parametrize("where,command", FIRST_PUSHES, ids=[w for w, _ in FIRST_PUSHES])
def test_first_push_lands_on_the_branch_not_its_upstream(clone: Path, where: str, command: str) -> None:
    """Catches a documented push that advances the mainline. Says nothing of a server's rules."""
    origin = clone.parent / "origin.git"
    mainline = remote_head(origin, "main")
    branch_tracking_mainline(clone)

    run_git(clone, *fill(command, branch=BRANCH))

    assert remote_head(origin, "main") == mainline
    assert remote_head(origin, BRANCH) == run_git(clone, "rev-parse", "HEAD").stdout.strip()


@pytest.mark.parametrize("where,command", LEASE_PUSHES, ids=[w for w, _ in LEASE_PUSHES])
def test_lease_push_lands_on_the_branch_and_stays_pinned(clone: Path, where: str, command: str) -> None:
    """Catches a rebase push that reaches the mainline, or a refspec that stops the lease binding."""
    origin = clone.parent / "origin.git"
    mainline = remote_head(origin, "main")
    branch_tracking_mainline(clone)
    run_git(clone, "push", "-q", "origin", f"refs/heads/{BRANCH}:refs/heads/{BRANCH}")
    pushed = remote_head(origin, BRANCH)
    run_git(clone, "commit", "-q", "--amend", "--allow-empty", "-m", "rebased")

    def args(sha: str) -> list[str]:
        return fill(command, branch=BRANCH, sha=sha)

    assert run_git(clone, *args(mainline), check=False).returncode != 0
    assert remote_head(origin, BRANCH) == pushed

    run_git(clone, *args(pushed))

    assert remote_head(origin, "main") == mainline
    assert remote_head(origin, BRANCH) == run_git(clone, "rev-parse", "HEAD").stdout.strip()


@pytest.mark.parametrize("where,command", WORKTREE_ADDS, ids=[w for w, _ in WORKTREE_ADDS])
def test_new_worktree_branch_tracks_nothing(clone: Path, where: str, command: str) -> None:
    """Catches a branch that inherits the mainline as its upstream from a remote-tracking start."""
    words = shlex.split(re.sub(r"<[^>]+>", "x", command))
    words[-1] = "origin/main"
    branch = words[words.index("-b") + 1]

    run_git(clone, *words[1:])

    assert run_git(clone, "config", f"branch.{branch}.merge", check=False).stdout == ""


# -- Makefile vocabulary --------------------------------------------------------------------

VERBS = ("build", "check", "clean", "fix", "fmt", "lint", "test")
SYNONYMS = {"format", "tests", "typecheck"}
MAKE_TARGET = re.compile(r"^make ([a-z0-9][a-z0-9-]*)")


@pytest.mark.parametrize("path", INSTRUCTION_FILES, ids=rel)
def test_make_targets_follow_the_vocabulary(path: Path) -> None:
    wrong = []
    for number, content in spans(path):
        match = MAKE_TARGET.match(content)
        if not match:
            continue
        target = match.group(1)
        first, last = target.split("-")[0], target.split("-")[-1]
        reversed_form = last in VERBS and first not in VERBS + ("update", "install")
        if target in SYNONYMS or ("-" in target and reversed_form):
            wrong.append(f"{rel(path)}:{number}: {content}")
    assert wrong == [], "practices/makefile.md names variants <verb>-<component>"


# -- vocabularies ---------------------------------------------------------------------------


def tracking_vocabulary(artifact: str) -> set[str]:
    text = (CLAUDE / "project-management" / "tracking.md").read_text()
    section = text.split("## Status Vocabularies", 1)[1].split("\n## ", 1)[0]
    bullet = re.search(rf"^- {artifact} use .*?(?=^- |^\s*$)", section, re.M | re.S)
    assert bullet, f"tracking.md has no {artifact} vocabulary"
    return set(re.findall(r"`([^`]+)`", bullet.group(0)))


def test_milestone_vocabulary_matches_the_checker() -> None:
    sys.path.insert(0, str(SCRIPTS))
    import proposals

    assert tracking_vocabulary("Proposal milestones") == proposals.MILESTONE_STATUSES


def test_proposal_vocabulary_covers_the_checker() -> None:
    sys.path.insert(0, str(SCRIPTS))
    import proposals

    used = proposals.NOT_LIVE | proposals.STOPPED | proposals.FROZEN_STATUSES
    assert used <= tracking_vocabulary("Proposals")


def test_bug_closed_statuses_match_the_checker() -> None:
    """Catches a closed bug status that the candidates report still reads as open, or one it invents."""
    sys.path.insert(0, str(SCRIPTS))
    import proposals

    still_open = {"open", "accepted", "proposed"}
    assert proposals.BUG_CLOSED_STATUSES - {"closed"} == tracking_vocabulary("Bugs") - still_open


def test_adr_impact_names_only_adr_statuses() -> None:
    text = (CLAUDE / "agents" / "adr-impact.md").read_text()
    statuses = text.split("Statuses:", 1)[1].split("\n\n", 2)[1]
    named = {
        word.lower()
        for line in statuses.splitlines()
        if line.startswith("- ")
        for word in re.findall(r"[A-Za-z]+", line.split(":", 1)[0])
        if word.lower() not in {"or", "in", "full", "part"}
    }
    assert named <= tracking_vocabulary("ADRs")


@pytest.mark.parametrize("skill", ["bug-triage", "bug-sweep"])
def test_bug_skills_set_only_bug_statuses(skill: str) -> None:
    text = (CLAUDE / "skills" / skill / "SKILL.md").read_text()
    named = set(re.findall(r"(?:[Ss]tatus(?:es)?|row|both) (?:to|back to) `([a-z-]+)", text))
    assert named, f"{skill} names no status it sets"
    assert named <= tracking_vocabulary("Bugs")


IDEA_STATUS_SET = re.compile(
    r"(?:\b(?:written|[Ww]rite\s+(?:it|each\s+idea))(?:\s+to\s+the\s+ideas\s+file)?\s+as"
    r"|[Rr]ecord\s+the\s+idea\s+as"
    r"|[Mm]ark\s+(?:the\s+rest|each\s+idea\s+it\s+asked\s+about)"
    r"|[Tt]he\s+status\s+is(?:\s+`[a-z-]+`\s+or)?)\s+`([a-z-]+)`"
)


def idea_statuses_set(text: str) -> set[str]:
    return set(IDEA_STATUS_SET.findall(text))


def test_idea_intake_sets_exactly_the_idea_statuses() -> None:
    """Catches idea-intake writing a status tracking.md does not define, or ignoring one it does."""
    named = idea_statuses_set((CLAUDE / "skills" / "idea-intake" / "SKILL.md").read_text())
    assert named == tracking_vocabulary("Ideas")


def test_an_undefined_idea_status_is_found() -> None:
    named = idea_statuses_set(
        "Write it as `pending`. The status is `parked`. Mark the rest\n`unclear`. It counts as `planned`."
    )
    assert named == {"pending", "parked", "unclear"}
    assert named - tracking_vocabulary("Ideas") == {"pending", "parked"}


@pytest.mark.parametrize(
    "path", sorted(p for p in (ROOT / "bugs").glob("*.md") if p.name != "index.md"), ids=rel
)
def test_bug_files_use_bug_statuses(path: Path) -> None:
    status = re.search(r"^\*\*Status:\*\* *([a-z-]+)", path.read_text(), re.M)
    assert status, f"{rel(path)} has no **Status:** line"
    assert status.group(1) in tracking_vocabulary("Bugs")


# -- retired wordings -----------------------------------------------------------------------
#
# When a doc redefines a term, the files that restated the old meaning drift unless someone finds
# them. Each entry pins one retired meaning, and names the doc and section that own the current one.
# Add an entry in the commit that changes a definition. Matching spans line breaks, since prose
# wraps.

RETIRED_WORDINGS = (
    (
        re.compile(
            r"supersed\w*[^.]{0,40}?\bwhen\b[^.]{0,40}?"
            r"\b(?:reasons?\s+no\s+longer\s+holds?|does\s+not|do\s+not)\b"
        ),
        'project-management/design.md "Changing an Accepted ADR": a part whose reason failed is struck by '
        "an amendment. A superseding ADR replaces the decision, for a new reason",
    ),
)


def retired_wordings(path: Path):
    lines = list(prose_lines(path))
    text = "\n".join(line for _, line in lines)
    for pattern, owner in RETIRED_WORDINGS:
        for match in pattern.finditer(text):
            number = lines[text.count("\n", 0, match.start())][0]
            yield f"{rel(path)}:{number}: {' '.join(match.group(0).split())} (see {owner})"


@pytest.mark.parametrize("path", INSTRUCTION_FILES, ids=rel)
def test_retired_wordings_are_gone(path: Path) -> None:
    assert list(retired_wordings(path)) == []


# -- the check scope section ----------------------------------------------------------------
#
# `practices/check-scope.md` holds the risk heuristic that picks how much of a suite to run. It
# loads on demand, so a file that tells a run to check its work names both the section and the
# file. No file keeps a fixed "run everything" rule. The list holds the files that point there so
# far. It is a list of paths, and each caller added later joins it.

CHECK_SCOPE_HEADING = "Choosing the Check Scope"
CHECK_SCOPE_CALLERS = (
    "practices/code-review.md",
    "practices/testing.md",
    "agents/implementer.md",
    "commands/work-on.md",
    "commands/work-queue.md",
    "skills/bug-sweep/SKILL.md",
    "skills/bug-triage/SKILL.md",
)


CHECK_SCOPE_FILE = "practices/check-scope.md"


def test_the_check_scope_section_exists() -> None:
    headings = [line for line in (CLAUDE / CHECK_SCOPE_FILE).read_text().splitlines() if line.startswith("#")]
    assert any(line.lstrip("# ") == CHECK_SCOPE_HEADING for line in headings)


@pytest.mark.parametrize("caller", CHECK_SCOPE_CALLERS)
def test_check_scope_callers_name_the_section(caller: str) -> None:
    text = " ".join((CLAUDE / caller).read_text().split())
    assert f'"{CHECK_SCOPE_HEADING}"' in text, f"{caller} does not name the section {CHECK_SCOPE_HEADING!r}"
    assert f"`{CHECK_SCOPE_FILE}`" in text, f"{caller} does not name the file {CHECK_SCOPE_FILE}"


# -- the memory sweep's rules ----------------------------------------------------------------
#
# `practices/memory-sweep-rules.md` holds the thresholds and the promotion rules. No hook names it,
# so the command that applies them and the always-loaded text must each point there.

MEMORY_SWEEP_FILE = "practices/memory-sweep-rules.md"


@pytest.mark.parametrize("heading", ["Thresholds", "Homes and Promotion"])
def test_the_memory_sweep_command_cites_its_rules(heading: str) -> None:
    """Catches a sweep left without its rules. It cannot show that a session reads them."""
    text = " ".join((CLAUDE / "commands" / "memory-sweep.md").read_text().split())

    assert heading in headings_of(CLAUDE, MEMORY_SWEEP_FILE)
    assert f'"{heading}"' in text, f"memory-sweep.md does not name the section {heading!r}"
    path = f"`${{CLAUDE_PLUGIN_ROOT}}/{MEMORY_SWEEP_FILE}`"
    assert path in text, f"memory-sweep.md does not name {MEMORY_SWEEP_FILE}"


@pytest.mark.parametrize("source", ["rules/memory.md", "profiles/baseline.md"])
def test_the_baseline_points_at_the_memory_sweep_rules(source: str) -> None:
    """Catches a session with no route to the moved rules, such as a promotion outside a sweep."""
    assert f"{MEMORY_SWEEP_FILE}`" in (CLAUDE / source).read_text(), f"{source} does not name {MEMORY_SWEEP_FILE}"


# -- agent branch procedure ------------------------------------------------------------------
#
# `practices/agent-branches.md` holds the procedure for naming and deleting an agent-owned branch and
# for dropping snips. No hook names it, so each file that uses the procedure must point there. The
# markers find those files, so a new one is checked without joining a list.

AGENT_BRANCHES_FILE = "practices/agent-branches.md"
AGENT_BRANCHES_MARKERS = {
    "branches.prefix": "Naming a Branch",
    "git branch -D": "Deleting a Merged Branch",
    "snips.py": "Dropping Snips",
}


def flat(path: Path) -> str:
    return " ".join(path.read_text().split())


AGENT_BRANCHES_USERS = sorted(
    {
        (path.relative_to(CLAUDE).as_posix(), heading)
        for path in INSTRUCTION_FILES
        if path != CLAUDE / AGENT_BRANCHES_FILE
        for marker, heading in AGENT_BRANCHES_MARKERS.items()
        if marker in flat(path)
    }
    # These use a moved rule without a marker.
    | {
        ("rules/git-workflow.md", "Dropping Snips"),
        ("project-management/runs.md", "Parallel Row Branches"),
    }
)


@pytest.mark.parametrize(("user", "heading"), AGENT_BRANCHES_USERS)
def test_users_of_the_agent_branch_procedure_cite_it(user: str, heading: str) -> None:
    """Catches a file whose only citation is left on git-workflow.md, which does not hold the text.

    The check reads each file as a whole, so it misses a stale citation beside a correct one."""
    text = flat(CLAUDE / user)

    assert heading in headings_of(CLAUDE, AGENT_BRANCHES_FILE)
    assert f'"{heading}"' in text, f"{user} does not name the section {heading!r}"
    assert f"{AGENT_BRANCHES_FILE}`" in text, f"{user} does not name {AGENT_BRANCHES_FILE}"


def test_the_agent_branch_markers_find_the_skills_that_use_them() -> None:
    """Catches a marker that stops matching, which would leave the check above with nothing to check."""
    for skill in ("land-branch", "merge-fix-loop"):
        for heading in AGENT_BRANCHES_MARKERS.values():
            assert (f"skills/{skill}/SKILL.md", heading) in AGENT_BRANCHES_USERS


@pytest.mark.parametrize("source", ["rules/git-workflow.md", "profiles/baseline.md"])
def test_the_baseline_points_at_the_agent_branch_procedure(source: str) -> None:
    """Catches a session with no skill loaded having no route to the procedure."""
    assert f"{AGENT_BRANCHES_FILE}`" in (CLAUDE / source).read_text(), f"{source} does not name {AGENT_BRANCHES_FILE}"


# -- heading citations ----------------------------------------------------------------------
#
# The two run commands hold steps and cite the rules by heading, so a renamed heading leaves a step
# with no rule behind it. Every citation that names the run doc or either command must resolve, and so
# must every citation those three files make.
#
# A citation of the three can sit in any markdown in the repo, so the scan covers all of it. A closed
# bug file is the one exception. It records the repo as it was when the bug closed, and may name a
# heading that has since gone.


def markdown_sources(root: Path) -> list[Path]:
    """Return each markdown file git tracks, plus each new one it does not ignore."""
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.md"],
        capture_output=True, text=True, check=True,
    ).stdout
    return sorted(root / name for name in set(listed.split("\0")) if name and (root / name).is_file())


def closed_bug_statuses() -> set[str]:
    text = (CLAUDE / "project-management" / "tracking.md").read_text()
    return set(SPAN.findall(re.search(r"^(.*) close a bug\.", text, re.M).group(1)))


def is_closed_bug(root: Path, path: Path) -> bool:
    if path.parent != root / "bugs":
        return False
    status = re.search(r"^\*\*Status:\*\* *([a-z-]+)", path.read_text(), re.M)
    return bool(status) and status.group(1) in closed_bug_statuses()


LIVE_MARKDOWN = [path for path in markdown_sources(ROOT) if not is_closed_bug(ROOT, path)]


@pytest.mark.parametrize("path", LIVE_MARKDOWN, ids=rel)
def test_heading_citations_of_and_by_the_run_docs_resolve(path: Path) -> None:
    name = Path(os.path.relpath(path, CLAUDE)).as_posix()
    assert list(unresolved_citations(CLAUDE, name, RUN_DOCS)) == []


def test_the_heading_scan_reaches_the_markdown_outside_the_instructions() -> None:
    """Catches the source list narrowing, which would leave a live citation outside it unchecked."""
    scanned = {rel(path) for path in LIVE_MARKDOWN}
    assert {
        "README.md",
        "CLAUDE.md",
        "bugs/index.md",
        ".opencode/commands/convert-to-opencode.md",
        "codex/skills/expand-lore-wiki/SKILL.md",
        "claude/settings/README.md",
    } <= scanned
    assert {rel(path) for path in INSTRUCTION_FILES} <= scanned


@pytest.mark.parametrize("status, closed", [
    ("open", False),
    ("fixed 2026-01-02", True),
    ("not-reproducible", True),
    ("by-design", True),
    ("wont-fix", True),
])
def test_only_a_closed_bug_file_is_historical(tmp_path: Path, status: str, closed: bool) -> None:
    """Catches an open bug dropping out of the heading scan, or a closed one failing it."""
    (tmp_path / "bugs").mkdir()
    bug = tmp_path / "bugs" / "20260101-a-bug.md"
    bug.write_text(f"# A bug\n\n**Status:** {status}\n")
    assert is_closed_bug(tmp_path, bug) is closed

    elsewhere = tmp_path / "notes.md"
    elsewhere.write_text(bug.read_text())
    assert is_closed_bug(tmp_path, elsewhere) is False


@pytest.mark.parametrize("span", ["claude/rules/cited.md", "cited.md"])
def test_a_citation_from_outside_the_plugin_root_is_checked(tmp_path: Path, span: str) -> None:
    """Catches a repo-relative citation resolving only while the plugin root is named `claude`."""
    root = tmp_path / "standards"
    (root / "rules").mkdir(parents=True)
    (root / "rules" / "cited.md").write_text(CITED)
    (tmp_path / "bug.md").write_text(f'See `{span}` "Gone Heading".\n')

    problems = list(unresolved_citations(root, "../bug.md", ("rules/cited.md",)))

    assert problems == ['../bug.md: rules/cited.md has no heading "Gone Heading"']


CITED = "# Cited\n\n## 1. Real Heading\n\n```\n## Fenced\n```\n"


@pytest.mark.parametrize("citing", [
    'Follow `cited.md` "{}" first.',
    'Follow `${{CLAUDE_PLUGIN_ROOT}}/rules/cited.md`\n"{}" first.',
    'Follow "{}" in `cited.md`.',
    'Follow the "{}" section of `cited.md`.',
    'See `cited.md` "Cited", "Real Heading", and "{}".',
    'Read "{}" and "Real Heading" in `cited.md`.',
    'Read `cited.md`. Apply what its "{}" names.',
    'Wraps `/work-on`. Obey that command\'s "{}".',
    '## Own\n\nAs "{}" says.',
    'They live in `cited.md`, under "{}".',
    "The `helper` agent's \"{}\" contract says so.",
], ids=["file-first", "rooted", "file-after", "section-of", "list-after-file", "list-before-file", "its",
        "that-commands", "same-file", "under", "agent"])
def test_a_dangling_citation_is_reported_in_each_form(tmp_path: Path, citing: str) -> None:
    """Catches the parser losing one citation form, which would let that form dangle unseen."""
    (tmp_path / "rules").mkdir()
    (tmp_path / "commands").mkdir()
    (tmp_path / "agents").mkdir()
    (tmp_path / "rules" / "cited.md").write_text(CITED)
    (tmp_path / "agents" / "helper.md").write_text(CITED)
    (tmp_path / "commands" / "work-on.md").write_text(CITED)
    target = "commands/citing.md"
    heading = "Own" if citing.startswith("## Own") else "Real Heading"

    (tmp_path / target).write_text(citing.format(heading) + "\n")
    assert list(unresolved_citations(tmp_path, target, (target,))) == []

    for dangling in ("Gone Heading", "Fenced"):
        (tmp_path / target).write_text(citing.format(dangling) + "\n")
        problems = list(unresolved_citations(tmp_path, target, (target,)))
        assert len(problems) == 1 and f'"{dangling}"' in problems[0], problems


def test_a_citation_of_a_run_doc_is_checked_from_any_file(tmp_path: Path) -> None:
    """Catches the first direction: a heading renamed in a run doc while another doc still cites it."""
    (tmp_path / "commands").mkdir()
    (tmp_path / "commands" / "work-on.md").write_text(CITED)
    (tmp_path / "other.md").write_text('See `commands/work-on.md` "Gone Heading". It quotes "A word" too.\n')

    problems = list(unresolved_citations(tmp_path, "other.md", ("commands/work-on.md",)))

    assert problems == ['other.md: commands/work-on.md has no heading "Gone Heading"']


def test_a_quoted_phrase_after_a_sentence_about_something_else_is_not_a_citation(tmp_path: Path) -> None:
    """Catches "its" reaching back to a run doc for quoted words that are no heading."""
    (tmp_path / "commands").mkdir()
    (tmp_path / "commands" / "work-on.md").write_text(CITED)
    (tmp_path / "bug.md").write_text('`/work-on` ran. A summary came. Its "pending tasks" and "next step" are wrong.\n')

    assert list(unresolved_citations(tmp_path, "bug.md", ("commands/work-on.md",))) == []


# -- the coordination protocol --------------------------------------------------------------
#
# `project-management/coordination.md` cites `guardian.md` by section for each rule the two share,
# so the two documents cannot drift apart. Each cited section must exist, and `guardian.md` must
# link back to the protocol. `/coordinate` cites the same sections, and `guardian.md` and
# `rules/guardian-requests.md` cite the protocol's sections back.

GUARDIAN_FILE = "project-management/guardian.md"
COORDINATION_FILE = "project-management/coordination.md"
COORDINATION_CITED_HEADINGS = (
    "Starting",
    "Handling a Request",
    "Rules",
    "Hooks",
    "Discovery Today",
    "Requests From a Coordinator",
)
COORDINATE_FILE = "commands/coordinate.md"
GUARDIAN_REQUESTS_FILE = "rules/guardian-requests.md"
COORDINATION_HEADINGS_CITED_BY_GUARDIAN = ("Fixes", "Closing", "The closing report")


@pytest.mark.parametrize("heading", COORDINATION_CITED_HEADINGS)
def test_coordination_cited_guardian_sections_exist(heading: str) -> None:
    headings = [line.lstrip("# ") for line in (CLAUDE / GUARDIAN_FILE).read_text().splitlines() if line.startswith("#")]
    assert heading in headings, f"{GUARDIAN_FILE} has no section {heading!r}"


@pytest.mark.parametrize("heading", COORDINATION_CITED_HEADINGS)
def test_coordination_names_each_cited_guardian_section(heading: str) -> None:
    text = " ".join((CLAUDE / COORDINATION_FILE).read_text().split())
    assert f'`guardian.md` "{heading}"' in text, f"{COORDINATION_FILE} does not cite {GUARDIAN_FILE} {heading!r}"


def test_coordinate_cites_guardian_sections_that_exist() -> None:
    text = " ".join((CLAUDE / COORDINATE_FILE).read_text().split())
    headings = [line.lstrip("# ") for line in (CLAUDE / GUARDIAN_FILE).read_text().splitlines() if line.startswith("#")]
    cited = re.findall(r'`guardian\.md` "([^"]+)"', text)
    assert cited, f"{COORDINATE_FILE} cites no {GUARDIAN_FILE} section"
    for heading in cited:
        assert heading in headings, f"{COORDINATE_FILE} cites {GUARDIAN_FILE} {heading!r}, which does not exist"
    assert 'guardian.md` "Requests From a Coordinator"' in text


def test_guardian_requests_cites_the_coordinator_section() -> None:
    text = " ".join((CLAUDE / GUARDIAN_REQUESTS_FILE).read_text().split())
    assert 'guardian.md` "Requests From a Coordinator"' in text


@pytest.mark.parametrize("heading", COORDINATION_HEADINGS_CITED_BY_GUARDIAN)
def test_guardian_cites_coordination_sections_that_exist(heading: str) -> None:
    guardian = " ".join((CLAUDE / GUARDIAN_FILE).read_text().split())
    citations = re.findall(r'`coordination\.md` "[^"]+"(?:, "[^"]+")*(?:,? and "[^"]+")?', guardian)
    cited = {name for citation in citations for name in re.findall(r'"([^"]+)"', citation)}
    assert heading in cited, f"{GUARDIAN_FILE} does not cite {COORDINATION_FILE} {heading!r}"
    headings = [line.lstrip("# ") for line in (CLAUDE / COORDINATION_FILE).read_text().splitlines() if line.startswith("#")]
    assert heading in headings, f"{COORDINATION_FILE} has no section {heading!r}"


def test_guardian_links_to_coordination() -> None:
    text = " ".join((CLAUDE / GUARDIAN_FILE).read_text().split())
    assert "See `coordination.md`." in text


# -- the build output cap ------------------------------------------------------------------
#
# `practices/makefile.md` holds the rules for calling `make clean-oversized` from a long run. The
# section names every run that calls it, and each of those runs names the section and the file.

CLEAN_OVERSIZED_HEADING = "Calling It From a Long Run"
CLEAN_OVERSIZED_FILE = "practices/makefile.md"
CLEAN_OVERSIZED_CALLERS = {
    "/work-queue": "commands/work-queue.md",
    "/bug-sweep": "skills/bug-sweep/SKILL.md",
    "land-branch": "skills/land-branch/SKILL.md",
    "merge-fix-loop": "skills/merge-fix-loop/SKILL.md",
    "/test-audit": "skills/test-audit/SKILL.md",
}


def test_the_build_cap_section_names_its_callers() -> None:
    text = (CLAUDE / CLEAN_OVERSIZED_FILE).read_text()
    section = text.split(f"### {CLEAN_OVERSIZED_HEADING}\n", 1)[1].split("\n#", 1)[0]
    missing = [name for name in CLEAN_OVERSIZED_CALLERS if f"`{name}`" not in section]
    assert missing == []


@pytest.mark.parametrize("caller", CLEAN_OVERSIZED_CALLERS.values())
def test_build_cap_callers_name_the_section(caller: str) -> None:
    text = " ".join((CLAUDE / caller).read_text().split())
    assert "`make clean-oversized`" in text, f"{caller} does not run make clean-oversized"
    assert f'"{CLEAN_OVERSIZED_HEADING}"' in text, f"{caller} does not name the section {CLEAN_OVERSIZED_HEADING!r}"
    assert f"`{CLEAN_OVERSIZED_FILE}`" in text, f"{caller} does not name the file {CLEAN_OVERSIZED_FILE}"


# -- startup budget ------------------------------------------------------------------------
#
# Every project that imports the baseline profile loads these files in every session, before any
# work starts. The budget makes growth a decision. `baseline_sections.json` records each section's
# size, and the cap is its total plus a fixed headroom. Nothing stores a second number. A size under
# the total fails too, so bytes that a move frees do not become slack.
#
# When the test fails over the cap, move text that only some work needs to an on-demand doc, or a
# hook or a test. Raise the cap only when the new text must govern every session.
# `make update-baseline-snapshot` rewrites the snapshot. `standards_imports.py weight` shows what a
# given project loads.


def test_the_baseline_profile_fits_its_startup_budget() -> None:
    sections = baseline_snapshot.measure(CLAUDE, baseline_snapshot.PROFILES)

    failure = baseline_snapshot.check(baseline_snapshot.load(baseline_snapshot.SNAPSHOT), sections)

    assert failure is None, failure


def test_the_baseline_sections_account_for_every_loaded_byte() -> None:
    sys.path.insert(0, str(SCRIPTS))
    import standards_imports

    files = standards_imports.profile_files(CLAUDE, ["baseline"])
    sections = baseline_snapshot.measure(CLAUDE, ["baseline"])

    assert "profiles/baseline.md" in sections
    assert baseline_snapshot.total(sections) == sum((CLAUDE / rel).stat().st_size for rel in files)


def test_a_fenced_heading_in_the_memory_rule_is_no_section() -> None:
    """The rule's Format example holds an `## Instances` line, which would double the real section."""
    keys = baseline_snapshot.measure(CLAUDE, ["baseline"])["rules/memory.md"]

    assert "Memory > Instances" in keys
    assert "Memory > Instances [2]" not in keys


# -- workaround markers ---------------------------------------------------------------------

MARKER = re.compile(r"<!-- Workaround for (bugs/[^ ]+\.md)")


def workaround_markers():
    for path in INSTRUCTION_FILES:
        for number, line in enumerate(path.read_text().splitlines(), 1):
            for match in MARKER.finditer(line):
                yield pytest.param(match.group(1), id=f"{rel(path)}:{number}")


@pytest.mark.parametrize("bug", list(workaround_markers()))
def test_workarounds_point_at_open_bugs(bug: str) -> None:
    path = ROOT / bug
    assert path.is_file(), f"{bug} does not exist"
    status = re.search(r"^\*\*Status:\*\* *(\S+)", path.read_text(), re.M)
    assert status and status.group(1) == "open", f"{bug} is closed; remove its workaround"


# -- configuration inventory ---------------------------------------------------------------
#
# `practices/configuration.md` lists every setting the plugin reads. A setting named anywhere else
# must be in that list, so a new one cannot land as a one-off. Test files are skipped, since their
# fixtures name settings that do not exist.

CONFIG_DOC = CLAUDE / "practices" / "configuration.md"
CONFIG_NAMES = (
    re.compile(r"~/\.config/coding_agent_standards/([A-Za-z0-9_-]+(?:\.[a-z]+)?)"),
    re.compile(r'"\.config" / "coding_agent_standards" / "([^"]+)"'),
)
GIT_CONFIG_KEY = re.compile(r"\bcodingstandards\.([a-z][A-Za-z]*)")
INVENTORY_ROW = re.compile(r"^\| `([^`]+)` \|")


def setting_names(text: str) -> set[str]:
    names = {m.group(1) for pattern in CONFIG_NAMES for m in pattern.finditer(text)}
    return names | {f"codingstandards.{m.group(1)}" for m in GIT_CONFIG_KEY.finditer(text)}


def named_settings() -> dict[str, str]:
    files = subprocess.run(["git", "ls-files", "claude", "mods"], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.split()
    found: dict[str, str] = {}
    for name in files:
        path = ROOT / name
        if path == CONFIG_DOC or path.name.startswith("test_") or ".test." in path.name or not path.is_file():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        for setting in setting_names(text):
            found.setdefault(setting, name)
    return found


def inventory() -> set[str]:
    rows = (INVENTORY_ROW.match(line) for line in CONFIG_DOC.read_text().splitlines())
    return {setting_names(row.group(1)).pop() for row in rows if row and setting_names(row.group(1))}


def test_every_setting_is_in_the_configuration_inventory() -> None:
    missing = sorted(f"{setting} (named in {where})" for setting, where in named_settings().items()
                     if setting not in inventory())
    assert missing == [], f"list these in {rel(CONFIG_DOC)} \"Inventory\", or store them as it says"


def test_the_configuration_inventory_lists_only_live_settings() -> None:
    stale = sorted(inventory() - set(named_settings()))
    assert stale == [], f"nothing under claude/ names these; remove them from {rel(CONFIG_DOC)}"


# -- the checks catch what they claim to ----------------------------------------------------


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "doc.md"
    path.write_text(text)
    return path


def test_a_missing_path_is_reported(tmp_path: Path) -> None:
    path = write(tmp_path, "See `claude/rules/no-such-rule.md` and `claude/rules/precedence.md`.\n")
    assert [line.split(": ", 1)[1] for line in unresolved_paths(path)] == ["claude/rules/no-such-rule.md"]


def test_a_path_inside_a_fence_is_not_checked(tmp_path: Path) -> None:
    path = write(tmp_path, "```text\n`claude/rules/no-such-rule.md`\n```\n")
    assert list(unresolved_paths(path)) == []


def test_a_checkout_path_is_found_unless_the_line_names_the_repo(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "See `claude/rules/precedence.md` and `rules/precedence.md`.\n"
        "Edit `claude/practices/makefile.md` in the coding standards repo.\n"
        "The directory moved under `claude/`, so an old `claude/...` path reads the checkout.\n",
    )
    assert [line.split(": ", 1)[1] for line in checkout_paths(path)] == ["claude/rules/precedence.md"]


def test_a_retired_wording_is_found_across_a_line_break(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "Amend it, or a new ADR that supersedes it when its reason no longer\nholds.\n"
        "Amend it in place, or write a superseding ADR when one does not.\n"
        "Write a superseding ADR only when a different decision replaces it, for a new reason.\n"
        "A part whose reason failed is struck, not superseded.\n",
    )
    assert [line.split(": ", 1)[0].rsplit(":", 1)[1] for line in retired_wordings(path)] == ["1", "3"]


def test_chained_inline_commands_are_found(tmp_path: Path) -> None:
    path = write(tmp_path, "Run `cd <dir> && pwd -P`, or `git ls-files | wc -l`, but not `a; b` prose.\n")
    found = [
        content
        for _, content in spans(path)
        if content.split(" ", 1)[0] in COMMAND_WORDS and CHAIN.search(content)
    ]
    assert found == ["cd <dir> && pwd -P", "git ls-files | wc -l"]


def test_component_first_make_targets_are_found(tmp_path: Path) -> None:
    path = write(tmp_path, "Run `make ui-lint`, `make lint-ui`, `make update-golden`, or `make format`.\n")
    with pytest.raises(AssertionError) as failure:
        test_make_targets_follow_the_vocabulary(path)
    assert "make ui-lint" in str(failure.value)
    assert "make format" in str(failure.value)
    assert "lint-ui" not in str(failure.value).replace("ui-lint", "")


def test_unquoted_bracket_hints_fail_to_parse(tmp_path: Path) -> None:
    path = write(tmp_path, "---\ndescription: d\nargument-hint: [a] [b]\n---\n")
    with pytest.raises(yaml.YAMLError):
        frontmatter(path)


def test_a_setting_is_found_in_prose_and_in_code() -> None:
    text = ('Read `~/.config/coding_agent_standards/new-skill.json`.\n'
            'X = Path.home() / ".config" / "coding_agent_standards" / "hooks-dir" / event\n'
            'git config codingstandards.newKey\n')
    assert setting_names(text) == {"new-skill.json", "hooks-dir", "codingstandards.newKey"}


# The types contract must be self-contained, so it copies the run-state types that the shared
# progress module owns. A compatible drift between the two, such as an added optional field, fails
# nothing else.
RUN_TYPES = CLAUDE / "hooks" / "run-progress" / "types.ts"
TYPES_CONTRACT = CLAUDE / "types" / "index.d.ts"
RUN_TYPES_BEGIN = "// BEGIN run-state types\n"
RUN_TYPES_END = "// END run-state types\n"


def run_types_drift(contract: str, owned: str) -> str | None:
    """Say how the contract's marked block differs from the owning file, or None when it does not."""
    fix = (
        f"Edit {rel(RUN_TYPES)}, then copy that whole file into {rel(TYPES_CONTRACT)}, between the "
        f"'{RUN_TYPES_BEGIN.strip()}' and '{RUN_TYPES_END.strip()}' lines."
    )
    if contract.count(RUN_TYPES_BEGIN) != 1 or contract.count(RUN_TYPES_END) != 1:
        return f"{rel(TYPES_CONTRACT)} needs each run-state types marker exactly once. {fix}"
    block = contract.partition(RUN_TYPES_BEGIN)[2].partition(RUN_TYPES_END)[0]
    if "export type " not in owned:
        return f"{rel(RUN_TYPES)} declares no type, so there is nothing to compare. {fix}"
    if block != owned:
        return f"{rel(TYPES_CONTRACT)} differs from {rel(RUN_TYPES)}. {fix}"
    return None


def test_the_types_contract_copies_the_run_state_types() -> None:
    assert run_types_drift(TYPES_CONTRACT.read_text(), RUN_TYPES.read_text()) is None


OWNED_TYPES = "export type Step = 'a' | 'b'\n\nexport type Run = { step: Step }\n"
COPIED_TYPES = f"{RUN_TYPES_BEGIN}{OWNED_TYPES}{RUN_TYPES_END}\nexport type Worker = {{ id: string }}\n"


@pytest.mark.parametrize(
    ("contract", "owned"),
    [
        pytest.param(COPIED_TYPES.replace("'a' | 'b'", "'a'"), OWNED_TYPES, id="changed-in-the-contract"),
        pytest.param(COPIED_TYPES, OWNED_TYPES.replace("'a' | 'b'", "'a'"), id="changed-in-the-module"),
        pytest.param(COPIED_TYPES, OWNED_TYPES + "\nexport type Extra = string\n", id="added-in-the-module"),
        pytest.param(
            COPIED_TYPES.replace(RUN_TYPES_END, "export type Extra = string\n" + RUN_TYPES_END),
            OWNED_TYPES,
            id="added-in-the-contract",
        ),
        pytest.param(COPIED_TYPES, "export type Step = 'a' | 'b'\n", id="removed-from-the-module"),
        pytest.param(
            COPIED_TYPES.replace("\nexport type Run = { step: Step }\n", ""),
            OWNED_TYPES,
            id="removed-from-the-contract",
        ),
        pytest.param(COPIED_TYPES.replace(RUN_TYPES_BEGIN, ""), OWNED_TYPES, id="no-begin-marker"),
        pytest.param(COPIED_TYPES.replace(RUN_TYPES_END, ""), OWNED_TYPES, id="no-end-marker"),
        pytest.param(OWNED_TYPES, OWNED_TYPES, id="no-markers"),
        pytest.param(COPIED_TYPES + COPIED_TYPES, OWNED_TYPES, id="two-blocks"),
        pytest.param(f"{RUN_TYPES_BEGIN}{RUN_TYPES_END}", "", id="nothing-to-compare"),
    ],
)
def test_drifted_run_state_types_are_reported(contract: str, owned: str) -> None:
    message = run_types_drift(contract, owned)
    assert message is not None
    assert f"Edit {rel(RUN_TYPES)}" in message
    assert f"into {rel(TYPES_CONTRACT)}" in message


def test_matching_run_state_types_pass() -> None:
    assert run_types_drift(COPIED_TYPES, OWNED_TYPES) is None
