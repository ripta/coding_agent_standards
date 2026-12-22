#!/usr/bin/env python3
"""Check persona lens files and resolve named lenses.

    python3 personas.py check [--root DIR]
    python3 personas.py resolve [--root DIR] KIND/NAME ...

The lens format is in personas/README.md. `--root` defaults to the plugin's `personas/` directory.

`check` prints each problem to stderr and exits 1. A lens's kind is its directory: `roles`,
`situations`, `org`, or `altitude`. Each kind has fixed level-2 headings. A role lens needs
`Accountability`, `Ignorance`, one `Org: NAME` section per file in `org/`, and an `Altitude` section
with one `- NAME:` bullet per file in `altitude/`. The required sections come from the files that
exist, so adding an org or altitude lens fails every role until it answers for it. A situation lens
needs `Questions`. An org or altitude lens needs `Shift`. A missing root has nothing to check.

`resolve` prints each named lens under a `=== KIND/NAME ===` line, in the order given. When any
named lens does not exist, it prints nothing to stdout, names every missing lens on stderr, and exits
1. The caller stops there. Nothing improvises a lens.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

AXES = ("roles", "situations", "org", "altitude")
NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^## +(.+?)\s*$")
BULLET = re.compile(r"^\s*[-*] +([A-Za-z0-9][A-Za-z0-9-]*)\s*:")


class MissingLens(Exception):
    def __init__(self, specs: List[str]) -> None:
        super().__init__("missing lens: " + ", ".join(specs))
        self.specs = specs


def valid_name(name: str) -> bool:
    return NAME.fullmatch(name) is not None


def default_root() -> Path:
    return Path(__file__).resolve().parent.parent / "personas"


def sections(text: str) -> Dict[str, List[str]]:
    """Map each level-2 heading outside a fenced block to the lines under it."""
    found: Dict[str, List[str]] = {}
    current: Optional[str] = None
    fenced = False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        match = None if fenced else HEADING.match(line)
        if match:
            current = match.group(1)
            found.setdefault(current, [])
        elif current is not None:
            found[current].append(line)
    return found


def lens_names(root: Path, axis: str) -> List[str]:
    directory = root / axis
    if not directory.is_dir():
        return []
    return sorted(p.stem for p in directory.glob("*.md") if valid_name(p.stem))


def has_body(lines: Sequence[str]) -> bool:
    return any(line.strip() for line in lines)


def check_role(path: Path, orgs: List[str], altitudes: List[str], label: str) -> List[str]:
    found = sections(path.read_text())
    problems = []
    required = ["Accountability", "Ignorance"] + [f"Org: {org}" for org in orgs] + ["Altitude"]
    for heading in required:
        if heading not in found:
            problems.append(f"{label}: missing section `## {heading}`")
        elif not has_body(found[heading]):
            problems.append(f"{label}: section `## {heading}` is empty")
    if "Altitude" in found:
        named = [m.group(1) for m in map(BULLET.match, found["Altitude"]) if m]
        for altitude in altitudes:
            if altitude not in named:
                problems.append(f"{label}: Altitude section has no entry for `{altitude}`")
        for name in named:
            if name not in altitudes:
                problems.append(f"{label}: Altitude section names `{name}`, which has no file in altitude/")
    return problems


def check(root: Path) -> List[str]:
    root = Path(root)
    if not root.is_dir():
        return []
    problems = []
    for entry in sorted(root.iterdir()):
        if entry.is_dir() and entry.name not in AXES:
            problems.append(f"{entry.name}/: not a lens axis, expected one of {', '.join(AXES)}")
    for axis in AXES:
        if not (root / axis).is_dir():
            continue
        for path in sorted((root / axis).glob("*.md")):
            if not valid_name(path.stem):
                problems.append(f"{axis}/{path.name}: bad lens name, use lowercase letters, digits, and hyphens")
    orgs = lens_names(root, "org")
    altitudes = lens_names(root, "altitude")
    needs = {"situations": "Questions", "org": "Shift", "altitude": "Shift"}
    for axis in AXES:
        for name in lens_names(root, axis):
            path = root / axis / f"{name}.md"
            label = f"{axis}/{name}.md"
            if axis == "roles":
                problems.extend(check_role(path, orgs, altitudes, label))
                continue
            heading = needs[axis]
            found = sections(path.read_text())
            if heading not in found:
                problems.append(f"{label}: missing section `## {heading}`")
            elif not has_body(found[heading]):
                problems.append(f"{label}: section `## {heading}` is empty")
    return problems


def resolve(root: Path, specs: Sequence[str]) -> List[Tuple[str, str]]:
    """Read each KIND/NAME lens. Raise MissingLens naming every one that is absent."""
    root = Path(root)
    resolved = []
    missing = []
    for spec in specs:
        axis, _, name = spec.partition("/")
        path = root / axis / f"{name}.md"
        if axis in AXES and valid_name(name) and path.is_file():
            resolved.append((spec, path.read_text()))
        else:
            missing.append(spec)
    if missing:
        raise MissingLens(missing)
    return resolved


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check", help="check every lens file's headings")
    check_parser.add_argument("--root", type=Path, default=default_root())
    resolve_parser = commands.add_parser("resolve", help="print the named lenses, or stop on a missing one")
    resolve_parser.add_argument("--root", type=Path, default=default_root())
    resolve_parser.add_argument("specs", nargs="+", metavar="KIND/NAME")
    args = parser.parse_args(argv)

    if args.command == "check":
        problems = check(args.root)
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1 if problems else 0

    try:
        resolved = resolve(args.root, args.specs)
    except MissingLens as error:
        for spec in error.specs:
            print(f"missing lens: {spec}", file=sys.stderr)
        return 1
    for spec, text in resolved:
        print(f"=== {spec} ===")
        print(text.rstrip())
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
