#!/usr/bin/env python3
"""Compare the version a project stores in a file with the tags a release could create.

Usage: stored_version.py --target REV [--component PATH] TAG...

It reads Cargo.toml, package.json, pyproject.toml, and build.zig.zon at the target commit, never from
the working tree. With --component, it reads them under PATH, and only tags prefixed with PATH count.
A crate that inherits its version reads the nearest workspace Cargo.toml above it.

The JSON on stdout holds:

- files: each file that stores a version, with its `path` and `version`. `matches` lists the given tags
  that name that version. `tracks` is an earlier tag whose own commit stored the version it names, or
  null. A file that never matched a tag, such as an untouched placeholder, does not follow the tags.
- blocked: each given tag that disagrees with a file that tracks the tags, with those files' paths.
- has_tags: whether an earlier version tag is reachable from the target.
- unreadable: files that exist but do not parse.

It exits 0 when it could compare, blocked or not, and 2 on a usage or git error.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys

TOML_TABLE = re.compile(r"^\s*\[\s*([^\[\]]+?)\s*\]\s*(?:#.*)?$")
TOML_VERSION = re.compile(r"""^\s*version\s*=\s*(["'])(.*?)\1""")
CARGO_INHERITS = re.compile(r"^\s*version\s*(?:\.\s*workspace\s*=\s*true|=\s*\{\s*workspace\s*=\s*true\s*\})")
ZON_TOKEN = re.compile(r'//[^\n]*|\.version\s*=\s*"([^"]*)"|"(?:\\.|[^"\\])*"|[{}]')


class Unreadable(Exception):
    """A file exists but does not parse."""


def fail(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(2)


def git(*args: str) -> str | None:
    run = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return run.stdout if run.returncode == 0 else None


def toml_table(text: str, table: str) -> list[str]:
    lines = []
    current = ""
    for line in text.splitlines():
        header = TOML_TABLE.match(line)
        if header:
            current = header.group(1)
        elif line.lstrip().startswith("[["):
            current = ""
        elif current == table:
            lines.append(line)
    return lines


def toml_version(text: str, table: str) -> str | None:
    for line in toml_table(text, table):
        found = TOML_VERSION.match(line)
        if found:
            return found.group(2)
    return None


def read_cargo(commit: str, directory: str, text: str) -> tuple[str, str] | None:
    path = f"{directory}Cargo.toml"
    version = toml_version(text, "package")
    if version:
        return path, version

    inherits = any(CARGO_INHERITS.match(line) for line in toml_table(text, "package"))
    while True:
        version = toml_version(text, "workspace.package")
        if version:
            return f"{directory}Cargo.toml", version
        if not inherits or not directory:
            return None

        parent = directory.rstrip("/").rpartition("/")[0]
        directory = f"{parent}/" if parent else ""
        text = git("show", f"{commit}:{directory}Cargo.toml") or ""


def read_pyproject(text: str) -> str | None:
    return toml_version(text, "project") or toml_version(text, "tool.poetry")


def read_package_json(text: str) -> str | None:
    try:
        data = json.loads(text)
    except ValueError as error:
        raise Unreadable from error
    version = data.get("version") if isinstance(data, dict) else None
    return version if isinstance(version, str) else None


def read_zon(text: str) -> str | None:
    depth = 0
    for token in ZON_TOKEN.finditer(text):
        if token.group(0) == "{":
            depth += 1
        elif token.group(0) == "}":
            depth -= 1
        elif token.group(1) is not None and depth == 1:
            return token.group(1)
    return None


READERS = {"package.json": read_package_json, "pyproject.toml": read_pyproject, "build.zig.zon": read_zon}


def stored(commit: str, component: str) -> tuple[dict[str, str], list[str]]:
    """Return the version each file stores at a commit, by path, and the files that do not parse."""
    directory = f"{component}/" if component else ""
    versions = {}
    unreadable = []

    text = git("show", f"{commit}:{directory}Cargo.toml")
    found = read_cargo(commit, directory, text) if text is not None else None
    if found:
        versions[found[0]] = found[1]

    for name, reader in READERS.items():
        path = f"{directory}{name}"
        text = git("show", f"{commit}:{path}")
        if text is None:
            continue
        try:
            version = reader(text)
        except Unreadable:
            unreadable.append(path)
            continue
        if version:
            versions[path] = version

    return versions, unreadable


def normalize(version: str) -> str:
    """Drop leading zeros from the numeric core. Cargo and npm reject them, but a tag may be padded."""
    core, rest = re.match(r"([0-9.]*)(.*)", version, re.DOTALL).groups()
    return ".".join(str(int(part)) if part else part for part in core.split(".")) + rest


def names(tag: str, prefix: str, version: str) -> bool:
    core = tag[len(prefix):]
    return normalize(core[1:] if core.startswith("v") else core) == normalize(version)


def earlier_tags(commit: str, prefix: str) -> list[str]:
    """Version tags of this scope reachable from the commit, newest first."""
    listed = git("tag", "--merged", commit, "--sort=-creatordate", "--sort=-version:refname") or ""
    scope = re.compile(re.escape(prefix) + (r"v[0-9][^/]*" if prefix else r"v?[0-9][^/]*"))
    return [tag for tag in listed.splitlines() if scope.fullmatch(tag)]


def tracked_tags(paths: dict[str, str], tags: list[str], component: str, prefix: str) -> dict[str, str]:
    """Map each path to the newest tag whose own commit stored the version it names."""
    found: dict[str, str] = {}
    for tag in tags:
        if len(found) == len(paths):
            break
        versions, _ = stored(f"refs/tags/{tag}", component)
        for path in paths:
            if path not in found and path in versions and names(tag, prefix, versions[path]):
                found[path] = tag
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", required=True, help="the commit to tag")
    parser.add_argument("--component", default="", help="the component's path from the repo root")
    parser.add_argument("tags", nargs="+", metavar="TAG", help="a full tag name the release could create")
    args = parser.parse_args()

    component = args.component.rstrip("/")
    prefix = f"{component}/" if component else ""
    for tag in args.tags:
        if not tag.startswith(prefix):
            fail(f"tag '{tag}' does not start with the component's prefix '{prefix}'")

    commit = (git("rev-parse", "--verify", "--quiet", f"{args.target}^{{commit}}") or "").strip()
    if not commit:
        fail(f"cannot resolve '{args.target}' to a commit")

    versions, unreadable = stored(commit, component)
    earlier = earlier_tags(commit, prefix)
    tracks = tracked_tags(versions, earlier, component, prefix)

    files = []
    blocked: dict[str, list[str]] = {}
    for path, version in versions.items():
        matches = [tag for tag in args.tags if names(tag, prefix, version)]
        files.append({"path": path, "version": version, "tracks": tracks.get(path), "matches": matches})
        if path in tracks:
            for tag in args.tags:
                if tag not in matches:
                    blocked.setdefault(tag, []).append(path)

    print(json.dumps({"files": files, "blocked": blocked, "has_tags": bool(earlier), "unreadable": unreadable}, indent=2))


if __name__ == "__main__":
    main()
