"""The OpenCode build's output stands on its own: its items read its own snapshot, and a build that
cannot produce that leaves the previous output alone.

The builds run from a copy of the sources, so a test can edit a source and watch the build react. None of
this proves that OpenCode follows the built text.
"""

import json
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
    """The plugin reaches the shared module through a symlink, which the copy keeps. Installed packages stay
    behind, since the build must not need them."""
    for name in ("bin", "claude", "opencode-plugin", "rumdl"):
        shutil.copytree(REPO / name, root / name, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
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
    # Only an item named after a kind has that kind's tool to call.
    ("commands/summary.md", lambda p: append(p, "Report it with `work_queue_status`."),
     "names a status tool it does not report to"),
    ("skills/rca/SKILL.md", lambda p: append(p, "Call `mcp__x__bug_sweep_status`."),
     "names a status tool it does not report to"),
    ("commands/work-queue.md", lambda p: edit(p, "Skip it when the\ntool is absent.", "Skip it."), "rewrite matched"),
    ("hooks/run-progress/index.ts", lambda p: edit(p, "PROGRESS_KINDS = [", "PROGRESS_KINDS = kinds() ?? ["),
     "cannot read the run kinds"),
    ("hooks/run-progress/bug-sweep.ts", lambda p: edit(p, "tool: SWEEP_TOOL,", "tool: toolName(),"),
     "cannot read the run kinds"),
], ids=["extra-match", "miss", "missing-rooted-path", "missing-bare-path", "source-path", "unlisted-directory",
        "home-relative", "parent-relative", "run-doc-token", "tool-in-command", "tool-in-skill", "fallback-anchor",
        "kind-list-format", "kind-tool-format"])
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
    shim = opencode_shim(tmp_path, f"echo opencode v{locked_version()}")
    for _ in range(2):
        result = subprocess.run([str(repo / "bin" / "build-opencode"), "--link"], capture_output=True, text=True,
                                cwd=tmp_path, env={**os.environ, **link_env(tmp_path, shim),
                                                   "OPENCODE_OUT": "opencode/", "XDG_CONFIG_HOME": str(config)})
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


def test_the_plugin_is_copied_as_one_self_contained_package(tmp_path):
    """The linked directory is all OpenCode sees. Catches the shared module staying a link into the checkout,
    a renamed .tsx file, which OpenCode would not compile, and development files going along."""
    repo = copy_repo(tmp_path / "repo")
    (repo / "opencode-plugin" / "node_modules" / "solid-js").mkdir(parents=True)
    (repo / "opencode-plugin" / "node_modules" / "solid-js" / "index.ts").write_text("")
    out = tmp_path / "opencode"
    result = build(repo, out)
    assert result.returncode == 0, result.stderr

    source = repo / "opencode-plugin"
    plugin = out / "plugin"
    assert [path for path in plugin.rglob("*") if path.is_symlink()] == []

    wanted = {path.name: path.read_bytes() for path in source.iterdir()
              if path.name == "package.json" or path.suffix in (".ts", ".tsx")}
    wanted.update({f"run-progress/{name}": data
                   for name, data in tree(repo / "claude" / "hooks" / "run-progress").items()})
    assert "tui.tsx" in wanted and "run-progress/index.ts" in wanted
    assert tree(plugin) == wanted


def move_out(repo):
    """An import that resolves in the checkout and climbs out of the package."""
    append(repo / "opencode-plugin" / "runs.ts", "import '../claude/hooks/run-progress/kind'")


def add(name, line):
    return lambda repo: append(repo / name, line)


def unshare_rpc(repo):
    for name in ("commands.ts", "source.tsx", "tui.tsx"):
        path = repo / "opencode-plugin" / name
        path.write_text(path.read_text().replace("from './rpc'", "from './entry'"))


def reimport_rpc(rewrite):
    """Rewrite every TUI file's import of rpc.ts, so that only the server's still loads it."""

    def change(repo):
        for name in ("commands.ts", "source.tsx", "tui.tsx"):
            path = repo / "opencode-plugin" / name
            text, found = re.subn(r"^import \{(.*)\} from './rpc'$", rewrite, path.read_text(), flags=re.M)
            assert found == 1, f"the fixture edit no longer applies to {name}"
            path.write_text(text)

    return change


