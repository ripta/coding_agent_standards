"""The one-time accounting of the sentences that move from the run commands into the docs.

Small fixture trees hold one fault each, so a check that stops reporting fails here. This proves what
the script reports, not that a map row's class is right. It goes when `bin/account-sentences` does.
"""

import runpy
import tempfile
from pathlib import Path

import pytest

SCRIPT = runpy.run_path(str(Path(__file__).resolve().parent.parent / "bin" / "account-sentences"))

QUEUE = "claude/commands/work-queue.md"
ON = "claude/commands/work-on.md"
RUNS = "claude/project-management/runs.md"
DOC = "claude/project-management/tracking.md"

BEFORE = {QUEUE: "## Steps\n\nDo not pause. Commit each one.\n", ON: "Ask first.\n"}
UNCHANGED = {QUEUE: "Commit each one.\n", ON: "Ask first.\n",
             RUNS: "# Runs\n\n## Approved Runs Only\n\nDo not pause.\n"}


@pytest.fixture(autouse=True)
def scratch_under_tmp_path(tmp_path, monkeypatch):
    """The script leaves its temporary directory behind, so it must land where pytest prunes."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


def write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def run(tmp_path, after, rows=()):
    before = write(tmp_path / "before", BEFORE)
    write(tmp_path / "after", after)
    rule_map = tmp_path / "map.md"
    rule_map.write_text("".join(f"| `{key}` | {direction} | {name} | x |\n" for key, direction, name in rows))
    return SCRIPT["main"](["--before", str(before), "--after", str(tmp_path / "after"), "--map", str(rule_map),
                           "--surface", "source", "--rows"])


def test_a_sentence_the_command_reads_in_a_cited_section_needs_no_row(tmp_path, capsys):
    citation = 'Follow "Lookup Rule" in `tracking.md`.'
    after = {**UNCHANGED, ON: citation + "\n", DOC: "## Lookup Rule\n\nAsk first.\n"}

    assert run(tmp_path, after, [(SCRIPT["key"]("reverse", citation), "reverse", "drift")]) == 0
    assert "forward 3/3 matched" in capsys.readouterr().out


def test_a_move_that_keeps_the_readers_needs_no_row(tmp_path, capsys):
    assert run(tmp_path, UNCHANGED) == 0
    assert "forward 3/3 matched, reverse 3/3 matched" in capsys.readouterr().out


@pytest.mark.parametrize("after, direction, sentence", [
    ({**UNCHANGED, QUEUE: "Push it.\n"}, "forward", "Commit each one."),
    ({**UNCHANGED, QUEUE: "Commit each one. Push it.\n"}, "reverse", "Push it."),
    # Word for word, but now under a heading `/work-on` reads.
    ({**UNCHANGED, RUNS: "# Runs\n\n## Shared by Both Commands\n\nDo not pause.\n"}, "scope", "Do not pause."),
    ({**UNCHANGED, ON: "", QUEUE: "Ask first. Commit each one.\n"}, "scope", "Ask first."),
    # Another doc holds the sentence, but the command that lost it never reads it there.
    ({**UNCHANGED, ON: "", DOC: "## Lookup Rule\n\nAsk first.\n"}, "forward", "Ask first."),
    ({**UNCHANGED, ON: 'Follow "Lookup Rule" in `tracking.md`.\n',
      DOC: "## Lookup Rule\n\nLook.\n\n## Other\n\nAsk first.\n"}, "forward", "Ask first."),
], ids=["forward-miss", "reverse-only", "widened", "narrowed", "uncited-doc", "uncited-section"])
def test_each_finding_fails_until_the_map_holds_its_row(tmp_path, capsys, after, direction, sentence):
    identifier = SCRIPT["key"](direction, sentence)

    assert run(tmp_path, after) == 1
    assert f"| `{identifier}` | {direction} | ? | {sentence} |" in capsys.readouterr().out

    # A case that also adds a sentence needs a row for that one too.
    added = [text for text in ("Push it.", 'Follow "Lookup Rule" in `tracking.md`.')
             if text != sentence and text in "".join(after.values())]
    others = [(SCRIPT["key"]("reverse", text), "reverse", "drift") for text in added]
    assert run(tmp_path, after, [(identifier, direction, "drift"), *others]) == 0


def test_a_row_that_matches_nothing_is_stale(tmp_path, capsys):
    rule_map = tmp_path / "map.md"
    rule_map.write_text("| `0123456789` | forward | drift | gone |\n")
    before = write(tmp_path / "before", BEFORE)
    after = write(tmp_path / "after", BEFORE)

    # Staleness is judged over every surface, so a fixture without build scripts passes all three in
    # by their source files only.
    namespace = SCRIPT["main"].__globals__
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(namespace, "build", lambda tree, surface, scratch: tree)
        status = SCRIPT["main"](["--before", str(before), "--after", str(after), "--map", str(rule_map)])

    assert status == 1
    assert "stale map rows: 1: 0123456789" in capsys.readouterr().err


def test_a_class_the_map_does_not_define_is_refused(tmp_path, capsys):
    identifier = SCRIPT["key"]("reverse", "Push it.")
    after = {**UNCHANGED, QUEUE: "Commit each one. Push it.\n"}

    assert run(tmp_path, after, [(identifier, "reverse", "fine by me")]) == 1
    assert "rows with an unknown class" in capsys.readouterr().err


@pytest.mark.parametrize("rows_of_the_earlier_move, status, message", [
    # A row of an earlier move matches nothing here, and is not stale.
    ([("0123456789", "forward")], 0, ""),
    # Nor does such a row cover a finding of this move.
    ([(SCRIPT["key"]("reverse", "Push it."), "reverse")], 1, "findings with no map row"),
], ids=["not-stale", "covers-nothing"])
def test_a_section_reads_only_its_own_rows(tmp_path, capsys, rows_of_the_earlier_move, status, message):
    after = {**UNCHANGED, QUEUE: "Commit each one. Push it.\n"} if status else UNCHANGED
    before = write(tmp_path / "before", BEFORE)
    write(tmp_path / "after", after)
    earlier = "".join(f"| `{key}` | {direction} | drift | x |\n" for key, direction in rows_of_the_earlier_move)
    rule_map = tmp_path / "map.md"
    rule_map.write_text(f"# Map\n\n## M2\n\n{earlier}\n## M3\n\n### Class: drift\n\n## M4\n\n{earlier}")

    namespace = SCRIPT["main"].__globals__
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(namespace, "build", lambda tree, surface, scratch: tree)
        args = ["--before", str(before), "--after", str(tmp_path / "after"), "--map", str(rule_map)]
        assert SCRIPT["main"]([*args, "--section", "M3"]) == status

    assert message in capsys.readouterr().err


def test_a_section_reads_the_rows_under_its_subheadings(tmp_path):
    after = {**UNCHANGED, QUEUE: "Commit each one. Push it.\n"}
    before = write(tmp_path / "before", BEFORE)
    write(tmp_path / "after", after)
    rule_map = tmp_path / "map.md"
    rule_map.write_text(f"## M3\n\n### Class: drift\n\n| `{SCRIPT['key']('reverse', 'Push it.')}` | reverse | drift | x |\n")

    args = ["--before", str(before), "--after", str(tmp_path / "after"), "--map", str(rule_map), "--surface", "source"]

    assert SCRIPT["main"]([*args, "--section", "M3"]) == 0


def test_a_section_the_map_does_not_hold_is_refused(tmp_path):
    rule_map = tmp_path / "map.md"
    rule_map.write_text("## M2\n")
    before = write(tmp_path / "before", BEFORE)

    with pytest.raises(SystemExit, match="no section"):
        SCRIPT["main"](["--before", str(before), "--after", str(before), "--map", str(rule_map), "--section", "M3"])
