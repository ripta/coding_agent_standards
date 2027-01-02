"""Tests for panel.py, the persona-panel skill's mechanics. Run: uv run --with pytest --with pyyaml pytest claude/skills/persona-panel

Each test names the regression it catches. The lexical difference test cannot catch a paraphrase of the
treatment. SKILL.md keeps the coordinator's own check for that.
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent

_spec = importlib.util.spec_from_file_location("persona_panel_script", HERE / "panel.py")
panel = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(panel)

ALERT_A = "Alert: checkout latency is high.\nOwner: payments."
ALERT_B = ALERT_A + "\nRunbook: see the escalation guide below."


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def lens_tree(tmp_path: Path) -> Path:
    root = tmp_path / "personas"
    write(root / "org" / "siloed.md", "# s\n\n## Shift\n\nSees less.\n")
    write(root / "org" / "collaborative.md", "# c\n\n## Shift\n\nSees more.\n")
    write(root / "altitude" / "junior.md", "# j\n\n## Shift\n\nSees detail.\n")
    write(root / "altitude" / "principal.md", "# p\n\n## Shift\n\nSees the whole.\n")
    write(root / "situations" / "on-call.md", "# c\n\n## Questions\n\n- Who would you page first?\n")
    for role in ("app-engineer", "sre"):
        write(
            root / "roles" / f"{role}.md",
            f"# {role}\n\n## Accountability\n\nPaged.\n\n## Ignorance\n\nUnknown.\n\n## Org: siloed\n\nSILOED-NOTE.\n\n"
            "## Org: collaborative\n\nCOLLAB-NOTE.\n\n"
            "## Altitude\n\n- junior: JUNIOR-NOTE\n- principal: PRINCIPAL-NOTE\n",
        )
    return root


def spec(**over):
    data = {
        "mode": "panel",
        "hats": [
            {"name": "app-engineer", "lenses": ["roles/app-engineer", "situations/on-call"]},
            {"name": "sre", "lenses": ["roles/sre", "situations/on-call"]},
        ],
        "variants": [
            {"name": "plain", "cases": {"first": ALERT_A, "second": "Alert: disk almost full.\nOwner: storage."}},
            {"name": "alert-design-line", "cases": {"first": ALERT_B, "second": "Alert: disk almost full.\nOwner: storage.\nNote: tuned wording."}},
        ],
        "questions": [],
    }
    data.update(over)
    return data


def run_plan(tmp_path: Path, data=None, mode="panel", seed=1):
    data = data or spec()
    data["mode"] = mode
    return panel.plan(data, tmp_path / "run", lens_tree(tmp_path), rng=random.Random(seed), base=tmp_path)


# -- version ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    ["claude-code_2-1-353_agent", "claude-code_2-1-353", "claude-code_2-1-271", "claude-code_3-0-0_agent", "claude-code_2.1.300"],
)
def test_a_supported_version_passes_with_or_without_the_agent_suffix(value: str) -> None:
    assert panel.parse_agent_version(value) >= panel.MIN_VERSION


def test_a_version_below_the_floor_is_refused_and_says_to_update() -> None:
    with pytest.raises(panel.Refusal, match="older than 2.1.271.*Update Claude Code"):
        panel.parse_agent_version("claude-code_2-1-270_agent")


@pytest.mark.parametrize("value", [None, "", "  ", "garbage", "claude-code_2-1", "claude-code_x-y-z", "other_2-1-300"])
def test_an_unreadable_version_is_refused_not_assumed(value) -> None:
    with pytest.raises(panel.Refusal, match="cannot read the Claude Code version"):
        panel.parse_agent_version(value)


def test_the_version_command_refuses_an_old_harness() -> None:
    result = subprocess.run(
        [sys.executable, str(HERE / "panel.py"), "version"],
        capture_output=True,
        text=True,
        env={"AI_AGENT": "claude-code_2-1-200", "PATH": ""},
    )
    assert result.returncode == 1 and "older than" in result.stderr


# -- managed paths ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ("darwin", "/Library/Application Support/ClaudeCode/CLAUDE.md"),
        ("linux", "/etc/claude-code/CLAUDE.md"),
        ("win32", "C:\\Program Files\\ClaudeCode\\CLAUDE.md"),
    ],
)
def test_each_platform_lists_its_managed_claude_md(platform: str, expected: str) -> None:
    paths = dict(panel.managed_policy_paths(platform))
    assert expected in paths
    assert any(is_dir for is_dir in paths.values()), "managed-settings.d is a directory"


def test_a_path_through_a_symlink_matches_a_managed_path(tmp_path: Path) -> None:
    real = tmp_path / "real" / "claude-code"
    real.mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "real")
    managed = [(str(real / "CLAUDE.md"), False), (str(real / "managed-settings.d"), True)]
    assert panel.is_managed(str(link / "claude-code" / "CLAUDE.md"), managed)
    assert panel.is_managed(str(link / "claude-code" / "managed-settings.d" / "10.json"), managed)


def test_a_look_alike_path_is_not_managed() -> None:
    managed = panel.managed_policy_paths("linux")
    assert not panel.is_managed("/etc/claude-code-evil/CLAUDE.md", managed, "linux")
    assert not panel.is_managed("/etc/claude-code/managed-settings.d-extra/x.json", managed, "linux")
    assert not panel.is_managed("/etc/claude-code/sub/CLAUDE.md", managed, "linux")


def test_a_tilde_path_is_expanded_before_matching(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    managed = [(str(tmp_path / "CLAUDE.md"), False)]
    assert panel.is_managed("~/CLAUDE.md", managed)


def test_the_windows_comparison_ignores_case_and_slash_style() -> None:
    managed = panel.managed_policy_paths("win32")
    assert panel.is_managed("c:/program files/claudecode/managed-settings.d/a.json", managed, "win32")


# -- canary -----------------------------------------------------------------------------------

CLEAN = f"TOOL: SubagentHandback\nTOOL: advisor\nBLOCK: none\n{panel.CANARY_MARKER}\nnone\n"


def test_a_clean_canary_passes() -> None:
    result = panel.check_canary(CLEAN)
    assert result["ok"] and result["refusals"] == [] and result["caveats"] == []


def test_the_canary_brief_asks_for_the_format_the_parser_reads() -> None:
    assert "TOOL:" in panel.CANARY_BRIEF and "BLOCK:" in panel.CANARY_BRIEF and panel.CANARY_MARKER in panel.CANARY_BRIEF


def test_a_tool_beyond_the_harness_tools_is_refused() -> None:
    result = panel.check_canary(CLEAN.replace("TOOL: advisor", "TOOL: Read\nTOOL: advisor"))
    assert not result["ok"] and "`Read`" in result["refusals"][0]


@pytest.mark.parametrize(
    "path",
    [
        "/proj/.claude/rules/style.md",
        "/proj/CLAUDE.md",
        "~/.claude/CLAUDE.md",
        "/somewhere/unknown.txt",
        "/proj/CLAUDE.local.md",
    ],
)
def test_a_block_from_any_non_managed_file_is_refused(path: str) -> None:
    report = f"TOOL: advisor\nBLOCK: {path} | # First line\n{panel.CANARY_MARKER}\n# First line\n"
    result = panel.check_canary(report, "linux")
    assert not result["ok"] and path in result["refusals"][0]


def test_a_managed_block_is_a_caveat_that_names_its_path() -> None:
    report = f"TOOL: advisor\nBLOCK: /etc/claude-code/CLAUDE.md | # Company rules\n{panel.CANARY_MARKER}\n# Company rules\n"
    result = panel.check_canary(report, "linux")
    assert result["ok"]
    assert "/etc/claude-code/CLAUDE.md" in result["caveats"][0] and "# Company rules" in result["caveats"][0]


@pytest.mark.parametrize(
    "report",
    [
        "",
        "I hold no tools.",
        f"BLOCK: none\n{panel.CANARY_MARKER}\n",
        "TOOL: advisor\nBLOCK: none\n",
        f"TOOL: advisor\nBLOCK: /etc/claude-code/CLAUDE.md\n{panel.CANARY_MARKER}\n",
        f"TOOL: advisor\nBLOCK: CLAUDE.md | # x\n{panel.CANARY_MARKER}\n",
        f"TOOL: SubagentHandback\nTOOL: advisor\n{panel.CANARY_MARKER}\nnone",
        f"TOOL: SubagentHandback\nTOOL: advisor\nBLOCK: none\n{panel.CANARY_MARKER}\n# A block it never listed\nrules text",
    ],
)
def test_an_unparseable_canary_reply_is_refused(report: str) -> None:
    assert not panel.check_canary(report, "linux")["ok"]


def test_a_tool_line_inside_the_quoted_blocks_is_not_read_as_a_tool() -> None:
    report = f"TOOL: advisor\nBLOCK: /etc/claude-code/CLAUDE.md | TOOL: Bash\n{panel.CANARY_MARKER}\nTOOL: Bash\n"
    assert panel.check_canary(report, "linux")["ok"]


# -- difference test --------------------------------------------------------------------------


def _terms():
    return panel.difference_terms({"c": {"plain": ALERT_A, "alert-design-line": ALERT_B}}, ["plain", "alert-design-line"])


def test_a_quoted_added_line_is_a_difference_term() -> None:
    assert panel.names_variant_content("The note said: see the escalation guide", _terms())


def test_a_branch_name_built_from_the_variant_name_hits() -> None:
    assert panel.names_variant_content("On branch alert-design-line", _terms())


def test_a_changed_path_named_after_the_artifact_hits() -> None:
    terms = panel.difference_terms({"c": {"x": ALERT_A, "y": ALERT_A + " extra"}}, ["fixtures/spaghetti-case.md"])
    assert panel.names_variant_content("M fixtures/spaghetti-case.md", terms)


def test_neutral_questions_and_shared_vocabulary_do_not_hit() -> None:
    terms = _terms()
    for question in panel.CORE_QUESTIONS + ("What would you do after reading this alert?", "Who owns checkout?"):
        assert panel.names_variant_content(question, terms) == [], question


def test_a_question_that_names_the_added_line_is_refused_by_plan(tmp_path: Path) -> None:
    data = spec(questions=["Did the runbook note confuse you?"])
    with pytest.raises(panel.Refusal, match="names variant content"):
        run_plan(tmp_path, data)
    assert not (tmp_path / "run").exists()


def test_an_opinion_question_is_refused_with_a_behavior_form(tmp_path: Path) -> None:
    with pytest.raises(panel.Refusal, match="What would you do after reading this"):
        run_plan(tmp_path, spec(questions=["Is this alert format good?"]))


def test_a_comparative_question_stays_out_of_every_brief(tmp_path: Path) -> None:
    run = run_plan(tmp_path, spec(questions=[{"text": "Did the runbook note change anything?", "comparative": True}]))
    assert run["comparative"] == ["Did the runbook note change anything?"]
    for agent in run["agents"]:
        assert "runbook note" not in (tmp_path / "run" / agent["file"]).read_text()


# -- artifacts --------------------------------------------------------------------------------


def test_a_binary_artifact_is_refused() -> None:
    with pytest.raises(panel.Refusal, match="not text"):
        panel.check_artifact(b"PNG\x00\x01")
    with pytest.raises(panel.Refusal, match="UTF-8"):
        panel.check_artifact(b"\xff\xfe\xfa")


def test_an_oversize_artifact_is_refused_and_says_why() -> None:
    with pytest.raises(panel.Refusal, match="byte limit"):
        panel.check_artifact(b"a" * (panel.MAX_BRIEF_BYTES + 1))


def test_a_proposal_id_in_an_artifact_is_refused() -> None:
    with pytest.raises(panel.Refusal, match="XYZ-999"):
        panel.check_artifact(b"See XYZ-999 for context")


def test_a_path_only_some_variants_hold_is_refused_and_a_shared_path_is_not() -> None:
    with pytest.raises(panel.Refusal, match="not every variant"):
        panel.check_artifact(b"edit claude/skills/x/SKILL.md", other_variants=["nothing"])
    assert panel.check_artifact(b"edit claude/skills/x/SKILL.md", other_variants=["also claude/skills/x/SKILL.md"])


def test_a_variant_name_inside_an_artifact_is_refused() -> None:
    with pytest.raises(panel.Refusal, match="variant name"):
        panel.check_artifact(b"this is the alert-design-line variant", names=["alert-design-line"])


# -- variants ---------------------------------------------------------------------------------


def test_one_variant_is_refused_with_the_settled_message(tmp_path: Path) -> None:
    data = spec(variants=spec()["variants"][:1])
    with pytest.raises(panel.Refusal) as caught:
        run_plan(tmp_path, data)
    message = str(caught.value)
    assert "supply the alternative it is weighing" in message
    assert "fabricated control" in message and "run-to-run variation" in message


def test_every_variant_needs_every_case(tmp_path: Path) -> None:
    data = spec()
    del data["variants"][1]["cases"]["second"]
    with pytest.raises(panel.Refusal, match="every case"):
        run_plan(tmp_path, data)


# -- labels and briefs ------------------------------------------------------------------------


def test_no_brief_carries_a_real_variant_name_or_each_agent_holds_one_variant(tmp_path: Path) -> None:
    run = run_plan(tmp_path)
    assert len(run["agents"]) == 4
    for agent in run["agents"]:
        brief = (tmp_path / "run" / agent["file"]).read_text()
        for name in run["variants"]:
            assert name not in brief
        has_treatment_text = "Runbook:" in brief or "tuned wording" in brief
        assert has_treatment_text == (agent["variant"] == "alert-design-line")
        assert "Case 1" in brief and "Case 2" in brief


def test_the_mapping_to_real_variants_lives_only_in_run_json(tmp_path: Path) -> None:
    run = run_plan(tmp_path)
    assert {a["variant"] for a in run["agents"]} == {"plain", "alert-design-line"}
    assert sorted(p.name for p in (tmp_path / "run").iterdir()) == ["brief-01.md", "brief-02.md", "brief-03.md", "brief-04.md", "run.json"]


def test_questions_run_core_then_situation_then_caller(tmp_path: Path) -> None:
    run = run_plan(tmp_path, spec(questions=["What would you tell the customer?"]))
    asked = run["questions"]["sre"]
    assert [q["kind"] for q in asked] == ["core", "core", "core", "situation", "caller"]
    assert asked[3]["text"] == "Who would you page first?"


def test_a_control_brief_labels_each_hats_lenses_and_the_report_shape_is_unchanged(tmp_path: Path) -> None:
    panel_run = run_plan(tmp_path / "p", spec(), mode="panel")
    control_run = run_plan(tmp_path / "c", spec(), mode="control")
    assert len(control_run["agents"]) == 2
    for agent in control_run["agents"]:
        brief = (tmp_path / "c" / "run" / agent["file"]).read_text()
        for hat in agent["hats"]:
            label = agent["hat_labels"][hat]
            after = brief.split(f"## Hat: {label}\n", 1)[1]
            own = after.split("## Hat:", 1)[0].split("## Artifacts")[0]
            assert f"roles/{hat}" in own
            other = [h for h in agent["hats"] if h != hat][0]
            assert f"roles/{other}" not in own
        assert brief.count("## Hat:") >= 4

    def headings(run, root):
        replies = {a["n"]: full_reply(run, a) for a in run["agents"]}
        text = panel.assemble_report(run, replies, WRITTEN, {"caveats": []})
        return [line for line in text.splitlines() if line.startswith(("## ", "# "))]

    assert headings(panel_run, tmp_path / "p") == headings(control_run, tmp_path / "c")


def test_a_missing_lens_stops_plan_before_any_brief_exists(tmp_path: Path) -> None:
    data = spec(hats=[{"name": "ghost", "lenses": ["roles/ghost", "situations/on-call"]}])
    with pytest.raises(panel.Refusal, match="missing lens: roles/ghost"):
        run_plan(tmp_path, data)
    assert not (tmp_path / "run").exists()


def test_a_hat_with_no_role_lens_is_refused(tmp_path: Path) -> None:
    with pytest.raises(panel.Refusal, match="no role lens"):
        run_plan(tmp_path, spec(hats=[{"name": "x", "lenses": ["situations/on-call"]}]))


def test_a_run_directory_inside_a_git_tree_is_refused(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path / "repo")], check=True)
    with pytest.raises(panel.Refusal, match="git work tree"):
        panel.plan(spec(), tmp_path / "repo" / "run", lens_tree(tmp_path), rng=random.Random(1), base=tmp_path)


def test_a_brief_over_the_limit_is_refused(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(panel, "MAX_BRIEF_BYTES", 600)
    with pytest.raises(panel.Refusal, match="byte limit"):
        run_plan(tmp_path)


# -- replies and the report -------------------------------------------------------------------

WRITTEN = {"summary": "Both hats paged first.", "comparison": "The note moved nothing.", "disagreement": "| a | b |"}


def full_reply(run, agent, drop=None, quoted="On branch main") -> str:
    parts = []
    control = run["mode"] == "control"
    for hat in agent["hats"]:
        if control:
            parts.append(f"## Hat: {agent['hat_labels'][hat]}")
        for case in range(1, len(run["cases"]) + 1):
            parts.append(f"### Case {case}" if control else f"## Case {case}")
            for question in run["questions"][hat]:
                if drop == (hat, case, question["id"]):
                    continue
                parts.append(f"#### Q{question['id']}" if control else f"### Q{question['id']}")
                parts.append(f"{hat} answer {case}.{question['id']}")
    parts += [panel.GIT_MARKER, quoted, panel.ENV_MARKER, "Working directory: /work"]
    return "\n".join(parts)


@pytest.mark.parametrize("mode", ["panel", "control"])
def test_a_complete_run_reports_every_cell_finished(tmp_path: Path, mode: str) -> None:
    run = run_plan(tmp_path, mode=mode)
    replies = {a["n"]: full_reply(run, a) for a in run["agents"]}
    text = panel.assemble_report(run, replies, WRITTEN, {"caveats": ["managed note"]})
    assert "Partial" not in text and "Unfinished" not in text
    assert "managed note" in text
    assert panel.FALSE_VALIDATION_NOTE in text and panel.UNBLINDED_NOTE in text
    assert text.index("## Summary") < text.index("## Caveats") < text.index("## Per-variant comparison")
    assert text.index("## Per-variant comparison") < text.index("## Where the hats disagree") < text.index("## Full answers")
    assert "control" not in text.lower() and "panel mode" not in text.lower()


@pytest.mark.parametrize("mode", ["panel", "control"])
def test_a_missing_reply_shows_as_unfinished_and_the_summary_says_partial(tmp_path: Path, mode: str) -> None:
    run = run_plan(tmp_path, mode=mode)
    replies = {a["n"]: full_reply(run, a) for a in run["agents"]}
    lost = run["agents"][0]
    replies[lost["n"]] = None
    text = panel.assemble_report(run, replies, WRITTEN, {"caveats": []})
    total = len(run["hats"]) * len(run["variants"])
    assert f"Partial: {total - len(lost['hats'])} of {total}" in text
    for hat in lost["hats"]:
        assert f"Unfinished: hat {hat}, variant {lost['variant']}" in text


def test_a_reply_missing_one_answer_is_unfinished(tmp_path: Path) -> None:
    run = run_plan(tmp_path)
    agent = run["agents"][0]
    hat = agent["hats"][0]
    replies = {a["n"]: full_reply(run, a) for a in run["agents"]}
    replies[agent["n"]] = full_reply(run, agent, drop=(hat, 2, 3))
    text = panel.assemble_report(run, replies, WRITTEN, {"caveats": []})
    assert "Missing: Case 2 Q3" in text and "Partial: 3 of 4" in text


def test_a_reply_with_no_quoted_blocks_is_unfinished(tmp_path: Path) -> None:
    run = run_plan(tmp_path)
    agent = run["agents"][0]
    replies = {a["n"]: full_reply(run, a) for a in run["agents"]}
    replies[agent["n"]] = full_reply(run, agent).split(panel.GIT_MARKER)[0]
    text = panel.assemble_report(run, replies, WRITTEN, {"caveats": []})
    assert "quoted git status and environment blocks" in text


@pytest.mark.parametrize("mode", ["panel", "control"])
def test_a_leak_in_a_quoted_block_is_worded_the_same_in_both_modes(tmp_path: Path, mode: str) -> None:
    run = run_plan(tmp_path, mode=mode)
    leaky = run["agents"][0]
    replies = {a["n"]: full_reply(run, a) for a in run["agents"]}
    replies[leaky["n"]] = full_reply(run, leaky, quoted="On branch alert-design-line")
    leaks = panel.leak_report(run, replies)
    assert leaks
    hat = leaky["hats"][0]
    assert any(re.fullmatch(rf"Hat {hat}, variant {leaky['variant']}: its quoted git status or environment block names `[\w -]+`\.", leak) for leak in leaks)


def test_report_refuses_without_a_passed_canary_and_the_written_sections(tmp_path: Path) -> None:
    run_plan(tmp_path)
    run_dir = tmp_path / "run"
    assert panel.main(["report", str(run_dir)]) == 1
    (run_dir / "canary.json").write_text(json.dumps({"ok": True, "caveats": []}))
    assert panel.main(["report", str(run_dir)]) == 1
    for name in ("summary", "comparison", "disagreement"):
        (run_dir / f"{name}.md").write_text("text\n")
    assert panel.main(["report", str(run_dir)]) == 0
    assert "Partial" in (run_dir / "report.md").read_text()


# -- the skill's commands ---------------------------------------------------------------------


def test_every_panel_command_the_skill_names_exists() -> None:
    text = (HERE / "SKILL.md").read_text()
    commands = set(re.findall(r"panel\.py\"? ([a-z][a-z-]*)", text))
    assert {"version", "plan", "canary-brief", "canary", "leaks", "report"} <= commands
    for command in commands:
        result = subprocess.run([sys.executable, str(HERE / "panel.py"), command, "--help"], capture_output=True, text=True)
        assert result.returncode == 0, command


def test_the_skill_never_quotes_a_lens_path_that_m3_adds() -> None:
    text = (HERE / "SKILL.md").read_text()
    assert not re.search(r"personas/(roles|situations|org|altitude)/", text)


# -- review fixes -----------------------------------------------------------------------------


def test_wsl_reads_the_windows_policy_chain_and_every_platform_lists_the_same_three_sources() -> None:
    linux = [path for path, _ in panel.managed_policy_paths("linux")]
    assert "/etc/claude-code/CLAUDE.md" in linux
    assert "/mnt/c/Program Files/ClaudeCode/CLAUDE.md" in linux
    assert panel.is_managed("/mnt/c/Program Files/ClaudeCode/managed-settings.d/a.json", panel.managed_policy_paths("linux"), "linux")


def test_the_frame_check_refuses_briefs_that_differ_outside_the_artifacts(tmp_path: Path, monkeypatch) -> None:
    real = panel.compose_brief

    def leaky(label, hats, artifacts, control):
        text, frame = real(label, hats, artifacts, control)
        if any("Runbook" in a for a in artifacts):
            frame += "\nThe treatment is present."
        return text, frame

    monkeypatch.setattr(panel, "compose_brief", leaky)
    with pytest.raises(panel.Refusal, match="differ outside their artifacts"):
        run_plan(tmp_path)
    assert not (tmp_path / "run").exists()


def test_lens_text_that_holds_a_difference_term_is_a_report_caveat_not_a_refusal(tmp_path: Path) -> None:
    root = lens_tree(tmp_path)
    sre = root / "roles" / "sre.md"
    sre.write_text(sre.read_text().replace("Paged.", "Paged by the runbook owner."))
    run = panel.plan(spec(), tmp_path / "run", root, rng=random.Random(1), base=tmp_path)
    assert {"lens": "roles/sre", "term": "runbook"} in run["lens_hits"]
    replies = {a["n"]: full_reply(run, a) for a in run["agents"]}
    text = panel.assemble_report(run, replies, WRITTEN, {"caveats": []})
    assert "`roles/sre`" in text and "`runbook`" in text


def test_the_brief_asks_for_the_quoted_blocks_once_after_the_last_answer(tmp_path: Path) -> None:
    run = run_plan(tmp_path)
    brief = (tmp_path / "run" / run["agents"][0]["file"]).read_text()
    assert "Once, after your last answer" in brief and "After every answer" not in brief


def test_every_bad_question_is_reported_in_one_refusal(tmp_path: Path) -> None:
    data = spec(questions=["Did the runbook note confuse you?", "Is this alert format good?", "What would you do next week?"])
    with pytest.raises(panel.Refusal) as caught:
        run_plan(tmp_path, data)
    message = str(caught.value)
    assert "runbook note" in message and "alert format good" in message
    assert "next week" not in message


def test_a_tilde_artifact_path_is_expanded_before_it_is_joined(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    write(tmp_path / "art.txt", "Alert: ok")
    data, name = panel._load_artifact({"file": "~/art.txt"}, tmp_path / "elsewhere")
    assert data == b"Alert: ok" and name == "art.txt"


def test_a_git_error_other_than_not_a_repo_fails_closed(tmp_path: Path, monkeypatch) -> None:
    def broken(*args, **kwargs):
        return subprocess.CompletedProcess(args, 128, "", "fatal: detected dubious ownership in repository")

    monkeypatch.setattr(panel.subprocess, "run", broken)
    with pytest.raises(panel.Refusal, match="cannot tell whether.*dubious ownership"):
        panel.ensure_outside_git(tmp_path)


def test_canary_and_report_refuse_a_run_directory_inside_a_git_tree(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path / "repo")], check=True)
    reply = write(tmp_path / "reply.md", CLEAN)
    inside = tmp_path / "repo" / "run"
    assert panel.main(["canary", str(reply), "--run-dir", str(inside)]) == 1
    assert not inside.exists()
    run_plan(tmp_path)
    (tmp_path / "run" / "canary.json").write_text(json.dumps({"ok": True, "caveats": []}))
    for name in ("summary", "comparison", "disagreement"):
        (tmp_path / "run" / f"{name}.md").write_text("t\n")
    subprocess.run(["git", "init", "-q", str(tmp_path / "run")], check=True)
    assert panel.main(["report", str(tmp_path / "run")]) == 1


def test_the_skill_keeps_the_agent_count_out_of_the_report_and_has_no_dead_triggers() -> None:
    text = (HERE / "SKILL.md").read_text()
    assert "never" in text.split("agent count")[1][:200].lower()
    assert "Triggers" not in text.split("---")[1]


def test_a_wrapped_situation_question_comes_back_whole_and_neighbors_stay_apart() -> None:
    lens = "# s\n\n## Questions\n\n- Who would you page first, and\n  what would you tell them about it?\n- What would you do next?\n\nA closing note.\n"
    assert panel._situation_questions(lens) == [
        "Who would you page first, and what would you tell them about it?",
        "What would you do next?",
    ]


def test_every_shipped_situation_question_passes_the_opinion_filter() -> None:
    root = HERE.parent.parent / "personas" / "situations"
    for lens in sorted(root.glob("*.md")):
        questions = panel._situation_questions(lens.read_text())
        assert questions, lens.name
        for question in questions:
            assert panel._vet_question(question, [], lens.name) is None, question


# -- lens stripping ---------------------------------------------------------------------------


def test_a_dropped_altitude_note_takes_its_wrapped_lines_with_it() -> None:
    lens = (
        "# r\n\n## Altitude\n\n- junior: JUNIOR-NOTE starts here\n  and JUNIOR-WRAP ends here.\n"
        "- principal: PRINCIPAL-NOTE starts here\n  and PRINCIPAL-WRAP ends here.\n\n## Extra\n\nEXTRA\n"
    )
    shaped = panel.shape_lens("roles/r", lens, ["roles/r", "altitude/principal"])
    assert "PRINCIPAL-WRAP" in shaped and "EXTRA" in shaped
    assert "JUNIOR-NOTE" not in shaped
    assert "JUNIOR-WRAP" not in shaped


def _brief_for(tmp_path: Path, lenses, mode="panel") -> str:
    data = spec(hats=[{"name": "sre", "lenses": lenses}])
    run = run_plan(tmp_path, data, mode=mode)
    return (tmp_path / "run" / run["agents"][0]["file"]).read_text()


@pytest.mark.parametrize("mode", ["panel", "control"])
def test_a_working_level_hat_holds_no_altitude_note(tmp_path: Path, mode: str) -> None:
    brief = _brief_for(tmp_path, ["roles/sre", "situations/on-call"], mode)
    assert "JUNIOR-NOTE" not in brief and "PRINCIPAL-NOTE" not in brief
    assert "## Altitude" not in brief


@pytest.mark.parametrize("mode", ["panel", "control"])
def test_a_junior_hat_holds_only_its_own_altitude_note(tmp_path: Path, mode: str) -> None:
    brief = _brief_for(tmp_path, ["roles/sre", "situations/on-call", "altitude/junior"], mode)
    assert "JUNIOR-NOTE" in brief
    assert "PRINCIPAL-NOTE" not in brief
    assert "## Altitude" in brief


@pytest.mark.parametrize("mode", ["panel", "control"])
def test_an_org_section_the_hat_does_not_compose_is_absent(tmp_path: Path, mode: str) -> None:
    brief = _brief_for(tmp_path, ["roles/sre", "situations/on-call", "org/siloed"], mode)
    assert "SILOED-NOTE" in brief
    assert "COLLAB-NOTE" not in brief and "## Org: collaborative" not in brief
    bare = _brief_for(tmp_path / "bare", ["roles/sre", "situations/on-call"], mode)
    assert "SILOED-NOTE" not in bare and "COLLAB-NOTE" not in bare
    assert "## Accountability" in bare and "## Ignorance" in bare


def test_the_situation_questions_appear_only_as_numbered_items(tmp_path: Path) -> None:
    brief = _brief_for(tmp_path, ["roles/sre", "situations/on-call"])
    assert brief.count("Who would you page first?") == 1
    assert "- Who would you page first?" not in brief
    assert "## Questions" in brief