@pytest.mark.parametrize("change, message", [
    (move_out, "runs.ts imports ../claude/hooks/run-progress/kind"),
    (add("opencode-plugin/tui.tsx", "import { x } from './absent'"), "tui.tsx imports ./absent"),
    (add("opencode-plugin/server.ts", "export * from './tests/fake'"), "server.ts imports ./tests/fake"),
    (add("opencode-plugin/server.ts", "const later = import('./absent')"), "server.ts imports ./absent"),
    (add("opencode-plugin/lines.ts", "import {\n  a,\n  b,\n} from \"./absent\""), "lines.ts imports ./absent"),
    (add("claude/hooks/run-progress/kind.ts", "import type { T } from '../progress-kind'"),
     "run-progress/kind.ts imports ../progress-kind"),
    (lambda repo: (repo / "opencode-plugin" / "run-progress").unlink(), "imports ./run-progress/"),
    (unshare_rpc, "a rebuild reloads both parts only through rpc.ts"),
    # Each of these names rpc.ts without loading it, so an edit there would reload nothing.
    (reimport_rpc(r"import type {\1} from './rpc'"), "a rebuild reloads both parts only through rpc.ts"),
    (reimport_rpc(lambda m: "import { " + ", ".join(f"type {n.strip()}" for n in m[1].split(",")) + " } from './rpc'"),
     "a rebuild reloads both parts only through rpc.ts"),
    (reimport_rpc(r"// import {\1} from './rpc'"), "a rebuild reloads both parts only through rpc.ts"),
], ids=["escapes", "missing", "left-out", "dynamic", "multi-line", "in-shared-module", "no-shared-module",
        "unshared-reload-file", "type-only-reload-file", "inline-type-reload-file", "commented-reload-file"])
def test_an_import_the_package_cannot_resolve_fails_the_build(tmp_path, change, message):
    """OpenCode would report this only when it loads the plugin, after the previous one is gone."""
    repo = copy_repo(tmp_path / "repo")
    change(repo)
    out = tmp_path / "opencode"

    result = build(repo, out)

    assert result.returncode != 0
    assert message in result.stderr
    assert not out.exists()


def test_a_rebuild_edits_the_file_both_parts_import(tmp_path):
    """OpenCode reloads a plugin when a file is edited, not when its directory is swapped. The copy keeps
    each source file's time, so only the build's own touch moves one. This cannot prove that OpenCode
    notices."""
    repo = copy_repo(tmp_path / "repo")
    for path in (repo / "opencode-plugin").glob("*.ts"):
        os.utime(path, (0, 0))
    out = tmp_path / "opencode"

    for _ in range(2):
        if out.exists():
            os.utime(out / "plugin" / "rpc.ts", (0, 0))
        assert build(repo, out).returncode == 0
        assert (out / "plugin" / "rpc.ts").stat().st_mtime > 0
        assert (out / "plugin" / "server.ts").stat().st_mtime == 0


def locked_version():
    package = json.loads((REPO / "opencode-plugin" / "package.json").read_text())
    return package["devDependencies"]["@opencode/plugin"]


def opencode_shim(root, body):
    """A directory to put first on PATH. With no body it holds no opencode at all."""
    shim = root / "shim"
    shim.mkdir()
    (shim / "python3").symlink_to(sys.executable)
    if body is not None:
        (shim / "opencode").write_text(f"#!/bin/sh\n{body}\n")
        (shim / "opencode").chmod(0o755)
    return shim


def link_env(root, shim):
    """The system directories alone, so that no installed opencode answers for a missing one."""
    (root / "tmp").mkdir(exist_ok=True)
    return {"PATH": f"{shim}{os.pathsep}/usr/bin{os.pathsep}/bin", "TMPDIR": str(root / "tmp"),
            "XDG_CONFIG_HOME": str(root / "config")}


