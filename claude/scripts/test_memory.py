"""Tests for memory.py. Run: uv run --with pytest pytest claude/scripts"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import memory

TODAY = dt.date(2026, 12, 1)


def _memory(directory: Path, name: str, body: str, front: str = "type: feedback", index_hook: str | None = None) -> Path:
    path = directory / f"{name}.md"
    path.write_text(f"---\nname: {name}\ndescription: test\n{front}\n---\n\n{body}")
    if index_hook is not None:
        with (directory / "MEMORY.md").open("a") as handle:
            handle.write(f"- [{name}]({name}.md) — {index_hook}\n")
    return path


def _lesson(tier: str, instances: list[str], home: str = 'CLAUDE.md "Committing"', extra: str = "") -> str:
    lines = "\n".join(instances)
    return f"Tier: {tier}\nHome: {home}\nScope: test scope\n{extra}\nThe lesson.\n\n## Instances\n\n{lines}\n"


@pytest.fixture(autouse=True)
def _isolated_state(tmp_path: Path, monkeypatch) -> None:
    """Keep every test off the machine's real sweep state, which a real `sweep --record` writes."""
    monkeypatch.setattr(memory, "SWEEP_STATE", tmp_path / "isolated-state" / "memory-sweep.json")
    monkeypatch.setattr(memory, "SWEEP_LOG", tmp_path / "isolated-state" / "memory-sweep-log.jsonl")
    monkeypatch.setattr(memory, "TRASH_DIR", tmp_path / "isolated-state" / "memory-trash")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "projects"
    (root / "-proj" / "memory").mkdir(parents=True)
    return root


def _report(root: Path, since: dt.date | None = None) -> dict:
    return memory.sweep(root, TODAY, since, record=False)


def _one(report: dict, name: str) -> dict:
    for directory in report["directories"]:
        for item in directory["memories"]:
            if item["file"] == f"{name}.md":
                return item
    raise AssertionError(f"{name} not in report")


def test_observation_becomes_ready_only_on_three_distinct_counting_days(root: Path) -> None:
    """Catches counting repeats within one day, or `case` instances, toward a pattern."""
    mem = root / "-proj" / "memory"
    _memory(
        mem,
        "same-day",
        _lesson(
            "observation",
            [
                "- 2026-11-20 correction (a): one",
                "- 2026-11-20 correction (a): two",
                "- 2026-11-21 confirmation (b): three",
                "- 2026-11-22 case (c): applied",
            ],
        ),
        index_hook="(observation; test) hook",
    )
    _memory(
        mem,
        "three-days",
        _lesson(
            "observation",
            [
                "- 2026-11-20 correction (a): one",
                "- 2026-11-21 correction (a): two",
                "- 2026-11-22 confirmation (b): three",
            ],
        ),
        index_hook="(observation; test) hook",
    )

    report = _report(root)

    assert "ready_pattern" not in _one(report, "same-day")["status"]
    assert _one(report, "same-day")["counting_days"] == ["2026-11-20", "2026-11-21"]
    assert "ready_pattern" in _one(report, "three-days")["status"]


def test_only_instances_after_the_latest_contradiction_count(root: Path) -> None:
    """Catches a contradiction that fails to restart the count toward a pattern."""
    mem = root / "-proj" / "memory"
    _memory(
        mem,
        "contradicted",
        _lesson(
            "observation",
            [
                "- 2026-11-10 correction (a): one",
                "- 2026-11-11 correction (a): two",
                "- 2026-11-12 correction (a): three",
                "- 2026-11-13 contradiction (a): user went the other way",
                "- 2026-11-14 correction (a): four",
            ],
        ),
        index_hook="(observation; test) hook",
    )

    item = _one(_report(root), "contradicted")

    assert item["counting_days"] == ["2026-11-14"]
    assert "ready_pattern" not in item["status"]


def test_contradicted_is_bounded_by_the_last_sweep(root: Path) -> None:
    """Catches a contradiction re-reported every week, or one hidden before any sweep ran."""
    mem = root / "-proj" / "memory"
    _memory(
        mem,
        "c",
        _lesson("observation", ["- 2026-11-13 contradiction (a): no"]),
        index_hook="(observation; test) hook",
    )

    assert "contradicted" in _one(_report(root, since=None), "c")["status"]
    assert "contradicted" in _one(_report(root, since=dt.date(2026, 11, 12)), "c")["status"]
    assert "contradicted" not in _one(_report(root, since=dt.date(2026, 11, 13)), "c")["status"]


