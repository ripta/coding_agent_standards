"""Tests for the persona lens format, its heading check, and the persona agent definition.

The heading check runs against synthetic lens trees built in a temp dir, so each failure case is
proven on its own. The real tree is checked too, and passes vacuously until lenses exist.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parent
CLAUDE = SCRIPTS.parent

sys.path.insert(0, str(SCRIPTS))

import personas  # noqa: E402


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def role_text(orgs=("siloed",), altitudes=("junior",), extra: str = "") -> str:
    parts = ["# Role\n", "## Accountability\n\nPaged when it breaks.\n", "## Ignorance\n\nCannot see the metric.\n"]
    for org in orgs:
        parts.append(f"## Org: {org}\n\nSees only the contract.\n")
    bullets = "".join(f"- {name}: the generic shift holds\n" for name in altitudes)
    parts.append(f"## Altitude\n\n{bullets}")
    return "\n".join(parts) + extra


def build(tmp_path: Path, *, orgs=("siloed",), altitudes=("junior",), role: str | None = None) -> Path:
    root = tmp_path / "personas"
    for org in orgs:
        write(root / "org" / f"{org}.md", f"# {org}\n\n## Shift\n\nSees less.\n")
    for altitude in altitudes:
        write(root / "altitude" / f"{altitude}.md", f"# {altitude}\n\n## Shift\n\nSees detail.\n")
    write(root / "situations" / "on-call.md", "# On call\n\n## Questions\n\n- What would you do next?\n")
    write(root / "roles" / "sre.md", role if role is not None else role_text(orgs, altitudes))
    return root


def test_a_complete_tree_passes(tmp_path: Path) -> None:
    assert personas.check(build(tmp_path)) == []


def test_a_role_without_an_org_section_fails(tmp_path: Path) -> None:
    root = build(tmp_path, orgs=("siloed", "collaborative"), role=role_text(orgs=("siloed",)))
    problems = personas.check(root)
    assert len(problems) == 1
    assert "roles/sre.md" in problems[0] and "Org: collaborative" in problems[0]


def test_a_new_org_lens_fails_every_role_until_it_has_a_section(tmp_path: Path) -> None:
    root = build(tmp_path)
    assert personas.check(root) == []
    write(root / "org" / "collaborative.md", "# c\n\n## Shift\n\nSees more.\n")
    assert any("Org: collaborative" in problem for problem in personas.check(root))


def test_a_role_without_an_altitude_section_fails(tmp_path: Path) -> None:
    text = role_text().split("## Altitude")[0]
    problems = personas.check(build(tmp_path, role=text))
    assert len(problems) == 1 and "Altitude" in problems[0]


def test_an_altitude_section_that_omits_an_altitude_with_a_file_fails(tmp_path: Path) -> None:
    root = build(tmp_path, altitudes=("junior", "principal"), role=role_text(altitudes=("junior",)))
    problems = personas.check(root)
    assert len(problems) == 1
    assert "principal" in problems[0] and "no entry" in problems[0]


def test_an_altitude_note_naming_an_altitude_without_a_file_fails(tmp_path: Path) -> None:
    root = build(tmp_path, altitudes=("junior",), role=role_text(altitudes=("junior", "staff")))
    problems = personas.check(root)
    assert len(problems) == 1
    assert "staff" in problems[0] and "no file" in problems[0]


def test_a_situation_without_questions_fails(tmp_path: Path) -> None:
    root = build(tmp_path)
    write(root / "situations" / "planning.md", "# Planning\n\nNo questions here.\n")
    problems = personas.check(root)
    assert len(problems) == 1
    assert "situations/planning.md" in problems[0] and "Questions" in problems[0]


def test_an_empty_section_fails(tmp_path: Path) -> None:
    root = build(tmp_path)
    write(root / "situations" / "planning.md", "# Planning\n\n## Questions\n\n")
    assert any("planning.md" in problem and "empty" in problem for problem in personas.check(root))


def test_an_org_or_altitude_lens_without_a_shift_fails(tmp_path: Path) -> None:
    root = build(tmp_path)
    write(root / "org" / "siloed.md", "# Siloed\n\nSees less.\n")
    write(root / "altitude" / "junior.md", "# Junior\n\nSees detail.\n")
    problems = personas.check(root)
    assert len(problems) == 2 and all("Shift" in problem for problem in problems)


def test_a_heading_inside_a_code_fence_does_not_count(tmp_path: Path) -> None:
    text = "# Planning\n\n```\n## Questions\n\n- fenced\n```\n"
    root = build(tmp_path)
    write(root / "situations" / "planning.md", text)
    assert any("planning.md" in problem and "Questions" in problem for problem in personas.check(root))


def test_an_unknown_axis_directory_fails(tmp_path: Path) -> None:
    root = build(tmp_path)
    write(root / "moods" / "grumpy.md", "# Grumpy\n")
    assert any("moods" in problem for problem in personas.check(root))


def test_a_missing_tree_has_nothing_to_check(tmp_path: Path) -> None:
    assert personas.check(tmp_path / "absent") == []


def test_the_shipped_lenses_pass_the_check() -> None:
    assert personas.check(CLAUDE / "personas") == []


TRIAL_HATS = [
    ["roles/app-engineer", "situations/on-call", "org/siloed", "altitude/junior"],
    ["roles/infrastructure-engineer", "situations/on-call", "org/siloed"],
    ["roles/sre", "situations/on-call", "org/siloed"],
]


@pytest.mark.parametrize("specs", TRIAL_HATS)
def test_the_trial_lenses_exist_in_the_shipped_tree(specs: list) -> None:
    # Catches renaming or removing a lens the trial needs, which would stop the panel at resolve.
    resolved = personas.resolve(CLAUDE / "personas", specs)
    assert [spec for spec, _ in resolved] == specs


# -- resolving a named lens -----------------------------------------------------------------


def test_resolve_returns_each_lens_text_in_order(tmp_path: Path) -> None:
    root = build(tmp_path)
    resolved = personas.resolve(root, ["roles/sre", "situations/on-call", "org/siloed"])
    assert [spec for spec, _ in resolved] == ["roles/sre", "situations/on-call", "org/siloed"]
    assert "Accountability" in resolved[0][1]


def test_resolve_stops_on_a_missing_lens_and_returns_nothing(tmp_path: Path) -> None:
    root = build(tmp_path)
    with pytest.raises(personas.MissingLens) as error:
        personas.resolve(root, ["roles/sre", "roles/ghost", "org/nowhere"])
    assert error.value.specs == ["roles/ghost", "org/nowhere"]


@pytest.mark.parametrize("spec", ["roles/../org/siloed", "../x", "roles", "roles/", "moods/grumpy", "roles/a/b", "/etc/passwd"])
def test_resolve_refuses_a_spec_that_is_not_a_known_axis_and_a_plain_name(tmp_path: Path, spec: str) -> None:
    root = build(tmp_path)
    with pytest.raises(personas.MissingLens):
        personas.resolve(root, [spec])


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPTS / "personas.py"), *args], capture_output=True, text=True)


def test_cli_resolve_prints_nothing_and_exits_1_when_a_lens_is_missing(tmp_path: Path) -> None:
    root = build(tmp_path)
    result = run_cli("resolve", "--root", str(root), "roles/sre", "roles/ghost")
    assert result.returncode == 1
    assert result.stdout == ""
    assert "roles/ghost" in result.stderr


def test_cli_resolve_labels_each_lens(tmp_path: Path) -> None:
    root = build(tmp_path)
    result = run_cli("resolve", "--root", str(root), "roles/sre", "org/siloed")
    assert result.returncode == 0
    assert result.stdout.index("roles/sre") < result.stdout.index("org/siloed")


def test_cli_check_exits_1_with_the_problems(tmp_path: Path) -> None:
    root = build(tmp_path, role="# Role\n")
    result = run_cli("check", "--root", str(root))
    assert result.returncode == 1
    assert "roles/sre.md" in result.stderr


@pytest.mark.parametrize("name", ["Planning", "on_call", "-planning", "design review"])
def test_a_lens_file_whose_name_resolve_would_reject_fails_the_check(tmp_path: Path, name: str) -> None:
    root = build(tmp_path)
    write(root / "situations" / f"{name}.md", "# x\n\n## Questions\n\n- What would you do?\n")
    problems = personas.check(root)
    assert any(f"situations/{name}.md" in problem and "name" in problem for problem in problems)


def test_a_name_with_a_trailing_newline_is_not_a_lens_name() -> None:
    assert not personas.valid_name("sre\n")
    assert personas.valid_name("on-call")


# -- the agent definition -------------------------------------------------------------------

AGENT = CLAUDE / "agents" / "persona.md"


def agent_parts() -> tuple[dict, str]:
    text = AGENT.read_text()
    end = text.index("\n---\n", 4)
    return yaml.safe_load(text[4:end]), text[end + 5:]


def test_agent_keeps_no_tools_and_no_claude_md() -> None:
    meta, _ = agent_parts()
    assert meta["name"] == "persona"
    assert meta["tools"] == []
    assert meta["omitClaudeMd"] is True


@pytest.mark.parametrize(
    "phrase",
    [
        "cannot know",
        "altitude note overrides",
        "never call the advisor",
        "never write exploit steps",
        "git status",
        "environment block",
        "stop and report",
    ],
)
def test_agent_protocol_states_each_rule(phrase: str) -> None:
    _, body = agent_parts()
    assert phrase in " ".join(body.lower().split())


def test_agent_quotes_its_blocks_after_the_answers() -> None:
    _, body = agent_parts()
    lowered = " ".join(body.lower().split())
    assert lowered.index("after you answer") < lowered.index("quote your git status")
