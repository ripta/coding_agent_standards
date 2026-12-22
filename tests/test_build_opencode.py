"""The OpenCode build's output stands on its own: its items read its own snapshot, and a build that
cannot produce that leaves the previous output alone.

The builds run from a copy of the sources, so a test can edit a source and watch the build react. None of
this proves that OpenCode follows the built text.
"""

import os
import re
import runpy
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from heading_citations import RUN_DOCS, citations, unresolved_citations

REPO = Path(__file__).resolve().parent.parent


def copy_repo(root):
    for name in ("bin", "claude", "rumdl"):
        shutil.copytree(REPO / name, root / name, ignore=shutil.ignore_patterns("__pycache__"))
    return root


def build(repo, out, *args, **env):
    return subprocess.run([str(repo / "bin" / "build-opencode"), *args], capture_output=True, text=True,
                          cwd=repo.parent, env={**os.environ, "OPENCODE_OUT": str(out), **env})


def tree(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def items(out):
    for kind in ("agents", "commands", "skills"):
        for path in (out / kind).rglob("*"):
            if path.is_file() and path != out / "skills" / "README.md":
                yield path


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    repo = copy_repo(tmp_path_factory.mktemp("repo"))
    # Built files embed the output path, so this one is named after a token the build rejects.
    out = tmp_path_factory.mktemp("built") / "scratchpad" / "opencode"
    result = build(repo, out)
    assert result.returncode == 0, result.stderr
    return repo, out


def test_snapshot_is_a_raw_copy_of_what_the_items_read(built):
    """Catches a doc tree dropping out of the snapshot, a translation reaching a copied doc, and a script
    lost to the test-file filter."""
    repo, out = built
    for name in ("rules", "project-management", "knowledge", "practices", "languages"):
        assert tree(out / name) == tree(repo / "claude" / name), name
    assert tree(out / "rumdl") == tree(repo / "rumdl")
    assert (out / "skills" / "README.md").read_bytes() == (repo / "claude" / "skills" / "README.md").read_bytes()

    scripts = {path.name for path in (out / "scripts").iterdir()}
    sources = {path.name for path in (repo / "claude" / "scripts").iterdir() if not path.name.startswith(".")}
    assert scripts == {name for name in sources if not name.startswith("test_") or name == "test_cost.py"}


def test_every_path_a_built_item_names_is_in_the_output(built):
    """Catches an item still reading the checkout, and one citing a file the output does not hold."""
    repo, out = built
    cited = set()
    for path in items(out):
        text = path.read_text().replace(str(out), "<out>")
        assert str(repo) not in text, path
        assert not re.search(r"(?<![\w./-])claude/(rules|practices|project-management|scripts|commands|skills)/", text), path
        cited.update(re.findall(r"<out>/([A-Za-z0-9_./-]*)", text))

    assert "practices/check-scope.md" in cited
    assert [name for name in sorted(cited) if not (out / name.rstrip(".")).exists()] == []


def test_every_heading_the_run_commands_cite_is_in_the_output(built, tmp_path):
    """Catches a translation that leaves a built command citing a heading its file does not hold.

    The built files name each other by absolute path, and the source checker reads paths from a root, so the
    output prefix comes off first.
    """
    _, out = built
    view = tmp_path / "view"
    shutil.copytree(out, view)
    for name in RUN_DOCS:
        (view / name).write_text((view / name).read_text().replace(f"{out}/", ""))

    for name in RUN_DOCS:
        assert "project-management/plans.md" in {target for _, target in citations(view, name)}, name
        assert list(unresolved_citations(view, name, RUN_DOCS)) == []


def test_every_doc_the_built_run_doc_names_is_in_the_output(built):
    """The run doc is copied raw and names docs by their path from the output's root, with no prefix for the
    all-items path test to see."""
    _, out = built
    named = set(re.findall(r"`((?:[a-z-]+/)+[A-Za-z0-9_.-]+\.md)`", (out / "project-management" / "runs.md").read_text()))
    assert "practices/check-scope.md" in named
    assert sorted(name for name in named if not (out / name).is_file()) == []


def test_output_path_holding_a_checked_token_builds(built):
    """A directory named after a Claude-only token, such as a session's scratchpad, must not read as a
    leftover reference. The fixture's build is the proof, so this pins where it lands."""
    _, out = built
    assert "scratchpad" in str(out)
    assert str(out) in (out / "commands" / "work-queue.md").read_text()


def test_built_work_on_names_the_approval_step(built):
    """Renumbering the steps of work-on.md leaves a hard-coded step number in the build behind. The expected
    number comes from the source, so this catches the drift in either direction."""
    repo, out = built
    source = (repo / "claude" / "commands" / "work-on.md").read_text()
    approval = re.search(r"^(\d+)\. Once the user approves the plan", source, re.M).group(1)

    text = (out / "commands" / "work-on.md").read_text()
    assert re.findall(r"approves\s+the plan in step (\d+)", text) == [approval]


def test_work_queue_creates_row_worktrees_outside_the_checkout(built):
    """Catches the worktree section landing after the command that uses `<worktrees>`, and a `<toplevel>`
    definition left behind with nothing to use it. Neither holds a token the build rejects."""
    _, out = built
    text = (out / "commands" / "work-queue.md").read_text()
    assert text.index("## Worktrees") < text.index("## 7. Parallel rows")
    assert "<worktrees>/work-queue-<row slug>" in text
    assert "<toplevel>" not in text


def test_work_queue_names_the_opencode_skill_tool_and_subagent(built):
    """Catches Claude's skill tool surviving into the OpenCode command, and a renamed agent left with the article
    its old name took."""
    _, out = built
    text = " ".join((out / "commands" / "work-queue.md").read_text().split())
    assert "Skill tool" not in text
    assert "with the `skill` tool" in text
    assert "`/schedule-proposal PROJ" not in text
    assert "`coding-standards/schedule-proposal`" not in text
    assert "a `explore`" not in text


def test_testing_standard_authority_stays_with_the_project(built):
    """No project imports the snapshot's copy. A sentence that hangs authority on importing the file named
    there would tell an agent to set the project's own standard aside."""
    _, out = built
    for name in ("commands/test-audit.md", "skills/testing-specialist/SKILL.md"):
        text = " ".join((out / name).read_text().split())
        assert "imports a copy of it, that copy is the authority" in text, name
        assert "imports that file" not in text, name
        assert "testing.md` when imported" not in text, name


def edit(path, old, new):
    text = path.read_text()
    assert old in text, f"the fixture edit no longer applies to {path.name}"
    path.write_text(text.replace(old, new, 1))


def append(path, line):
    path.write_text(path.read_text() + f"\n{line}\n")


@pytest.mark.parametrize("source, change, message", [
    # A match past the counted one appears, and the rewrite would leave no Claude-only token to give it away.
    ("commands/work-queue.md", lambda p: append(p, "Spawn a `Plan` agent."), "matched 2 times, expected 1"),
    ("commands/work-on.md", lambda p: edit(p, "before you call", "before you run"), "rewrite matched"),
    ("commands/summary.md", lambda p: append(p, "Read `${CLAUDE_PLUGIN_ROOT}/rules/no-such.md`."),
     "cite a path the output does not hold"),
    ("commands/summary.md", lambda p: append(p, "Read `practices/no-such.md`."), "cite a path the output does not hold"),
    ("commands/summary.md", lambda p: append(p, "Read claude/hooks/check-setup.sh."), "path in the source tree"),
    ("commands/summary.md", lambda p: append(p, "Read claude/settings/x.json."), "path in the source tree"),
    ("commands/summary.md",
     lambda p: append(p, "Read ~/projects/coding_agent_standards/claude/rules/precedence.md."),
     "path in the source tree"),
    ("commands/summary.md", lambda p: append(p, "Read ../claude/rules/precedence.md."), "path in the source tree"),
    # A token this build's own item list does not hold.
    ("project-management/runs.md", lambda p: append(p, "Report it with `work_queue_status`."),
     "the run doc holds a Claude-only reference"),
], ids=["extra-match", "miss", "missing-rooted-path", "missing-bare-path", "source-path", "unlisted-directory",
        "home-relative", "parent-relative", "run-doc-token"])
def test_failed_build_keeps_the_previous_output(tmp_path, source, change, message):
    """A build that deleted its output first would leave every linked item reading docs that are gone."""
    repo = copy_repo(tmp_path / "repo")
    out = tmp_path / "out" / "opencode"
    assert build(repo, out).returncode == 0
    before = tree(out)

    change(repo / "claude" / source)
    result = build(repo, out)

    assert result.returncode != 0
    assert message in result.stderr
    assert tree(out) == before
    assert [path.name for path in out.parent.iterdir()] == ["opencode"]


def alternatives(pattern):
    """Split a regex on its top-level `|`."""
    parts, depth, escaped, current = [], 0, False, ""
    for char in pattern:
        if not escaped and char == "|" and depth == 0:
            parts.append(current)
            current = ""
            continue
        if not escaped:
            depth += {"(": 1, ")": -1}.get(char, 0)
        escaped = not escaped and char == "\\"
        current += char
    return [*parts, current]


def test_the_shared_token_list_covers_each_build_list():
    """The run doc ships untranslated in both builds. Catches the Codex build going back to a list of its own,
    and a token added to the OpenCode list and not to the shared one."""
    patterns = runpy.run_path(str(REPO / "bin" / "run_doc_tokens.py"))["PATTERNS"]
    codex = runpy.run_path(str(REPO / "bin" / "build-codex"))["UNSUPPORTED"].pattern
    opencode = re.search(r"^TOKENS='(.*)'$", (REPO / "bin" / "build-opencode").read_text(), re.M).group(1)

    assert codex == "|".join(patterns)
    assert set(alternatives(opencode)) - set(patterns) == set()


def test_links_and_cited_paths_survive_a_rebuild(tmp_path, built):
    """The swap replaces the output directory, so a link must name it by path. A relative OPENCODE_OUT
    must still give built items absolute paths."""
    repo, _ = built
    config = tmp_path / "config"
    out = tmp_path / "opencode"
    for _ in range(2):
        result = subprocess.run([str(repo / "bin" / "build-opencode"), "--link"], capture_output=True, text=True,
                                cwd=tmp_path,
                                env={**os.environ, "OPENCODE_OUT": "opencode/", "XDG_CONFIG_HOME": str(config)})
        assert result.returncode == 0, result.stderr

    linked = config / "opencode" / "commands" / "coding-standards" / "work-on.md"
    cited = re.search(r"`(/[^`]*/project-management/plans\.md)`", linked.read_text()).group(1)
    assert Path(cited).is_file()
    assert Path(cited).parent.parent.resolve() == out.resolve()
    assert out.stat().st_mode & 0o777 == tmp_path.joinpath("config").stat().st_mode & 0o777


def legacy_layout(root):
    """An output from before the marker existed holds only the three built directories."""
    for name in ("agents/implementer.md", "commands/work-queue.md", "skills/old/SKILL.md"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("old\n")
    return root


def someone_elses(root):
    (root / "commands").mkdir(parents=True)
    (root / "commands" / "mine.md").write_text("mine\n")
    return root


def legacy_plus_a_file(root):
    """The shape of claude/ itself, which holds the two known files among much else."""
    legacy_layout(root)
    (root / "CLAUDE.md").write_text("mine\n")
    return root


def link_to_a_build(root):
    legacy_layout(root.parent / "real")
    root.symlink_to(root.parent / "real")
    return root


def regular_file(root):
    root.write_text("mine\n")
    return root


def empty_directory(root):
    root.mkdir()
    return root


@pytest.mark.parametrize("make, replaced", [
    (someone_elses, False),
    (legacy_plus_a_file, False),
    (link_to_a_build, False),
    (regular_file, False),
    (empty_directory, True),
    (legacy_layout, True),
])
def test_only_a_previous_build_is_replaced(tmp_path, built, make, replaced):
    """The swap deletes what it replaces. An OPENCODE_OUT aimed at anything else must not lose it."""
    repo, _ = built
    target = make(tmp_path / "target")
    was_link = target.is_symlink()
    before = tree(tmp_path)

    result = build(repo, target)

    if replaced:
        assert result.returncode == 0, result.stderr
        assert (target / "rules").is_dir()
        assert not (target / "skills" / "old").exists()
    else:
        assert result.returncode != 0
        assert "is not a previous build" in result.stderr
        assert tree(tmp_path) == before
        assert target.is_symlink() == was_link


def test_a_failed_swap_puts_the_previous_output_back(tmp_path, built):
    """A python3 on PATH fails the one rename that moves the staged build into place, after the previous
    output has moved aside."""
    repo, _ = built
    out = tmp_path / "out" / "opencode"
    assert build(repo, out).returncode == 0
    before = tree(out)

    shim = tmp_path / "shim" / "python3"
    shim.parent.mkdir()
    shim.write_text(f"""#!/bin/sh
case "$2" in
  *os.rename*)
    case "$3" in
      *.old) ;;
      *.staging.*) echo swap-refused >&2; exit 1 ;;
    esac ;;
esac
exec {shlex.quote(sys.executable)} "$@"
""")
    shim.chmod(0o755)
    result = build(repo, out, PATH=f"{shim.parent}{os.pathsep}{os.environ['PATH']}")

    assert result.returncode != 0
    assert "swap-refused" in result.stderr
    assert tree(out) == before
    assert [path.name for path in out.parent.iterdir()] == ["opencode"]