@pytest.mark.parametrize("body, warning", [
    ("echo opencode v{locked}", None),
    ("echo opencode v0.0.1", "OpenCode 0.0.1 is installed, and the plugin was typechecked against {locked}"),
    (None, "could not run `opencode --version`"),
    ("echo broken >&2; exit 3", "could not run `opencode --version`"),
    ("echo nothing useful", "could not read a version"),
], ids=["matching", "differing", "missing", "failing", "unreadable"])
def test_link_loads_the_plugin_and_checks_the_installed_version(tmp_path, built, body, warning):
    """A bad or absent opencode must still leave everything linked."""
    repo, _ = built
    locked = locked_version()
    shim = opencode_shim(tmp_path, body and body.format(locked=locked))
    out = tmp_path / "opencode"

    result = build(repo, out, "--link", **link_env(tmp_path, shim))

    assert result.returncode == 0, result.stderr
    config = tmp_path / "config" / "opencode"
    assert (config / "plugins" / "coding-standards").is_symlink()
    assert (config / "plugins" / "coding-standards").resolve() == (out / "plugin").resolve()
    for kind in ("agents", "commands"):
        assert (config / kind / "coding-standards").resolve() == (out / kind).resolve()
    if warning is None:
        assert "warning" not in result.stderr
    else:
        assert warning.format(locked=locked) in result.stderr


def test_the_version_check_runs_with_its_own_directories(tmp_path, built):
    """`opencode --version` opens its log, which a sandbox refuses in the user's own directories."""
    repo, _ = built
    seen = tmp_path / "seen"
    shim = opencode_shim(tmp_path, f'env > {shlex.quote(str(seen))}; echo opencode v{locked_version()}')

    result = build(repo, tmp_path / "opencode", "--link", **link_env(tmp_path, shim))

    assert result.returncode == 0, result.stderr
    env = dict(line.split("=", 1) for line in seen.read_text().splitlines() if "=" in line)
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
        assert Path(env[name]).parent.parent == tmp_path / "tmp", name


def test_link_refuses_a_plugin_directory_it_did_not_link(tmp_path, built):
    repo, _ = built
    theirs = tmp_path / "config" / "opencode" / "plugins" / "coding-standards"
    theirs.mkdir(parents=True)
    shim = opencode_shim(tmp_path, f"echo opencode v{locked_version()}")

    result = build(repo, tmp_path / "opencode", "--link", **link_env(tmp_path, shim))

    assert result.returncode != 0
    assert "exists and is not a symlink" in result.stderr
    assert not theirs.is_symlink()
    # A refused link leaves no commands pointing at tools that never loaded.
    for kind in ("agents", "commands"):
        assert not (tmp_path / "config" / "opencode" / kind / "coding-standards").is_symlink(), kind


@pytest.mark.parametrize("linked, told", [
    ((), False),
    (("commands",), True),
    (("commands", "plugins"), False),
], ids=["nothing", "commands-only", "both"])
def test_a_build_without_link_says_the_plugin_is_not_linked(tmp_path, built, linked, told):
    """The built commands skip progress without a word, so the build is where a user can learn why."""
    repo, _ = built
    out = tmp_path / "opencode"
    env = {"XDG_CONFIG_HOME": str(tmp_path / "config")}
    for kind in linked:
        link = tmp_path / "config" / "opencode" / kind / "coding-standards"
        link.parent.mkdir(parents=True)
        link.symlink_to(out / ("plugin" if kind == "plugins" else kind))

    result = build(repo, out, **env)

    assert result.returncode == 0, result.stderr
    assert ("the plugin is not" in result.stderr) == told


@pytest.mark.parametrize("name, unit", [
    ("commands/work-queue.md", "per milestone"),
    ("commands/bug-sweep.md", "per bug"),
    ("skills/land-branch/SKILL.md", "per batch"),
])
def test_progress_falls_back_to_todowrite_and_then_to_silence(built, name, unit):
    """Without the plugin the built text must not lead the model to announce a missing tool."""
    _, out = built
    text = " ".join((out / name).read_text().split())

    assert "`todowrite` is available" in text
    assert f"one checklist item {unit}" in text
    assert "When neither tool is available, skip progress and do not mention it." in text
    assert "when the tool is absent" not in text
    assert "call the status tool" not in text
