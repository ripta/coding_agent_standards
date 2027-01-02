"""Fixtures for the section snapshot that caps the baseline profile's startup size.

Each test builds a small profile, so the names and byte counts in a failure are known in advance. The check against the
real baseline is in `test_standards.py`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import baseline_snapshot as bs
import pytest

PROFILE = "# Fixture\n\n@../rules/a.md\n"
PREAMBLE = "Text before any heading, with a two-byte é.\n\n"
TITLE = "# Alpha\n\nIntro.\n\n"
KEPT = "## Kept\n\n" + "k" * 900 + "\n\n"
GROWS = "## Grows\n\nshort\n\n"
DOOMED = "## Doomed\n\n" + "d" * 300 + "\n"
RULE = PREAMBLE + TITLE + KEPT + GROWS + DOOMED


def size(text: str) -> int:
    return len(text.encode())


def write_rule(root: Path, text: str) -> None:
    (root / "rules" / "a.md").write_bytes(text.encode())


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "profiles").mkdir()
    (tmp_path / "rules").mkdir()
    (tmp_path / "profiles" / "p.md").write_text(PROFILE)
    write_rule(tmp_path, RULE)
    return tmp_path


def failure(root: Path, snapshot: dict) -> str:
    message = bs.check(snapshot, bs.measure(root, ["p"]))
    assert message is not None, "the check passed"
    return message


def listed(message: str, heading: str) -> list[str]:
    """Return the entries under one of the message's list headings."""
    lines = message.split("\n")
    entries = []
    for line in lines[lines.index(heading) + 1 :]:
        if not line.startswith("  "):
            break
        entries.append(line.strip())
    return entries


def test_sections_are_keyed_by_heading_path_and_sum_to_the_file(root: Path) -> None:
    assert bs.measure(root, ["p"]) == {
        "profiles/p.md": {"Fixture": size(PROFILE)},
        "rules/a.md": {
            bs.PREAMBLE_KEY: size(PREAMBLE),
            "Alpha": size(TITLE),
            "Alpha > Kept": size(KEPT),
            "Alpha > Grows": size(GROWS),
            "Alpha > Doomed": size(DOOMED),
        },
    }


def test_duplicate_headings_and_their_children_stay_apart(root: Path) -> None:
    first = "## Twin\n\none\n\n"
    child = "### Child\n\ntwo two\n\n"
    write_rule(root, "# T\n" + first + child + first + child + child)

    assert bs.measure(root, ["p"])["rules/a.md"] == {
        "T": size("# T\n"),
        "T > Twin": size(first),
        "T > Twin > Child": size(child),
        "T > Twin [2]": size(first),
        "T > Twin [2] > Child": size(child),
        "T > Twin [2] > Child [2]": size(child),
    }


@pytest.mark.parametrize(
    "fenced",
    [
        "```markdown\n## Not a heading\n```\n",
        "~~~\n## Not a heading\n~~~\n",
        "````markdown\n```\n## Not a heading\n```\n````\n",
        "```\n~~~\n## Not a heading\n```\n",
    ],
    ids=["backticks", "tildes", "nested", "other-marker-inside"],
)
def test_a_heading_inside_a_fence_starts_no_section(root: Path, fenced: str) -> None:
    head = "## Real\n\n" + fenced + "\n"
    after = "## After\n"
    write_rule(root, head + after)

    assert bs.measure(root, ["p"])["rules/a.md"] == {"Real": size(head), "After": size(after)}


def test_over_the_cap_names_the_grown_sections_then_the_largest(root: Path) -> None:
    snapshot = bs.measure(root, ["p"])
    grown = GROWS + "g" * 2500 + "\n"
    write_rule(root, RULE.replace(GROWS, grown))

    message = failure(root, snapshot)

    assert listed(message, bs.GREW_HEADING) == [f'rules/a.md "Alpha > Grows": {size(grown)} bytes, +2501']
    assert listed(message, bs.LARGEST_HEADING)[:3] == [
        f'rules/a.md "Alpha > Grows": {size(grown)} bytes',
        f'rules/a.md "Alpha > Kept": {size(KEPT)} bytes',
        f'rules/a.md "Alpha > Doomed": {size(DOOMED)} bytes',
    ]
    assert message.index(bs.GREW_HEADING) < message.index(bs.LARGEST_HEADING)
    assert "only when the new text must govern every session." in message
    assert bs.COMMAND in message


def test_an_added_section_and_a_renamed_one_count_in_full(root: Path) -> None:
    snapshot = bs.measure(root, ["p"])
    renamed = KEPT.replace("## Kept", "## Renamed")
    added = "## Added\n\n" + "a" * 2500 + "\n\n"
    write_rule(root, PREAMBLE + TITLE + renamed + added + GROWS + DOOMED)

    assert listed(failure(root, snapshot), bs.GREW_HEADING) == [
        f'rules/a.md "Alpha > Added": {size(added)} bytes, +{size(added)}',
        f'rules/a.md "Alpha > Renamed": {size(renamed)} bytes, +{size(renamed)}',
    ]