def test_expiry_counts_any_instance_including_case(root: Path) -> None:
    """Catches the starvation bug: an obeyed memory, renewed only by `case`, must not expire."""
    mem = root / "-proj" / "memory"
    _memory(
        mem,
        "stale",
        _lesson("observation", ["- 2026-10-01 correction (a): one"]),
        index_hook="(observation; test) hook",
    )
    _memory(
        mem,
        "obeyed",
        _lesson("observation", ["- 2026-09-01 correction (a): one", "- 2026-11-30 case (b): applied"]),
        index_hook="(observation; test) hook",
    )

    report = _report(root)

    assert "expired" in _one(report, "stale")["status"]
    assert "expired" not in _one(report, "obeyed")["status"]


def test_an_observation_with_no_instances_starts_its_clock_at_modified(root: Path) -> None:
    """Catches a migrated memory with no instances that never expires, or expires at once."""
    mem = root / "-proj" / "memory"
    _memory(mem, "old", _lesson("observation", []), front="type: feedback\nmodified: 2026-09-01T00:00:00Z",
            index_hook="(observation; test) hook")
    _memory(mem, "fresh", _lesson("observation", []), front="type: feedback\nmodified: 2026-11-20T00:00:00Z",
            index_hook="(observation; test) hook")

    report = _report(root)

    assert "expired" in _one(report, "old")["status"]
    assert "expired" not in _one(report, "fresh")["status"]
    assert "no instances" in _one(report, "fresh")["problems"]


def test_a_migrated_observation_with_no_instances_is_not_a_problem(root: Path) -> None:
    """Catches a sweep that flags every memory legacy triage migrated, burying the real problems."""
    mem = root / "-proj" / "memory"
    _memory(mem, "migrated", _lesson("observation", [], extra="Migrated: 2026-11-29"),
            index_hook="(observation; test) hook")

    report = _report(root)

    assert _one(report, "migrated")["problems"] == []
    assert report["summary"]["problems"] == 0


def test_a_migrated_observation_starts_its_clock_at_the_migration_not_at_modified(root: Path) -> None:
    """Catches an edit resetting the expiry clock of a memory that no case has touched since migration."""
    mem = root / "-proj" / "memory"
    _memory(mem, "old", _lesson("observation", [], extra="Migrated: 2026-09-01"),
            front="type: feedback\nmodified: 2026-11-20T00:00:00Z", index_hook="(observation; test) hook")
    _memory(mem, "new", _lesson("observation", [], extra="Migrated: 2026-11-20"),
            front="type: feedback\nmodified: 2026-09-01T00:00:00Z", index_hook="(observation; test) hook")

    report = _report(root)

    assert "expired" in _one(report, "old")["status"]
    assert "expired" not in _one(report, "new")["status"]


def test_a_malformed_migrated_line_is_a_problem(root: Path) -> None:
    mem = root / "-proj" / "memory"
    _memory(mem, "bad", _lesson("observation", [], extra="Migrated: last week"), index_hook="(observation; test) hook")

    report = _report(root)

    assert any(p.startswith("malformed Migrated line") for p in _one(report, "bad")["problems"])


def test_facts_and_patterns_never_expire_with_silence(root: Path) -> None:
    """Catches silence decay leaking past observations."""
    mem = root / "-proj" / "memory"
    _memory(mem, "fact", "Tier: fact\n\nA pointer.\n", front="type: reference\nmodified: 2025-01-01",
            index_hook="(fact) hook")
    _memory(
        mem,
        "pattern",
        _lesson("pattern", ["- 2025-01-01 correction (a): one"], home="memory"),
        index_hook="(pattern; test) hook",
    )

    report = _report(root)

    assert _one(report, "fact")["status"] == []
    assert _one(report, "pattern")["status"] == []


def test_held_promotion_reopens_only_after_a_new_instance(root: Path) -> None:
    """Catches a declined promotion re-offered every week, or one never re-offered."""
    mem = root / "-proj" / "memory"
    instances = ["- 2026-11-01 correction (a): one"]
    _memory(mem, "ready", _lesson("pattern", instances), index_hook="(pattern; test) hook")
    _memory(
        mem,
        "held",
        _lesson("pattern", instances, extra="Promotion: held 2026-11-10 -- not yet\n"),
        index_hook="(pattern; test) hook",
    )
    _memory(
        mem,
        "reopened",
        _lesson("pattern", [*instances, "- 2026-11-20 case (b): again"], extra="Promotion: held 2026-11-10 -- no\n"),
        index_hook="(pattern; test) hook",
    )

    report = _report(root)

    assert _one(report, "ready")["status"] == ["ready_promote"]
    assert _one(report, "held")["status"] == ["held"]
    assert _one(report, "reopened")["status"] == ["ready_promote"]


