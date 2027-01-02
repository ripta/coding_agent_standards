"""Section sizes of the baseline profile, and the snapshot that caps them.

The committed snapshot records the bytes of every section the profile loads, keyed by file and heading path. It is the
only stored number: the cap is its total plus `HEADROOM_BYTES`. Run this file to rewrite it.

It needs only the standard library, so the command runs without the checker's own dependencies.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLAUDE = ROOT / "claude"
sys.path.insert(0, str(CLAUDE / "scripts"))

import standards_imports

SNAPSHOT = ROOT / "tests" / "baseline_sections.json"
PROFILES = ["baseline"]
COMMAND = "make update-baseline-snapshot"
HEADROOM_BYTES = 2_000

PREAMBLE_KEY = "(before the first heading)"
GREW_HEADING = "Grew against the snapshot:"
LARGEST_HEADING = "Largest sections:"
LARGEST_SHOWN = 5

HEADING = re.compile(r"^ {0,3}(?P<marks>#{1,6})(?:[ \t]+(?P<title>.*?))?[ \t]*$")

# A file to a section's heading path to its bytes.
Sections = dict


def section_sizes(data: bytes) -> dict:
    """Return the bytes of each section, in document order. The values sum to len(data).

    A section runs from its heading to the next heading of any level. A repeated heading path gets a
    number, which its subsections inherit.
    """
    text = data.decode()
    prose = {number for number, _, _ in standards_imports.scan_lines(text)}
    sizes: dict = {}
    stack: list = []
    key = PREAMBLE_KEY

    for number, line in enumerate(text.splitlines(keepends=True), 1):
        heading = HEADING.match(line.rstrip("\r\n")) if number in prose else None
        if heading:
            level = len(heading["marks"])
            while stack and stack[-1][0] >= level:
                stack.pop()

            parents = [name for _, name in stack]
            title = heading["title"] or ""
            name, copy = title, 1
            while " > ".join([*parents, name]) in sizes:
                copy += 1
                name = f"{title} [{copy}]"

            stack.append((level, name))
            key = " > ".join([*parents, name])

        sizes[key] = sizes.get(key, 0) + len(line.encode())

    return sizes


def measure(root: Path, profiles: list) -> Sections:
    files = standards_imports.profile_files(root, profiles)
    if not files:
        raise ValueError(f"no file found for the profiles {', '.join(profiles)} under {root}")
    return {rel: section_sizes((root / rel).read_bytes()) for rel in sorted(files)}


def total(sections: Sections) -> int:
    return sum(sum(sizes.values()) for sizes in sections.values())


def load(path: Path) -> Sections:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise ValueError(f"cannot read the snapshot {path}: {err}. Run `{COMMAND}` to rewrite it.") from err


def _name(rel: str, key: str) -> str:
    return f"{rel} before its first heading" if key == PREAMBLE_KEY else f'{rel} "{key}"'


def _grown(snapshot: Sections, sections: Sections) -> list:
    """Return a line for each section over its snapshot size, largest growth first.

    A section the snapshot does not name counts in full, so a rename does too.
    """
    grown = []
    for rel, sizes in sections.items():
        for key, size in sizes.items():
            growth = size - snapshot.get(rel, {}).get(key, 0)
            if growth > 0:
                grown.append((-growth, _name(rel, key), size))
    return [f"  {name}: {size} bytes, +{-growth}" for growth, name, size in sorted(grown)] or ["  none"]


def _largest(sections: Sections) -> list:
    ranked = sorted((-size, _name(rel, key)) for rel, sizes in sections.items() for key, size in sizes.items())
    return [f"  {name}: {-size} bytes" for size, name in ranked[:LARGEST_SHOWN]]


def check(snapshot: Sections, sections: Sections) -> str | None:
    """Return why the measured sections fail against the snapshot, or None when they pass."""
    size, floor = total(sections), total(snapshot)
    cap = floor + HEADROOM_BYTES

    if size > cap:
        return "\n".join([
            f"The baseline loads {size} bytes, over its cap of {cap}.",
            GREW_HEADING,
            *_grown(snapshot, sections),
            LARGEST_HEADING,
            *_largest(sections),
            "Move text that only some work needs to an on-demand doc, a hook, or a test.",
            "Raise the cap only when the new text must govern every session.",
            f"To raise it, run `{COMMAND}` and give the reason in the commit body.",
        ])

    if size < floor:
        return "\n".join([
            f"The baseline loads {size} bytes, under the snapshot's total of {floor}.",
            f"Run `{COMMAND}` and commit the result, so the freed bytes do not become slack.",
            "That also accepts the growth listed here.",
            GREW_HEADING,
            *_grown(snapshot, sections),
        ])

    return None


def _warn_uncommitted(root: Path, files: list) -> None:
    """Warn when the snapshot would record edits that no commit holds yet.

    Sessions can share a checkout, so an edit may be another session's.
    """
    command = ["git", "-C", str(root), "-c", "core.quotePath=false", "status", "--porcelain", "--untracked-files=all"]
    try:
        result = subprocess.run([*command, "--", *files], capture_output=True, text=True)
    except OSError as err:
        print(f"warning: could not check for uncommitted changes: {err}", file=sys.stderr)
        return

    if result.returncode != 0:
        print(f"warning: could not check for uncommitted changes: {result.stderr.strip()}", file=sys.stderr)
    elif result.stdout:
        print(
            "warning: the snapshot includes uncommitted changes to these baseline files. Commit them with it, and\n"
            f"check that no other session made them:\n{result.stdout.rstrip()}",
            file=sys.stderr,
        )


def regenerate(root: Path, out: Path, profiles: list) -> None:
    """Rewrite the snapshot from the files on disk. The old snapshot is not read."""
    sections = measure(root, profiles)
    _warn_uncommitted(root, list(sections))

    out.write_text(json.dumps(sections, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    size = total(sections)
    print(f"{out.name}: {size} bytes, cap {size + HEADROOM_BYTES}")


if __name__ == "__main__":
    argparse.ArgumentParser(description="Rewrite the baseline snapshot from the files on disk.").parse_args()
    regenerate(CLAUDE, SNAPSHOT, PROFILES)
