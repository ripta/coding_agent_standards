#!/usr/bin/env python3
"""Point the session at the standards a file needs, the first time it touches such a file.

A PreToolUse hook for Read, Edit, Write, MultiEdit, NotebookEdit, and media generation MCP tools,
and a SessionStart hook.

Profiles leave the project-management docs, makefile.md, and the UI docs out of every session's
startup context, since most sessions never need them. This hook names them when a session first
reads or changes a proposal, an ADR, the queue, a threat model, a Makefile, a web UI file, a Swift file that
imports SwiftUI or AppKit, a build file that can publish an image or release, or a GitHub Actions
workflow. It also names the media generation doc when a session first calls an MCP tool that generates media.

It names the files instead of inlining them. Hook context is capped at 10,000 characters, and
proposals.md alone is larger.

Each group is named once per session. The claim is a marker file under the state directory,
created with O_EXCL, so parallel tool calls name it only once. A SessionStart after compaction
or /clear removes the session's markers, since the docs left context with everything else.

Paths match on both their spelling and their resolved target. A spec/ directory is often a
symlink into another checkout, and Claude Code's own path-scoped rules miss files reached that
way. A Swift file matches by its imports, read from the content a Write carries or else from
the file on disk. An MCP tool matches by its name. The hook never blocks a tool call, and fails
silent.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

FILE_KEYS = {
    "Read": "file_path",
    "Edit": "file_path",
    "Write": "file_path",
    "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
}

PM_DIRS = {"proposals", "adrs", "adr"}
PM_FILES = {"threat-model.md"}
ADR_FILE = re.compile(r"^adr-\d+.*\.md$", re.IGNORECASE)
MAKEFILES = {"Makefile", "makefile", "GNUmakefile"}
WEB_UI_SUFFIXES = {".svelte", ".css", ".html", ".jsx", ".tsx"}
PUBLISH_FILE = re.compile(
    r"^(?:cloudbuild[\w.-]*\.ya?ml|\.goreleaser\.ya?ml|(?:Dockerfile|Containerfile)(?:\..+)?|.+\.(?:Dockerfile|Containerfile))$"
)
UI_IMPORT = re.compile(r"^[ \t]*(?:@\w+[ \t]+)*import[ \t]+(?:SwiftUI|AppKit)\b", re.MULTILINE)
# Imports sit at the top of a Swift file, so the head is enough.
IMPORT_SCAN_BYTES = 64 * 1024

# Matched against an MCP tool's own name, without its server. hooks.json holds a looser matcher, so
# that most MCP calls never start this script.
#
# The generic names cover any vendor. "create" is left out, since create_image often makes a
# machine image. The atlas_ names are the ones a session calls to pick a model, before it generates.
MEDIA_KIND = r"(?:image|video|audio|music|speech|song)s?"
MEDIA_TOOL = re.compile(
    rf"(?:^|[_-])(?:(?:generate|edit)[_-]{MEDIA_KIND}|(?:text|image|video|audio)[_-]to[_-]{MEDIA_KIND})(?:$|[_-])"
    r"|^atlas_(?:list_models|get_model_info|quick_generate)$"
)

GROUPS = {
    "project-management": (
        "a proposal, ADR, or queue document",
        [
            "project-management/glossary.md",
            "project-management/proposals.md",
            "project-management/plans.md",
            "project-management/tracking.md",
            "project-management/design.md",
        ],
    ),
    "makefile": ("a Makefile", ["practices/makefile.md"]),
    "web-ui": (
        "a web UI file",
        ["practices/ui-design.md", "practices/ui-web.md", "languages/css.md"],
    ),
    "macos-ui": (
        "a Swift file that imports SwiftUI or AppKit",
        ["practices/ui-design.md", "practices/ui-macos.md"],
    ),
    "publishing": ("a build file that can publish an image or release", ["practices/published-artifacts.md"]),
    # A workflow can publish too, so it names both docs.
    "github-actions": (
        "a GitHub Actions workflow",
        ["practices/github-actions.md", "practices/published-artifacts.md"],
    ),
    "media-generation": ("a media generation tool", ["practices/media-generation.md"]),
}

STATE = Path.home() / ".local" / "state" / "coding_agent_standards" / "on-demand"
# Session directories older than this are from sessions that ended long ago.
STALE_SECONDS = 7 * 24 * 3600
SESSION_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def imports_ui_framework(path: str, content: object) -> bool:
    if isinstance(content, str):
        return bool(UI_IMPORT.search(content[:IMPORT_SCAN_BYTES]))
    try:
        with open(path, "rb") as f:
            head = f.read(IMPORT_SCAN_BYTES)
    except OSError:
        return False
    return bool(UI_IMPORT.search(head.decode("utf-8", errors="replace")))


def group_for(path: str, content: object = None) -> str | None:
    for spelling in {path, os.path.realpath(path)}:
        parts = Path(spelling).parts
        name = parts[-1] if parts else ""
        suffix = Path(name).suffix.lower()
        if PM_DIRS & {p.lower() for p in parts[:-1]} or ADR_FILE.match(name) or name in PM_FILES:
            return "project-management"
        if name in MAKEFILES or name.endswith(".mk"):
            return "makefile"
        if suffix in WEB_UI_SUFFIXES:
            return "web-ui"
        if parts[-3:-1] == (".github", "workflows") and suffix in (".yml", ".yaml"):
            return "github-actions"
        if PUBLISH_FILE.match(name):
            return "publishing"
    if path.endswith(".swift") and imports_ui_framework(path, content):
        return "macos-ui"
    return None


def is_media_tool(tool_name: object) -> bool:
    if not isinstance(tool_name, str) or not tool_name.startswith("mcp__"):
        return False
    return bool(MEDIA_TOOL.search(tool_name.rpartition("__")[2]))


def session_dir(session_id: object) -> Path | None:
    if isinstance(session_id, str) and SESSION_ID.match(session_id):
        return STATE / session_id
    return None


def claim(directory: Path | None, group: str) -> bool:
    """Return True the first time this session claims the group."""
    if directory is None:
        return True
    directory.mkdir(parents=True, exist_ok=True)
    try:
        os.close(os.open(directory / group, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return False
    return True


def prune() -> None:
    cutoff = time.time() - STALE_SECONDS
    for child in STATE.iterdir() if STATE.is_dir() else []:
        if child.is_dir() and child.stat().st_mtime < cutoff:
            shutil.rmtree(child, ignore_errors=True)


def on_tool(payload: dict) -> str | None:
    root = os.environ.get("CLAUDE_PLUGIN_ROOT")
    if not root:
        return None

    tool_name = payload.get("tool_name", "")
    if is_media_tool(tool_name):
        subject, group, before = tool_name, "media-generation", "you choose a model or confirm a generation"
    else:
        key = FILE_KEYS.get(tool_name)
        tool_input = payload.get("tool_input") or {}
        subject = tool_input.get(key) if key else None
        if not isinstance(subject, str):
            return None
        group, before = group_for(subject, tool_input.get("content")), "you change it"

    if group is None or not claim(session_dir(payload.get("session_id")), group):
        return None

    kind, docs = GROUPS[group]
    listing = "\n".join(f"- {Path(root) / doc}" for doc in docs)
    return (
        f"{subject} is {kind}. The coding standards for it load on demand. Unless they are already in "
        f"your context, read these with the Read tool before {before}:\n{listing}"
    )


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except (OSError, ValueError):
        return
    if not isinstance(payload, dict):
        return

    event = payload.get("hook_event_name", "PreToolUse")
    if event == "SessionStart":
        directory = session_dir(payload.get("session_id"))
        if directory is not None and payload.get("source") in ("compact", "clear"):
            shutil.rmtree(directory, ignore_errors=True)
        prune()
        return

    context = on_tool(payload)
    if context:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