def test_any_tier_with_a_doc_home_is_offered_for_promotion(root: Path) -> None:
    """Catches a fact or a one-case lesson stranded in memory because only patterns were offered."""
    mem = root / "-proj" / "memory"
    one = ["- 2026-11-20 correction (a): one"]
    _memory(mem, "fact", "Tier: fact\nHome: README.md\nScope: s\n\nA fact.\n", index_hook="(fact; s) hook")
    _memory(mem, "lesson", _lesson("observation", one), index_hook="(observation; s) hook")
    _memory(mem, "stays", _lesson("observation", one, home="memory"), index_hook="(observation; s) hook")
    _memory(
        mem,
        "held-fact",
        "Tier: fact\nHome: README.md\nScope: s\nPromotion: held 2026-11-21 -- no\n\nA fact.\n",
        index_hook="(fact; s) hook",
    )

    report = _report(root)

    assert _one(report, "fact")["status"] == ["ready_promote"]
    assert _one(report, "lesson")["status"] == ["ready_promote"]
    assert _one(report, "stays")["status"] == []
    assert _one(report, "held-fact")["status"] == ["held"]


def test_promotions_put_facts_and_repeated_lessons_before_one_case_lessons(root: Path) -> None:
    """Catches a sweep whose short table fills with one-case lessons while stronger ones wait."""
    mem = root / "-proj" / "memory"
    days = [f"- 2026-11-{day} correction (a): again" for day in (20, 21, 22)]
    _memory(mem, "a-once", _lesson("observation", days[:1]), index_hook="(observation; s) hook")
    _memory(mem, "b-twice", _lesson("observation", days[:2]), index_hook="(observation; s) hook")
    _memory(mem, "c-fact", "Tier: fact\nHome: README.md\nScope: s\n\nA fact.\n", index_hook="(fact; s) hook")
    _memory(mem, "d-pattern", _lesson("pattern", days), index_hook="(pattern; s) hook")
    _memory(mem, "e-stays", _lesson("pattern", days, home="memory"), index_hook="(pattern; s) hook")

    promotions = _report(root)["promotions"]

    assert [item["file"] for item in promotions] == ["d-pattern.md", "c-fact.md", "b-twice.md", "a-once.md"]
    assert promotions[1] == {
        "directory": str(root / "-proj"),
        "file": "c-fact.md",
        "home": "README.md",
        "tier": "fact",
        "counting_days": None,
    }


def test_legacy_memories_are_sorted_for_triage(root: Path) -> None:
    """Catches untiered memories hidden from triage, or new untiered writes counted as old."""
    mem = root / "-proj" / "memory"
    _memory(mem, "ref", "A URL.\n", front="metadata:\n  type: reference\n  modified: 2026-10-01T00:00:00Z",
            index_hook="hook")
    _memory(mem, "hard", "HARD RULE: never.\n", front="type: feedback\nmodified: 2026-11-26T00:00:00Z",
            index_hook="hook")

    report = _report(root)
    ref, hard = _one(report, "ref"), _one(report, "hard")

    assert ref["status"] == ["legacy"]
    assert ref["suggested_tier"] == "fact"
    assert ref["untiered_new"] is False
    assert hard["suggested_tier"] == "observation"
    assert hard["hard_rule"] is True
    assert hard["untiered_new"] is True
    assert report["summary"]["untiered_new"] == 1


def test_format_and_index_problems_are_reported(root: Path) -> None:
    """Catches drift between files and MEMORY.md, and malformed lines a later sweep would misread."""
    mem = root / "-proj" / "memory"
    _memory(
        mem,
        "mismatch",
        _lesson("pattern", ["- 2026-11-01 correction (a): one", "- 2026-11-02 shrug (a): bad kind"]),
        index_hook="(observation; test) hook",
    )
    _memory(mem, "orphan", _lesson("observation", ["- 2026-11-01 correction (a): one"]))
    with (mem / "MEMORY.md").open("a") as handle:
        handle.write("- [Gone](gone.md) — (fact) hook\n")

    directory = _report(root)["directories"][0]
    problems = directory["problems"]

    assert any("tier observation but mismatch.md says pattern" in p for p in problems)
    assert "orphan.md: no MEMORY.md line" in problems
    assert any("no file gone.md" in p for p in problems)
    assert _one(_report(root), "mismatch")["problems"] == [
        "malformed instance line: - 2026-11-02 shrug (a): bad kind"
    ]


