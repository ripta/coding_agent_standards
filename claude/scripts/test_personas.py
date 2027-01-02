"""Tests for the persona lens format, its heading check, and the persona agent definition.

The heading check runs against synthetic lens trees built in a temp dir, so each failure case is
proven on its own. The real tree is checked too. Its lens list and the parts the heading check cannot
see are pinned here.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parent
CLAUDE = SCRIPTS.parent

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(CLAUDE / "skills" / "persona-panel"))

import panel  # noqa: E402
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


SHIPPED_LENSES = {
    "altitude": ["junior", "principal"],
    "org": ["collaborative", "siloed"],
    "roles": [
        "app-engineer",
        "compliance",
        "data-consumer",
        "data-producer",
        "downstream-api-consumer",
        "end-user",
        "finops",
        "infrastructure-engineer",
        "interface-owner",
        "platform-engineer",
        "product-owner",
        "security-engineer",
        "sre",
    ],
    "situations": ["design-review", "incident-command", "maintenance", "on-call", "onboarding", "planning"],
}


def shipped_sections(spec: str) -> dict:
    [(_, text)] = personas.resolve(CLAUDE / "personas", [spec])
    return {heading: " ".join(" ".join(body).split()) for heading, body in personas.sections(text).items()}


def test_the_shipped_tree_holds_exactly_the_listed_lenses() -> None:
    # Catches a lens renamed or removed, which would stop a panel at resolve, and one added unlisted.
    root = CLAUDE / "personas"
    assert {axis: personas.lens_names(root, axis) for axis in personas.AXES} == SHIPPED_LENSES


def test_the_security_lens_keeps_its_abuse_cases_defensive() -> None:
    # Catches losing an abuse-case actor or the limit on exploit steps. It cannot judge the advice.
    abuse = shipped_sections("roles/security-engineer")["Abuse cases"].lower()
    for phrase in ("careless caller", "compromised service", "insider", "never write exploit steps"):
        assert phrase in abuse, phrase
    assert abuse.count("mitigate with") == 3


NON_ENGINEERING = ["compliance", "end-user", "finops", "product-owner"]


def composed_role(role: str, *composed: str) -> dict:
    """Return the sections a hat composing these lenses reads from a role lens."""
    spec = f"roles/{role}"
    [(_, text)] = personas.resolve(CLAUDE / "personas", [spec])
    shaped = panel.shape_lens(spec, text, [spec, *composed])
    return {heading: " ".join(" ".join(body).split()) for heading, body in personas.sections(shaped).items()}


@pytest.mark.parametrize("altitude", SHIPPED_LENSES["altitude"])
@pytest.mark.parametrize("role", NON_ENGINEERING)
def test_a_non_engineering_role_replaces_the_generic_altitude_shift(role: str, altitude: str) -> None:
    # A role note beats the altitude lens only where they disagree. Without this opener the hat still
    # reads that it knows past incidents, or may roll back.
    note = composed_role(role, f"altitude/{altitude}")["Altitude"]
    assert note.startswith(f"- {altitude}: The generic shift does not apply to this role. ")


@pytest.mark.parametrize("org", SHIPPED_LENSES["org"])
def test_the_end_user_gets_no_access_from_an_org_shift(org: str) -> None:
    # The org lenses say what a team can read, and an end user is on no team.
    body = composed_role("end-user", f"org/{org}")[f"Org: {org}"]
    assert "describes the company's teams. It gives you no access." in body


def test_the_end_user_states_a_working_level_baseline() -> None:
    [(_, text)] = personas.resolve(CLAUDE / "personas", ["roles/end-user"])
    assert "neither new to the product nor an expert" in " ".join(text.split())


def test_the_platform_engineer_cannot_see_the_error_budget() -> None:
    # The budget is the SRE's. A platform hat that reads it loses the tension between the two.
    assert "cannot see a team's error budget" in shipped_sections("roles/platform-engineer")["Ignorance"]


@pytest.mark.parametrize("lens", SHIPPED_LENSES["situations"])
def test_no_situation_question_uses_a_word_that_cases_often_hold(lens: str) -> None:
    # `plan` refuses a question holding a word that only one variant uses. Alert text often says these.
    text = (CLAUDE / "personas" / "situations" / f"{lens}.md").read_text()
    for question in panel._situation_questions(text):
        assert panel._vet_question(question, ["anything", "cause", "exactly"], lens) is None, question


def test_no_shipped_lens_names_the_experiment() -> None:
    # A hat reads its lens text verbatim, so these words would unblind it.
    words = re.compile(r"\b(trials?|panels?|hypothes[ie]s|variants?|alert design)\b", re.I)
    lenses = sorted((CLAUDE / "personas").glob("*/*.md"))
    assert lenses
    for lens in lenses:
        assert not words.search(" ".join(lens.read_text().split())), lens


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
