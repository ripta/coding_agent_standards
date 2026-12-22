"""The heading-citation parser that the standards checker and both build tests share.

It needs only the standard library, so a build test can import it without the checker's own dependencies.
"""

from __future__ import annotations

import re
from pathlib import Path

FENCE = re.compile(r"^\s*(```|~~~)")


def prose_lines(path: Path):
    """Yield (line number, text) for lines outside fenced code blocks."""
    fenced = False
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            yield number, line


RUN_DOCS = ("project-management/runs.md", "commands/work-on.md", "commands/work-queue.md")

CODE_OR_QUOTE = re.compile(r'(?P<code>`[^`]*`)|(?P<quote>"[^"]*")')
DOC_TOKEN = re.compile(r"(?:\$\{CLAUDE_PLUGIN_ROOT\}/)?(?P<path>[\w./-]+\.md)|/(?P<command>[a-z][a-z-]*)")
NAMED_AFTER = re.compile(r"(?:,)? (?:section )?(?:in|of) (?:the )?(`[^`]*`)")
LISTED = re.compile(r",? (?:and )?")
HEADING_NUMBER = re.compile(r"^\d+\. ")

# A citation whose file the sentence does not name: (citing file, quoted heading) to the cited file.
UNNAMED_CITATIONS = {
    ("commands/work-queue.md", "A pinned choice"): "agents/implementer.md",
    ("commands/work-queue.md", "Choosing the Check Scope"): "practices/check-scope.md",
    ("commands/work-queue.md", "Calling It From a Long Run"): "practices/makefile.md",
}


def doc_file(root: Path, span: str) -> str | None:
    """Return the file under `root` that a code span names, as a path relative to it."""
    match = DOC_TOKEN.fullmatch(span.strip("`"))
    if not match:
        return None
    if match["command"]:
        name = f"commands/{match['command']}.md"
        return name if (root / name).is_file() else None
    # A file outside the plugin root cites from the repo root, whatever the checkout calls that root.
    wanted = match["path"].removeprefix("claude/")
    if (root / wanted).is_file():
        return wanted
    found = [path for path in root.rglob(Path(wanted).name) if path.as_posix().endswith(f"/{wanted}")]
    return found[0].relative_to(root).as_posix() if len(found) == 1 else None


def headings_of(root: Path, name: str) -> set[str]:
    return {
        HEADING_NUMBER.sub("", line.lstrip("#").strip())
        for _, line in prose_lines(root / name)
        if line.startswith("#")
    }


def citations(root: Path, name: str):
    """Yield (quoted text, cited file or None) for each quoted string in one file.

    The forms are tried in order. A listed exception comes first, then "H" in `file`. Next are
    `file` "H" and lists of them, then the `name` agent's "H". Last are its "H", that command's "H",
    and a bare heading of the citing file. The two pronoun forms count only before a capital, since
    an "its" about something else can sit in front of any quoted words.
    """
    text = (root / name).read_text()
    if text.startswith("---\n"):
        text = text.split("\n---\n", 1)[1]
        prose = text.splitlines()
    else:
        prose = [line for _, line in prose_lines(root / name)]
    text = " ".join(" ".join(prose).split())

    own = headings_of(root, name)
    tokens = list(CODE_OR_QUOTE.finditer(text))
    last_doc = last_command = previous = None
    for token in tokens:
        if token["code"]:
            found = doc_file(root, token["code"])
            if found:
                last_doc = found
                last_command = found if found.startswith("commands/") else last_command
            continue

        quoted = token["quote"][1:-1]
        before, after = text[: token.start()], text[token.end():]
        target = UNNAMED_CITATIONS.get((name, quoted))

        # "A", "B", and "C" in `file` names the file once, after the last of them.
        rest = after
        while target is None:
            named = NAMED_AFTER.match(rest)
            if named:
                target = doc_file(root, named[1])
                break
            listed = re.match(LISTED.pattern + r'"[^"]*"', rest)
            if not listed:
                break
            rest = rest[listed.end():]

        if target is None:
            # An agent is named, not its path, since each build ships it somewhere else.
            agent = re.search(r"`([a-z-]+)` agent's $", before)
            preceding = re.search(r"(`[^`]*`)(?:'s|, under)? $", before)
            if agent:
                target = doc_file(root, f"agents/{agent[1]}.md")
            elif preceding:
                target = doc_file(root, preceding[1])
            elif previous and LISTED.fullmatch(text[previous[0]: token.start()]):
                target = previous[1]
            elif before.endswith("that command's ") and quoted[:1].isupper():
                target = last_command
            elif before.lower().endswith(" its ") and quoted[:1].isupper():
                target = last_doc
            elif quoted in own:
                target = name

        previous = (token.end(), target)
        yield quoted, target


def unresolved_citations(root: Path, name: str, targets: tuple[str, ...]):
    """Return each citation that dangles.

    A file in `targets` is held to every quoted string that starts with a capital. Any other file is
    held only to its citations of a target.
    """
    headings = {}
    for quoted, target in citations(root, name):
        if target is None:
            if name in targets and quoted[:1].isupper():
                yield f'{name}: "{quoted}" names no heading'
            continue
        if name not in targets and target not in targets:
            continue
        if target not in headings:
            headings[target] = headings_of(root, target)
        if quoted not in headings[target]:
            yield f'{name}: {target} has no heading "{quoted}"'