def _hub(mem: Path, name: str, lines: list[str]) -> Path:
    hub = mem / f"{name}.md"
    hub.write_text("".join(f"{line}\n" for line in lines))
    return hub


def test_a_hub_carries_the_index_lines_for_the_memories_it_groups(root: Path) -> None:
    """Catches a hub's memories reported as unindexed, a hub swept as a memory, and a tier drift on a hub line."""
    mem = root / "-proj" / "memory"
    _memory(mem, "fact", _lesson("fact", []))
    _memory(mem, "drift", _lesson("pattern", ["- 2026-11-01 correction (a): x"]))
    _memory(mem, "orphan", _lesson("fact", []))
    _hub(mem, "hub_group", ["- [Fact](fact.md) — (fact; s) f", "- [Drift](drift.md) — (observation; s) d"])
    (mem / "MEMORY.md").write_text("- [Group](hub_group.md) — (fact; group) hub\n")

    directory = _report(root)["directories"][0]

    assert sorted(directory["problems"]) == [
        "hub_group.md line 2: tier observation but drift.md says pattern",
        "orphan.md: no MEMORY.md line",
    ]
    assert sorted(m["file"] for m in directory["memories"]) == ["drift.md", "fact.md", "orphan.md"]


def test_a_hub_that_memory_md_does_not_link_indexes_nothing(root: Path) -> None:
    """Catches a hub counted as an index while the session never loads it."""
    mem = root / "-proj" / "memory"
    _memory(mem, "fact", _lesson("fact", []))
    _hub(mem, "hub_group", ["- [Fact](fact.md) — (fact; s) f"])
    (mem / "MEMORY.md").write_text("")

    problems = _report(root)["directories"][0]["problems"]

    assert sorted(problems) == ["fact.md: no MEMORY.md line", "hub_group.md: no MEMORY.md line"]


def test_a_hub_is_read_one_level_deep(root: Path) -> None:
    """Catches a hub that links a second hub, and the second hub's memories counted as indexed."""
    mem = root / "-proj" / "memory"
    _memory(mem, "deep", _lesson("fact", []))
    _hub(mem, "hub_outer", ["- [Inner](hub_inner.md) — (fact; s) inner"])
    _hub(mem, "hub_inner", ["- [Deep](deep.md) — (fact; s) deep"])
    (mem / "MEMORY.md").write_text("- [Outer](hub_outer.md) — (fact; s) outer\n")

    problems = _report(root)["directories"][0]["problems"]

    assert problems == ["deep.md: no MEMORY.md line"]


def test_index_near_cap_and_project_path(root: Path) -> None:
    """Catches an index about to be truncated at load, and a project whose checkout is gone."""
    project = root / "-proj"
    (project / "memory" / "MEMORY.md").write_text("".join(f"- line {n}\n" for n in range(185)))
    (project / "s.jsonl").write_text(json.dumps({"type": "x"}) + "\n" + json.dumps({"cwd": "/nonexistent/x"}) + "\n")

    directory = _report(root)["directories"][0]

    assert directory["index"]["near_cap"] is True
    assert directory["project_path"] == "/nonexistent/x"
    assert directory["project_exists"] is False


def test_record_saves_the_sweep_date_for_the_next_since(root: Path, tmp_path: Path, monkeypatch) -> None:
    """Catches a sweep that forgets where it left off, or leaves the trial review no numbers."""
    monkeypatch.setattr(memory, "SWEEP_STATE", tmp_path / "state.json")
    monkeypatch.setattr(memory, "SWEEP_LOG", tmp_path / "log.jsonl")

    memory.sweep(root, TODAY, None, record=True)

    assert memory.read_last_sweep() == TODAY
    logged = [json.loads(line) for line in (tmp_path / "log.jsonl").read_text().splitlines()]
    assert logged == [{"date": TODAY.isoformat(), "summary": {"problems": 0}}]
    assert memory.sweep(root, TODAY, None, record=False)["since"] == TODAY.isoformat()