def test_text_before_the_first_heading_is_named(root: Path) -> None:
    snapshot = bs.measure(root, ["p"])
    write_rule(root, "p" * 2500 + "\n" + RULE)

    assert listed(failure(root, snapshot), bs.GREW_HEADING) == [
        f"rules/a.md before its first heading: {2501 + size(PREAMBLE)} bytes, +2501"
    ]


def test_under_the_total_says_to_regenerate_and_names_the_growth(root: Path) -> None:
    snapshot = bs.measure(root, ["p"])
    grown = GROWS + "more\n"
    write_rule(root, RULE.replace(DOOMED, "").replace(GROWS, grown))

    message = failure(root, snapshot)

    assert f"Run `{bs.COMMAND}`" in message
    assert listed(message, bs.GREW_HEADING) == [f'rules/a.md "Alpha > Grows": {size(grown)} bytes, +5']


def test_a_removed_section_is_slack_to_claim_and_not_growth(root: Path) -> None:
    snapshot = bs.measure(root, ["p"])
    write_rule(root, RULE.replace(DOOMED, ""))

    message = failure(root, snapshot)

    assert f"Run `{bs.COMMAND}`" in message
    assert listed(message, bs.GREW_HEADING) == ["none"]
    assert "Doomed" not in message


@pytest.mark.parametrize(
    "change, passes",
    [(-1, False), (0, True), (bs.HEADROOM_BYTES, True), (bs.HEADROOM_BYTES + 1, False)],
)
def test_the_size_must_sit_between_the_total_and_the_cap(root: Path, change: int, passes: bool) -> None:
    snapshot = bs.measure(root, ["p"])
    write_rule(root, RULE[:change] if change < 0 else RULE + "x" * change)

    assert (bs.check(snapshot, bs.measure(root, ["p"])) is None) == passes


def test_a_profile_that_reaches_no_file_is_an_error(root: Path) -> None:
    with pytest.raises(ValueError, match="nope"):
        bs.measure(root, ["nope"])


@pytest.mark.parametrize("content", [None, "<<<<<<< ours\n{}\n"], ids=["missing", "merge-conflict"])
def test_an_unreadable_snapshot_says_to_regenerate(tmp_path: Path, content: str | None) -> None:
    path = tmp_path / "snapshot.json"
    if content is not None:
        path.write_text(content)

    with pytest.raises(ValueError, match=bs.COMMAND):
        bs.load(path)


def git(root: Path, *args: str) -> None:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false")
    subprocess.run(["git", "-C", str(root), *identity, *args], check=True, capture_output=True)


@pytest.fixture
def repo(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    git(root, "init", "-q")
    git(root, "add", "profiles", "rules")
    git(root, "commit", "-qm", "fixture")
    return root


def test_regenerating_writes_a_snapshot_the_check_accepts(repo: Path, capsys: pytest.CaptureFixture) -> None:
    out = repo / "snapshot.json"
    out.write_text("<<<<<<< ours\n")

    bs.regenerate(repo, out, ["p"])

    assert bs.load(out) == bs.measure(repo, ["p"])
    assert json.loads(out.read_text())["rules/a.md"]["Alpha > Kept"] == size(KEPT)
    assert capsys.readouterr().err == ""


def test_regenerating_over_uncommitted_baseline_changes_warns(repo: Path, capsys: pytest.CaptureFixture) -> None:
    write_rule(repo, RULE + "edit\n")
    (repo / "unrelated.md").write_text("not in the baseline\n")

    bs.regenerate(repo, repo / "snapshot.json", ["p"])

    warning = capsys.readouterr().err
    assert "uncommitted" in warning
    assert "rules/a.md" in warning
    assert "profiles/p.md" not in warning
    assert "unrelated.md" not in warning


def test_regenerating_says_when_it_cannot_check_for_uncommitted_changes(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(root.parent))

    bs.regenerate(root, root / "snapshot.json", ["p"])

    assert "could not check" in capsys.readouterr().err


def test_the_command_the_messages_name_runs_the_generator() -> None:
    generator = Path(bs.__file__).resolve().relative_to(bs.ROOT)

    dry_run = subprocess.run(
        [*bs.COMMAND.split(), "--dry-run", "--no-print-directory"], cwd=bs.ROOT, capture_output=True, text=True
    )

    assert dry_run.returncode == 0, dry_run.stderr
    assert dry_run.stdout.splitlines() == [f"python3 {generator.as_posix()}"]


@pytest.mark.parametrize(("argument", "status"), [("--help", 0), ("--check", 2)])
def test_the_generator_writes_nothing_when_given_an_argument(argument: str, status: int, tmp_path: Path) -> None:
    """Catches a request for help that accepts growth. The copy has no standards to measure, so a generator that
    ignores its arguments fails here too."""
    script = tmp_path / "tests" / "baseline_snapshot.py"
    script.parent.mkdir()
    shutil.copy(bs.__file__, script)

    run = subprocess.run(
        [sys.executable, str(script), argument],
        env={**os.environ, "PYTHONPATH": str(bs.CLAUDE / "scripts")},
        capture_output=True,
        text=True,
    )

    assert run.returncode == status, run.stderr
    assert "usage:" in run.stdout + run.stderr
    assert not (script.parent / "baseline_sections.json").exists()
