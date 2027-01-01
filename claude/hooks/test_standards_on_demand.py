"""Tests for standards-on-demand.py. Run: uv run --with pytest pytest claude/hooks

These pin the hook's contract with Claude Code: which paths name which docs, that each group is
named once per session, and that compaction resets it. They cannot prove that Claude Code shows
the context to the model, or that the model then reads the docs.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

HOOK = Path(__file__).parent / "standards-on-demand.py"
PM_DOCS = ["glossary.md", "proposals.md", "plans.md", "tracking.md", "design.md"]
WEB_UI_DOCS = ["ui-design.md", "ui-web.md", "css.md"]
MACOS_UI_DOCS = ["ui-design.md", "ui-macos.md"]


@pytest.fixture
def env(tmp_path: Path) -> dict:
    home = tmp_path / "home"
    home.mkdir()
    return {**os.environ, "HOME": str(home), "CLAUDE_PLUGIN_ROOT": str(tmp_path / "plugin")}


def call(env: dict, payload: object) -> str | None:
    """Run the hook once. Return the context it adds, or None."""
    text = payload if isinstance(payload, str) else json.dumps(payload)
    result = subprocess.run([HOOK], input=text, capture_output=True, text=True, env=env, check=True)
    if not result.stdout.strip():
        return None
    out = json.loads(result.stdout)["hookSpecificOutput"]
    assert "permissionDecision" not in out, "the hook must never answer a permission prompt"
    return out["additionalContext"]


def tool(
    env: dict, path: Path | str, *, name: str = "Read", session: str = "s1", content: str | None = None
) -> str | None:
    key = "notebook_path" if name == "NotebookEdit" else "file_path"
    tool_input = {key: str(path)}
    if content is not None:
        tool_input["content"] = content
    payload = {
        "hook_event_name": "PreToolUse",
        "session_id": session,
        "tool_name": name,
        "tool_input": tool_input,
    }
    return call(env, payload)


def named(context: str | None) -> list[str]:
    return [Path(line[2:]).name for line in (context or "").splitlines() if line.startswith("- ")]


@pytest.mark.parametrize(
    "relative",
    [
        "spec/proposals/APP-001-thing.md",
        "docs/proposals/queue.md",
        "spec/adrs/ADR-01-outbox.md",
        "design/decisions/adr-0007-events.md",
        "spec/threat-model.md",
    ],
)
def test_project_management_files_name_the_pm_docs(env: dict, tmp_path: Path, relative: str) -> None:
    context = tool(env, tmp_path / "app" / relative)
    assert named(context) == PM_DOCS
    assert str(Path(env["CLAUDE_PLUGIN_ROOT"]) / "project-management" / "proposals.md") in context


@pytest.mark.parametrize("name", ["Makefile", "GNUmakefile", "rust.mk"])
def test_makefiles_name_the_makefile_practice(env: dict, tmp_path: Path, name: str) -> None:
    assert named(tool(env, tmp_path / "app" / name)) == ["makefile.md"]


@pytest.mark.parametrize("relative", ["src/App.svelte", "web/site.css", "public/index.html", "ui/Nav.jsx", "ui/Nav.tsx"])
def test_web_ui_files_name_the_web_ui_docs(env: dict, tmp_path: Path, relative: str) -> None:
    assert named(tool(env, tmp_path / "app" / relative)) == WEB_UI_DOCS


@pytest.mark.parametrize(
    "relative",
    [
        "cloudbuild.yaml",
        "apps/api/cloudbuild.yml",
        "cloudbuild-release.yaml",
        ".goreleaser.yaml",
        "Dockerfile",
        "Dockerfile.dev",
        "build/api.Dockerfile",
        "Containerfile",
    ],
)
def test_publishing_build_files_name_the_published_artifacts_practice(
    env: dict, tmp_path: Path, relative: str
) -> None:
    assert named(tool(env, tmp_path / "app" / relative)) == ["published-artifacts.md"]


@pytest.mark.parametrize("name", ["ci.yml", "release.yaml"])
def test_github_workflows_name_the_actions_and_publishing_practices(env: dict, tmp_path: Path, name: str) -> None:
    path = tmp_path / "app" / ".github" / "workflows" / name
    assert named(tool(env, path)) == ["github-actions.md", "published-artifacts.md"]


@pytest.mark.parametrize("module", ["SwiftUI", "AppKit"])
def test_swift_files_that_import_a_ui_framework_name_the_macos_ui_docs(
    env: dict, tmp_path: Path, module: str
) -> None:
    source = tmp_path / "app" / "Sources" / "ContentView.swift"
    source.parent.mkdir(parents=True)
    source.write_text(f"import Foundation\n@preconcurrency import {module}\n\nstruct ContentView {{}}\n")
    assert named(tool(env, source)) == MACOS_UI_DOCS


def test_a_new_swift_file_matches_by_the_content_being_written(env: dict, tmp_path: Path) -> None:
    source = tmp_path / "app" / "Sources" / "SettingsView.swift"
    assert named(tool(env, source, name="Write", content="import SwiftUI\n")) == MACOS_UI_DOCS


def test_a_swift_file_without_a_ui_framework_adds_nothing(env: dict, tmp_path: Path) -> None:
    source = tmp_path / "app" / "Sources" / "Parser.swift"
    source.parent.mkdir(parents=True)
    source.write_text("import Foundation\n// import SwiftUI is mentioned only in this comment\n")
    assert tool(env, source) is None
    assert tool(env, tmp_path / "app" / "Sources" / "Missing.swift") is None


@pytest.mark.parametrize(
    "relative",
    ["src/main.go", "claude/project-management/proposals.md", "README.md", "docs/workflows/release.yml", "dockerfile.md"],
)
def test_other_files_add_nothing(env: dict, tmp_path: Path, relative: str) -> None:
    assert tool(env, tmp_path / "app" / relative) is None


def test_a_symlinked_spec_dir_matches_by_its_target(env: dict, tmp_path: Path) -> None:
    target = tmp_path / "private_specs" / "app" / "proposals"
    target.mkdir(parents=True)
    (target / "APP-001.md").write_text("x")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "spec").symlink_to(target)
    assert named(tool(env, tmp_path / "app" / "spec" / "APP-001.md")) == PM_DOCS


@pytest.mark.parametrize("name", ["Edit", "Write", "MultiEdit", "NotebookEdit"])
def test_every_file_tool_triggers_it(env: dict, tmp_path: Path, name: str) -> None:
    assert tool(env, tmp_path / "spec" / "proposals" / "X.md", name=name) is not None


def test_each_group_is_named_once_per_session(env: dict, tmp_path: Path) -> None:
    proposal = tmp_path / "spec" / "proposals" / "A.md"
    assert tool(env, proposal) is not None
    assert tool(env, tmp_path / "spec" / "proposals" / "B.md", name="Edit") is None
    assert tool(env, tmp_path / "Makefile") is not None
    assert tool(env, proposal, session="s2") is not None


@pytest.mark.parametrize("source, renamed", [("compact", True), ("clear", True), ("resume", False)])
def test_compaction_and_clear_reset_the_session(env: dict, tmp_path: Path, source: str, renamed: bool) -> None:
    proposal = tmp_path / "spec" / "proposals" / "A.md"
    tool(env, proposal)
    call(env, {"hook_event_name": "SessionStart", "session_id": "s1", "source": source})
    assert (tool(env, proposal) is not None) == renamed


def test_session_start_prunes_stale_sessions(env: dict, tmp_path: Path) -> None:
    tool(env, tmp_path / "spec" / "proposals" / "A.md", session="old")
    tool(env, tmp_path / "spec" / "proposals" / "A.md", session="new")
    state = Path(env["HOME"]) / ".local" / "state" / "coding_agent_standards" / "on-demand"
    stale = time.time() - 8 * 24 * 3600
    os.utime(state / "old", (stale, stale))
    call(env, {"hook_event_name": "SessionStart", "session_id": "other", "source": "startup"})
    assert sorted(p.name for p in state.iterdir()) == ["new"]


@pytest.mark.parametrize("session", [None, "../escape"])
def test_an_unusable_session_id_names_the_docs_without_state(env: dict, tmp_path: Path, session) -> None:
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "tool_input": {"file_path": str(tmp_path / "spec" / "proposals" / "A.md")},
    }
    if session is not None:
        payload["session_id"] = session
    assert call(env, payload) is not None
    assert not (Path(env["HOME"]) / ".local" / "state" / "coding_agent_standards" / "escape").exists()


MEDIA_TOOLS = [
    "mcp__atlas-cloud__atlas_list_models",
    "mcp__atlas-cloud__atlas_get_model_info",
    "mcp__atlas-cloud__atlas_quick_generate",
    "mcp__atlas-cloud__atlas_generate_video",
    "mcp__plugin_studio_images__generate_image",
    "mcp__painter__generate-images",
    "mcp__painter__edit_image",
    "mcp__voices__text_to_speech",
    "mcp__clips__image-to-video",
]


def mcp(env: dict, name: str, *, session: str = "s1") -> str | None:
    payload = {"hook_event_name": "PreToolUse", "session_id": session, "tool_name": name, "tool_input": {}}
    return call(env, payload)


@pytest.mark.parametrize("name", MEDIA_TOOLS)
def test_media_generation_tools_of_any_vendor_name_the_media_practice(env: dict, name: str) -> None:
    assert named(mcp(env, name)) == ["media-generation.md"]


def test_media_generation_is_named_once_per_session(env: dict) -> None:
    assert mcp(env, MEDIA_TOOLS[0]) is not None
    assert mcp(env, MEDIA_TOOLS[3]) is None


@pytest.mark.parametrize(
    "name",
    [
        "mcp__atlas-cloud__atlas_get_balance",
        "mcp__compute__create_image",
        "mcp__reports__generate_report",
        "mcp__images__generate_report",
        "generate_image",
    ],
)
def test_other_tools_add_nothing(env: dict, name: str) -> None:
    assert mcp(env, name) is None


@pytest.mark.parametrize("name", MEDIA_TOOLS)
def test_the_registered_matcher_admits_every_media_tool(name: str) -> None:
    """A tool the matcher leaves out never reaches the hook, whatever the hook would say."""
    config = json.loads((HOOK.parent / "hooks.json").read_text())
    matchers = [
        entry["matcher"]
        for entry in config["hooks"]["PreToolUse"]
        if any(HOOK.name in hook["command"] for hook in entry["hooks"])
    ]
    assert any(re.fullmatch(matcher, name) for matcher in matchers)


@pytest.mark.parametrize("payload", ["not json", "[]", {"tool_name": "Bash", "tool_input": {"command": "ls"}}])
def test_input_it_cannot_use_adds_nothing(env: dict, payload: object) -> None:
    assert call(env, payload) is None