def test_retier_updates_the_file_and_its_index_line(root: Path) -> None:
    mem = root / "-proj" / "memory"
    path = _memory(mem, "m", _lesson("observation", ["- 2026-11-01 correction (a): x"]),
                   index_hook="(observation; scope) hook")

    memory.retier(path, "pattern")

    assert "Tier: pattern" in path.read_text()
    assert "(pattern; scope) hook" in (mem / "MEMORY.md").read_text()
    assert _report(root)["directories"][0]["problems"] == []


def test_trash_moves_the_file_and_keeps_a_copy_of_the_index(root: Path, tmp_path: Path, monkeypatch) -> None:
    """Catches a deletion that cannot be undone, or one that leaves a dangling index line."""
    monkeypatch.setattr(memory, "TRASH_DIR", tmp_path / "trash")
    mem = root / "-proj" / "memory"
    keep = _memory(mem, "keep", _lesson("fact", []), index_hook="(fact) keep")
    gone = _memory(mem, "gone", _lesson("fact", []), index_hook="(fact) gone")

    result = memory.trash(gone, TODAY)

    trashed = Path(result["trashed_to"])
    assert not gone.exists() and keep.exists()
    assert trashed == tmp_path / "trash" / TODAY.isoformat() / "-proj" / "gone.md"
    assert trashed.read_text().startswith("---\nname: gone")
    assert "gone.md" not in (mem / "MEMORY.md").read_text()
    assert "keep.md" in (mem / "MEMORY.md").read_text()
    copies = list(trashed.parent.glob("MEMORY.md.*"))
    assert copies and "gone.md" in copies[0].read_text()


def test_two_trashes_in_one_second_keep_both_index_backups(root: Path, monkeypatch) -> None:
    """Catches a second backup written over the first, which loses the only copy of an index line."""

    class Frozen(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 1, 12, 0, 0)

    monkeypatch.setattr(memory.dt, "datetime", Frozen)
    mem = root / "-proj" / "memory"
    first = _memory(mem, "first", _lesson("fact", []), index_hook="(fact) first")
    second = _memory(mem, "second", _lesson("fact", []), index_hook="(fact) second")

    memory.trash(first, TODAY)
    result = memory.trash(second, TODAY)

    copies = [p.read_text() for p in Path(result["trashed_to"]).parent.glob("MEMORY.md.*")]
    assert len(copies) == 2
    assert any("first.md" in text for text in copies)


def test_trash_refuses_the_index(root: Path) -> None:
    (root / "-proj" / "memory" / "MEMORY.md").write_text("")
    with pytest.raises(memory.MemoryError_):
        memory.trash(root / "-proj" / "memory" / "MEMORY.md", TODAY)


def test_retier_updates_the_line_in_a_hub(root: Path) -> None:
    """Catches a retier that leaves a stale tier on a hub line, so the sweep reports drift the tool just made."""
    mem = root / "-proj" / "memory"
    path = _memory(mem, "m", _lesson("observation", ["- 2026-11-01 correction (a): x"]))
    hub = _hub(mem, "hub_group", ["- [M](m.md) — (observation; scope) hook"])
    (mem / "MEMORY.md").write_text("- [Group](hub_group.md) — (fact; group) hub\n")

    result = memory.retier(path, "pattern")

    assert result["index_updated"] is True
    assert "(pattern; scope) hook" in hub.read_text()
    assert "(fact; group) hub" in (mem / "MEMORY.md").read_text()
    assert _report(root)["directories"][0]["problems"] == []


def test_trash_removes_the_line_from_a_hub_and_keeps_a_copy_of_it(root: Path, tmp_path: Path, monkeypatch) -> None:
    """Catches a trash that leaves a dangling hub line, or one that discards the hub with no way back."""
    monkeypatch.setattr(memory, "TRASH_DIR", tmp_path / "trash")
    mem = root / "-proj" / "memory"
    gone = _memory(mem, "gone", _lesson("fact", []))
    _memory(mem, "keep", _lesson("fact", []))
    hub = _hub(mem, "hub_group", ["- [Gone](gone.md) — (fact; s) g", "- [Keep](keep.md) — (fact; s) k"])
    (mem / "MEMORY.md").write_text("- [Group](hub_group.md) — (fact; group) hub\n")

    result = memory.trash(gone, TODAY)

    assert result["index_lines_removed"] == 1
    assert "gone.md" not in hub.read_text() and "keep.md" in hub.read_text()
    copies = list(Path(result["trashed_to"]).parent.glob("hub_group.md.*"))
    assert copies and "gone.md" in copies[0].read_text()
    assert _report(root)["directories"][0]["problems"] == []


def test_trash_refuses_a_hub(root: Path) -> None:
    """Catches a hub trashed as a memory, which leaves every memory it groups with no index line."""
    hub = _hub(root / "-proj" / "memory", "hub_group", [])
    with pytest.raises(memory.MemoryError_):
        memory.trash(hub, TODAY)
    assert hub.exists()


# --- churn --------------------------------------------------------------------------------------


def _git(repo: Path, *args: str, date: str = "2026-11-20T12:00:00") -> str:
    env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True, env=env).stdout


def _commit(repo: Path, files: dict[str, str], subject: str, date: str = "2026-11-20T12:00:00") -> None:
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
        _git(repo, "add", path)
    _git(repo, "commit", "-q", "-m", subject, date=date)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    return repo


RULE = "# Rule\n\n## Alpha\n\na1\na2\n\n## Beta\n\nb1\nb2\n"


def _sections(result: dict) -> dict[tuple[str, str], list[str]]:
    return {(s["file"], s["section"]): [c["subject"] for c in s["commits"]] for s in result["sections"]}


def test_churn_maps_each_line_to_its_own_section(repo: Path) -> None:
    """Catches a hunk spanning two sections credited to one, and deletions mapped by the new text."""
    _commit(repo, {"rules/r.md": RULE}, "add")
    _commit(repo, {"rules/r.md": RULE.replace("a2\n\n## Beta\n\nb1", "a2 edited\n\n## Beta\n\nb1 edited")}, "span")
    _commit(repo, {"rules/r.md": RULE.replace("a2\n\n## Beta\n\nb1", "a2 edited\n\n## Beta\n\nb1 edited").replace(
        "b2\n", "")}, "drop b2")

    result = memory.churn(repo, ["rules"], dt.date(2026, 11, 1), min_commits=1)
    sections = _sections(result)

    assert sections[("rules/r.md", "## Alpha")] == ["add", "span"]
    assert sections[("rules/r.md", "## Beta")] == ["add", "span", "drop b2"]
    beta = next(s for s in result["sections"] if s["section"] == "## Beta")
    assert beta["commits"][-1]["removed"] == 1 and beta["commits"][-1]["added"] == 0


def test_churn_follows_heading_and_file_renames(repo: Path) -> None:
    """Catches one section's history split across its old and new names."""
    _commit(repo, {"rules/r.md": RULE}, "add")
    _commit(repo, {"rules/r.md": RULE.replace("a1", "a1 edited")}, "edit alpha")
    renamed = RULE.replace("## Alpha", "## First").replace("a1", "a1 edited")
    _commit(repo, {"rules/r.md": renamed}, "rename heading")
    _git(repo, "mv", "rules/r.md", "rules/s.md")
    _git(repo, "commit", "-q", "-m", "rename file", date="2026-11-21T12:00:00")
    _commit(repo, {"rules/s.md": renamed.replace("a2", "a2 edited")}, "edit first", date="2026-11-22T12:00:00")

    sections = _sections(memory.churn(repo, ["rules"], dt.date(2026, 11, 1), min_commits=1))

    assert sections[("rules/s.md", "## First")] == ["add", "edit alpha", "rename heading", "edit first"]
    assert not any(section == "## Alpha" for _, section in sections)
    assert not any(path == "rules/r.md" for path, _ in sections)


def test_churn_respects_the_window_and_min_commits(repo: Path) -> None:
    _commit(repo, {"rules/r.md": RULE}, "old", date="2026-09-01T12:00:00")
    _commit(repo, {"rules/r.md": RULE.replace("a1", "x")}, "one")
    _commit(repo, {"rules/r.md": RULE.replace("a1", "y")}, "two")
    _commit(repo, {"rules/r.md": RULE.replace("a1", "y").replace("b1", "z")}, "beta")

    sections = _sections(memory.churn(repo, ["rules"], dt.date(2026, 11, 1), min_commits=2))

    assert sections == {("rules/r.md", "## Alpha"): ["one", "two"]}


def test_headings_ignore_fenced_code() -> None:
    text = "## Real\n\n```markdown\n## Not a heading\n```\n\nafter\n"

    assert memory.headings(text)[-1] == "## Real"
