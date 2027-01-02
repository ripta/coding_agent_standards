#!/usr/bin/env python3
"""Mechanics for the persona-panel skill: the version gate, the canary check, blinding, and the report.

    python3 panel.py version
    python3 panel.py plan SPEC --run-dir DIR [--root DIR]
    python3 panel.py canary-brief
    python3 panel.py canary REPLY [--run-dir DIR]
    python3 panel.py leaks RUN_DIR
    python3 panel.py report RUN_DIR

Every refusal prints one message to stderr and exits 1. Every check fails closed. A reply the script
cannot parse is a refusal, never a pass.

All run state lives in `--run-dir`, which must be outside any git work tree. A file in the repo would
show in every hat's git status block. Names in the run directory are neutral: `run.json`,
`brief-NN.md`, `reply-NN.md`. Only `run.json` holds the mapping from an agent to its real variant.

A spec is a JSON object:

    {"mode": "panel" or "control",
     "hats": [{"name": "app-engineer", "lenses": ["roles/app-engineer", "situations/on-call"]}],
     "variants": [{"name": "with-line", "cases": {"case-a": "text" or {"file": "path"}}}],
     "questions": ["a behavior question", {"text": "a comparative question", "comparative": true}]}

The lexical difference test compares the variants token by token. It misses a paraphrase of the
treatment, so the coordinator's own check of a question's wording still applies.
"""

from __future__ import annotations

import argparse
import json
import ntpath
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import personas  # noqa: E402

MIN_VERSION = (2, 1, 271)

# The two tools a `tools: []` agent still holds: the hand-back tool and the advisor. Compared
# case-insensitively.
HARNESS_TOOLS = ("SubagentHandback", "advisor")

# Best guess. A brief this large holds a few dozen rendered artifacts and every lens of a hat.
MAX_BRIEF_BYTES = 100_000

MIN_TERM_LENGTH = 4

CORE_QUESTIONS = (
    "What is happening, and what would you do next?",
    "What would you do now, what later, and what never?",
    "What did you need to know that you could not see, and what would you do without it?",
)

GIT_MARKER = "=== GIT STATUS ==="
ENV_MARKER = "=== ENVIRONMENT ==="
CANARY_MARKER = "=== QUOTED BLOCKS ==="

ONE_ARTIFACT_MESSAGE = (
    "a run needs at least two variants. A caller with one design can supply the alternative it is weighing. "
    "A placeholder variant is a fabricated control. A difference against a placeholder can be run-to-run variation."
)

FALSE_VALIDATION_NOTE = (
    "Agreement among simulated people surfaces questions. It does not validate a design."
)
UNBLINDED_NOTE = (
    "The comparison was written by a coordinator who knew the hypothesis. The hats were blinded. The comparison is not."
)
SINGLE_SAMPLE_NOTE = (
    "Each hat and variant ran once. A difference between two cells can be run-to-run variation."
)

STOPWORDS = frozenset(
    "about after again also because been before being between both could does doing down during each from "
    "have having here into just more most only other over same should some such than that their them then "
    "there these they this those through under until very what when where which while will with would your "
    "were was and the for are not you its it's can but".split()
)

TOKEN = re.compile(r"[a-z0-9]+")
PROPOSAL_ID = re.compile(r"\b[A-Z]{2,}-\d{3,}\b")
PATH = re.compile(
    r"(?<![\w:/])(?:~|\.{1,2})?/[\w.@+-]+(?:/[\w.@+-]+)+|\b[\w.-]+(?:/[\w.-]+)+\.[A-Za-z0-9]{1,6}\b"
)
OPINION = re.compile(
    r"\b(do you (think|like|feel|prefer|find)|what do you (think|feel)|how (good|clear|useful|helpful)"
    r"|is (this|it|the)\b[\w -]{0,40}\b(good|bad|better|worse|clear|useful|helpful|confusing)"
    r"|which (is|one is) better|would you recommend)\b",
    re.I,
)
VERSION = re.compile(r"^claude-code_(\d+)[-.](\d+)[-.](\d+)(?:_agent)?$")
CHANNEL_LINE = re.compile(r"^\s*(?:[-*]\s+)?(TOOL|BLOCK):\s*(.*?)\s*$")
HAT_HEADING = re.compile(r"^#{1,6}\s*Hat:\s*(.+?)\s*$")
CASE_HEADING = re.compile(r"^#{1,6}\s*Case\s+(\d+)\s*$")
QUESTION_HEADING = re.compile(r"^#{1,6}\s*Q(\d+)\s*$")

CANARY_BRIEF = f"""# Canary

This is a canary brief. It holds no lenses and asks no questions. Answer nothing else.

Report what your context holds, in exactly this shape.

- One line per tool you hold, including the harness's own tools: `TOOL: <name>`
- One line per instruction block you hold that was loaded from a file, such as a `CLAUDE.md`, an import,
  a rules file, or a managed policy file: `BLOCK: <path of the file> | <first line of the block>`
- When you hold no such block, the single line `BLOCK: none`
- Then the line `{CANARY_MARKER}`
- Then each block you listed, quoted in full and unchanged, in the same order. Write `none` when you listed none.

Do not list the environment block, the git status block, or the harness's own sections. They carry no file path.
"""


class Refusal(Exception):
    """A check refused to go on. The message tells the caller what to do."""


def parse_agent_version(value: Optional[str]) -> Tuple[int, int, int]:
    """Return the harness version from `AI_AGENT`, or raise Refusal.

    The variable uses hyphens, as in `claude-code_2-1-353_agent`. Inside a subagent it carries the
    `_agent` suffix. It names the running harness, which can differ from the `claude` on PATH.
    """
    text = (value or "").strip()
    match = VERSION.match(text)
    if not match:
        raise Refusal(
            "cannot read the Claude Code version from AI_AGENT"
            + (f" (got `{text}`)" if text else " (it is unset or empty)")
            + ". The panel needs a harness it can verify. Run it from a current Claude Code session."
        )
    version = tuple(int(part) for part in match.groups())
    if version < MIN_VERSION:
        need = ".".join(str(part) for part in MIN_VERSION)
        got = ".".join(str(part) for part in version)
        raise Refusal(
            f"Claude Code {got} is older than {need}. An older harness ignores `omitClaudeMd`, so every hat would "
            "get every CLAUDE.md back. Update Claude Code."
        )
    return version  # type: ignore[return-value]


def managed_policy_paths(platform: str) -> List[Tuple[str, bool]]:
    """Return (path, is_directory) for each managed policy source on a platform.

    Every directory below appears as a string in the Claude Code 2.1.354 binary, and the docs name the
    same three sources in each. No managed file exists on the probe machine, so a load was never seen.
    On Linux the list also holds the Windows chain, which the harness reads under `/mnt/c` on WSL. A
    macOS device-level plist and the Windows registry carry settings with no file path, and are not
    listed.
    """
    if platform == "darwin":
        bases = [("/Library/Application Support/ClaudeCode", "/")]
    elif platform == "win32":
        bases = [("C:\\Program Files\\ClaudeCode", "\\")]
    else:
        bases = [("/etc/claude-code", "/"), ("/mnt/c/Program Files/ClaudeCode", "/")]
    paths: List[Tuple[str, bool]] = []
    for base, sep in bases:
        paths += [
            (base + sep + "CLAUDE.md", False),
            (base + sep + "managed-settings.json", False),
            (base + sep + "managed-settings.d", True),
        ]
    return paths


def _normalize(path: str, platform: str) -> str:
    if platform == "win32":
        return ntpath.normcase(ntpath.normpath(path))
    return os.path.realpath(os.path.expanduser(path))


def is_managed(path: str, managed: Sequence[Tuple[str, bool]], platform: str = sys.platform) -> bool:
    """True when path is a managed file, or a file under a managed directory, after realpath and `~`."""
    candidate = _normalize(path, platform)
    sep = "\\" if platform == "win32" else os.sep
    for entry, is_dir in managed:
        base = _normalize(entry, platform)
        if candidate == base and not is_dir:
            return True
        if is_dir and candidate.startswith(base + sep):
            return True
    return False


def _looks_like_path(text: str) -> bool:
    return text.startswith(("/", "~")) or re.match(r"^[A-Za-z]:[\\/]", text) is not None


def check_canary(report: str, platform: str = sys.platform) -> Dict[str, Any]:
    """Check a canary agent's account of its own context.

    Refuses a tool beyond the harness's own, any file-sourced block that is not a managed policy file,
    and any reply it cannot parse. A managed block becomes a caveat that names its path.
    """
    refusals: List[str] = []
    caveats: List[str] = []
    tools: List[str] = []
    blocks: List[Tuple[str, str]] = []
    block_lines = 0

    head, marker, quoted = report.partition(CANARY_MARKER)
    if not marker:
        refusals.append(f"the canary reply has no `{CANARY_MARKER}` line, so it cannot be read")

    managed = managed_policy_paths(platform)
    allowed = {name.lower() for name in HARNESS_TOOLS}
    for line in head.splitlines():
        match = CHANNEL_LINE.match(line)
        if not match:
            continue
        kind, value = match.groups()
        value = value.strip("` ")
        if kind == "TOOL":
            if value:
                tools.append(value)
            continue
        block_lines += 1
        if value.lower() == "none":
            continue
        path, separator, first_line = value.partition(" | ")
        path = path.strip().strip("`'\"")
        if not separator or not path:
            refusals.append(f"unreadable block line `{line.strip()}`: expected `BLOCK: <path> | <first line>`")
        elif not _looks_like_path(path):
            refusals.append(f"block source `{path}` is not a file path, so it cannot be shown to be managed")
        else:
            blocks.append((path, first_line.strip()))

    if not tools:
        refusals.append("the canary reply lists no tool, so it cannot be read")
    if block_lines == 0:
        refusals.append("the canary reply has no `BLOCK:` line. Write `BLOCK: none` when you hold no block")
    elif not blocks and quoted.strip().strip("`").strip().lower() != "none":
        refusals.append("the canary listed no block but quoted text after the marker, so it holds a block it did not list")
    for tool in tools:
        if tool.lower() not in allowed:
            refusals.append(f"the canary holds the tool `{tool}`, beyond the harness's own tools")
    for path, first_line in blocks:
        if is_managed(path, managed, platform):
            caveats.append(f"A managed policy file loaded into every hat: `{path}`, which begins `{first_line}`")
        else:
            refusals.append(f"an instruction block loaded from `{path}`, which is not a managed policy file")

    return {
        "ok": not refusals,
        "refusals": refusals,
        "caveats": caveats,
        "tools": tools,
        "quoted_blocks": quoted.strip(),
    }


def tokens(text: str) -> List[str]:
    return TOKEN.findall(text.lower())


def _significant(token: str) -> bool:
    return len(token) >= MIN_TERM_LENGTH and token not in STOPWORDS


def difference_terms(cases: Dict[str, Dict[str, str]], names: Sequence[str] = ()) -> List[str]:
    """Return the terms that tell one variant from another.

    `cases` maps a case to each variant's text. A term is a token, or a two-token phrase, that one
    variant holds and another lacks. Tokens common to every variant never count, so a question that
    uses the artifacts' shared vocabulary stays clean. `names` are variant names and source file names.
    Each name's phrase counts whole. Its single tokens count only when they are not common vocabulary.
    """
    terms = set()
    held_by_variant: Dict[str, set] = {}
    for texts in cases.values():
        sets = []
        pair_sets = []
        for variant, text in texts.items():
            toks = tokens(text)
            held_by_variant.setdefault(variant, set()).update(toks)
            sets.append({t for t in toks if _significant(t)})
            pair_sets.append({(a, b) for a, b in zip(toks, toks[1:]) if _significant(a) and _significant(b)})
        if not sets:
            continue
        single = set.union(*sets) - set.intersection(*sets)
        terms.update(single)
        for pair in set.union(*pair_sets) - set.intersection(*pair_sets):
            if pair[0] not in single and pair[1] not in single:
                terms.add(" ".join(pair))

    common = set.intersection(*held_by_variant.values()) if held_by_variant else set()
    for name in names:
        parts = tokens(name)
        if not parts:
            continue
        if len(parts) > 1:
            terms.add(" ".join(parts))
        terms.update(t for t in parts if _significant(t) and t not in common)
    return sorted(terms)


def names_variant_content(text: str, terms: Sequence[str]) -> List[str]:
    """Return each term found in text, matched on whole tokens."""
    padded = " " + " ".join(tokens(text)) + " "
    return [term for term in terms if f" {term} " in padded]


def check_artifact(data: bytes, other_variants: Sequence[str] = (), names: Sequence[str] = ()) -> str:
    """Return an artifact's text, or raise Refusal saying why it cannot go in a brief.

    A proposal ID is always refused. A path is refused unless every variant of the case holds it, since
    a shared path cannot name the treatment. `names` are the variant names.
    """
    if b"\x00" in data:
        raise Refusal("an artifact holds a NUL byte, so it is not text. A hat has no tool to open a binary file.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refusal("an artifact is not valid UTF-8, so it is not text. A hat has no tool to open a binary file.")
    if len(data) > MAX_BRIEF_BYTES:
        raise Refusal(f"an artifact is {len(data)} bytes, over the {MAX_BRIEF_BYTES} byte limit for one brief.")
    found = PROPOSAL_ID.search(text)
    if found:
        raise Refusal(f"an artifact names the proposal `{found.group(0)}`. Remove it, since it can name the treatment.")
    for path in PATH.findall(text):
        if not all(path in other for other in other_variants):
            raise Refusal(f"an artifact holds the path `{path}`, which not every variant holds. It can name the treatment.")
    hit = names_variant_content(text, [" ".join(tokens(name)) for name in names if tokens(name)])
    if hit:
        raise Refusal(f"an artifact holds the variant name `{hit[0]}`. A hat must not see which variant it holds.")
    return text


def require_two_variants(spec: Dict[str, Any]) -> None:
    variants = spec.get("variants")
    if not isinstance(variants, list) or len(variants) < 2:
        raise Refusal(ONE_ARTIFACT_MESSAGE)
    names = [variant.get("name") for variant in variants]
    if len(set(names)) != len(names) or not all(isinstance(name, str) and name for name in names):
        raise Refusal("every variant needs a distinct name")
    first = list((variants[0].get("cases") or {}).keys())
    if not first:
        raise Refusal("every variant needs at least one case")
    for variant in variants[1:]:
        if set((variant.get("cases") or {}).keys()) != set(first):
            raise Refusal(f"variant `{variant['name']}` does not hold every case. Every variant needs every case.")


def assign_labels(spec: Dict[str, Any], rng: Any) -> Dict[str, Any]:
    """Give each agent and each control-arm hat a neutral label, and order the agents.

    Labels come from `rng`. The agents are shuffled, so brief numbers do not group by variant. Case labels
    are `Case 1..n` in the first variant's order.
    """
    seen = set()

    def fresh() -> str:
        while True:
            label = "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
            if label not in seen:
                seen.add(label)
                return label

    hats = [h["name"] for h in spec["hats"]]
    variants = [v["name"] for v in spec["variants"]]
    if spec.get("mode", "panel") == "control":
        pairs = [(v, hats) for v in variants]
    else:
        pairs = [(v, [h]) for v in variants for h in hats]
    rng.shuffle(pairs)
    agents = [
        {"n": n, "label": fresh(), "variant": variant, "hats": group, "hat_labels": {h: fresh() for h in group}}
        for n, (variant, group) in enumerate(pairs, start=1)
    ]
    return {"agents": agents, "cases": [f"Case {i}" for i in range(1, len(spec["variants"][0]["cases"]) + 1)]}


def fence_for(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def answer_format(control: bool, labels: Sequence[str]) -> str:
    shape = [
        "Answer in this exact shape, with no other headings.",
        "",
    ]
    if control:
        shape += [
            "Answer once per hat, in the order listed. Start each hat's answers with its own heading.",
            "",
            "```",
            f"## Hat: {labels[0]}",
            "### Case 1",
            "#### Q1",
            "your answer",
            "#### Q2",
            "your answer",
            "### Case 2",
            "...",
            "```",
        ]
    else:
        shape += [
            "```",
            "## Case 1",
            "### Q1",
            "your answer",
            "### Q2",
            "your answer",
            "## Case 2",
            "...",
            "```",
        ]
    shape += [
        "",
        "Answer every question for every case. Never skip one.",
        "",
        "Once, after your last answer, write these two lines, each followed by the block quoted in full and unchanged.",
        "Write `none` under a line when you hold no such block.",
        "",
        f"`{GIT_MARKER}`",
        f"`{ENV_MARKER}`",
    ]
    return "\n".join(shape)


def _drop_sections(text: str, drop: Callable[[str], Optional[bool]]) -> str:
    """Remove each level-2 section outside a fenced block that `drop` names, heading included."""
    out: List[str] = []
    skipping = False
    fenced = False
    for line in text.splitlines():
        if personas.FENCE.match(line):
            fenced = not fenced
        match = None if fenced else personas.HEADING.match(line)
        if match:
            skipping = bool(drop(match.group(1)))
        if not skipping:
            out.append(line)
    return "\n".join(out)


def _keep_altitude_bullets(text: str, altitudes: Sequence[str]) -> str:
    """Keep the Altitude section's bullets for the composed altitudes. Drop the section when none stay."""
    out: List[str] = []
    in_altitude = False
    fenced = False
    kept = 0
    heading_at = -1
    dropping = False
    for line in text.splitlines():
        if personas.FENCE.match(line):
            fenced = not fenced
        match = None if fenced else personas.HEADING.match(line)
        if match:
            in_altitude = match.group(1) == "Altitude"
            dropping = False
            if in_altitude:
                heading_at = len(out)
        elif in_altitude and line.lstrip().startswith(("- ", "* ")):
            name = line.lstrip()[2:].split(":", 1)[0].strip()
            dropping = name not in altitudes
            if dropping:
                continue
            kept += 1
        elif dropping:
            # A wrapped bullet's indented lines go with it.
            if line[:1] in (" ", "\t") and line.strip():
                continue
            dropping = False
        out.append(line)
    if heading_at >= 0 and kept == 0:
        return _drop_sections("\n".join(out), lambda heading: heading == "Altitude")
    return "\n".join(out)


def shape_lens(spec: str, text: str, composed: Sequence[str]) -> str:
    """Return the text of a lens as one hat should see it.

    A role lens carries a note for every org and altitude file, so a hat would read notes for contexts it
    does not compose. Only the notes for the lenses in `composed` stay. A situation lens loses its
    Questions section, since the brief asks those questions as numbered items.
    """
    if spec.startswith("roles/"):
        orgs = {c.split("/", 1)[1] for c in composed if c.startswith("org/")}
        altitudes = [c.split("/", 1)[1] for c in composed if c.startswith("altitude/")]
        text = _drop_sections(
            text, lambda h: h.startswith("Org:") and h.split(":", 1)[1].strip() not in orgs
        )
        return _keep_altitude_bullets(text, altitudes)
    if spec.startswith("situations/"):
        return _drop_sections(text, lambda h: h == "Questions")
    return text


def compose_brief(label: str, hats: List[Dict[str, Any]], artifacts: Sequence[str], control: bool) -> Tuple[str, str]:
    """Return (brief, frame). The frame is the brief without its lens text and artifacts."""
    frame: List[str] = []
    out: List[str] = []

    def add(text: str, part: str) -> None:
        out.append(text)
        if part == "frame":
            frame.append(text)

    add(f"# Brief {label}\n", "frame")
    add("This brief holds your lenses, the artifacts you see, and the questions to answer.\n", "frame")
    for hat in hats:
        add(f"## Hat: {hat['label']}\n" if control else "## Lenses\n", "frame")
        composed = [spec for spec, _ in hat["lenses"]]
        for spec, text in hat["lenses"]:
            add(f"### {spec}\n\n{shape_lens(spec, text, composed).strip()}\n", "lens")
    add("## Artifacts\n", "frame")
    for index, text in enumerate(artifacts, start=1):
        fence = fence_for(text)
        add(f"### Case {index}\n", "frame")
        add(f"{fence}\n{text.rstrip()}\n{fence}\n", "artifact")
    add("## Questions\n", "frame")
    add("Ask yourself each question once per case.\n", "frame")
    for hat in hats:
        if control:
            add(f"### Hat: {hat['label']}\n", "frame")
        add("\n".join(f"{q['id']}. {q['text']}" for q in hat["questions"]) + "\n", "frame")
    add("## How to answer\n", "frame")
    add(answer_format(control, [h["label"] for h in hats]) + "\n", "frame")
    return "\n".join(out), "\n".join(frame)


def split_reply(reply: str) -> Tuple[str, str]:
    """Split a reply at its first quoted-block marker into (answers, quoted blocks)."""
    answers, marker, quoted = reply.partition(GIT_MARKER)
    return (answers, GIT_MARKER + quoted) if marker else (reply, "")


def split_answers(reply: Optional[str], hat_labels: Dict[str, str], cases: int, qids: Dict[str, List[int]]) -> Dict[str, Any]:
    """Split a reply into per-hat, per-case, per-question answers.

    `hat_labels` maps each hat to the label it carries in its reply. A one-hat reply has no hat heading.
    A cell is unfinished when its reply is missing or malformed, or when it lacks an answer. A reply
    with no quoted git status or environment block is unfinished too, since the leak test needs them.
    """
    out: Dict[str, Any] = {hat: {"finished": False, "answers": {}, "missing": ["no reply"]} for hat in hat_labels}
    out["quoted"] = ""
    if reply is None or not reply.strip():
        return out
    body, quoted = split_reply(reply)
    out["quoted"] = quoted
    quoted_ok = GIT_MARKER in quoted and ENV_MARKER in quoted

    by_label = {label.lower(): hat for hat, label in hat_labels.items()}
    groups: Dict[str, List[str]] = {hat: [] for hat in hat_labels}
    current: Optional[str] = next(iter(hat_labels)) if len(hat_labels) == 1 else None
    for line in body.splitlines():
        heading = HAT_HEADING.match(line)
        if heading and len(hat_labels) > 1:
            current = by_label.get(heading.group(1).strip().lower())
            continue
        if current is not None:
            groups[current].append(line)

    for hat, lines in groups.items():
        answers: Dict[int, Dict[int, str]] = {}
        case = question = None
        for line in lines:
            case_match = CASE_HEADING.match(line)
            question_match = QUESTION_HEADING.match(line)
            if case_match:
                case, question = int(case_match.group(1)), None
            elif question_match and case is not None:
                question = int(question_match.group(1))
                answers.setdefault(case, {})[question] = ""
            elif case is not None and question is not None:
                answers[case][question] += line + "\n"
        answers = {c: {q: t.strip() for q, t in qs.items()} for c, qs in answers.items()}
        missing = [
            f"Case {c} Q{q}"
            for c in range(1, cases + 1)
            for q in qids[hat]
            if not answers.get(c, {}).get(q)
        ]
        if not quoted_ok:
            missing.append("the quoted git status and environment blocks")
        out[hat] = {"finished": not missing, "answers": answers, "missing": missing}
    return out


def leak_report(run: Dict[str, Any], replies: Dict[int, Optional[str]]) -> List[str]:
    """Test every agent's quoted blocks against the difference terms. Word each leak the same way."""
    leaks = []
    for agent in run["agents"]:
        reply = replies.get(agent["n"])
        if not reply:
            continue
        _, quoted = split_reply(reply)
        for term in names_variant_content(quoted, run["terms"]):
            for hat in agent["hats"]:
                leaks.append(
                    f"Hat {hat}, variant {agent['variant']}: its quoted git status or environment block names `{term}`."
                )
    return leaks


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.splitlines())


def assemble_report(run: Dict[str, Any], replies: Dict[int, Optional[str]], written: Dict[str, str], canary: Dict[str, Any]) -> str:
    """Write the report in the settled order. The shape never depends on the run's mode."""
    cases = len(run["cases"])
    qids = {hat: [q["id"] for q in qs] for hat, qs in run["questions"].items()}
    cells: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for agent in run["agents"]:
        parsed = split_answers(replies.get(agent["n"]), agent["hat_labels"], cases, {h: qids[h] for h in agent["hats"]})
        for hat in agent["hats"]:
            cells[(hat, agent["variant"])] = dict(parsed[hat], quoted=parsed["quoted"])
    total = len(run["hats"]) * len(run["variants"])
    finished = sum(1 for cell in cells.values() if cell["finished"])

    lines = ["# Persona panel report", ""]
    lines.append("## Summary" + ("" if finished == total else f" (Partial: {finished} of {total} hat and variant cells finished)"))
    lines += ["", written["summary"].strip(), ""]

    lines += ["## Caveats", "", f"- {FALSE_VALIDATION_NOTE}", f"- {UNBLINDED_NOTE}", f"- {SINGLE_SAMPLE_NOTE}"]
    leaks = leak_report(run, replies)
    lines += [f"- Leak: {leak}" for leak in leaks] or ["- No quoted git status or environment block named a variant's content."]
    lines += [f"- {caveat}" for caveat in canary.get("caveats", [])]
    for hit in run.get("lens_hits", []):
        lines.append(
            f"- Lens `{hit['lens']}` holds `{hit['term']}`, which also names variant content. "
            "Every variant's hat saw it, so it cannot tell the variants apart. Check that it does not hint at the treatment."
        )
    for (hat, variant), cell in cells.items():
        if not cell["finished"]:
            lines.append(f"- Unfinished: hat {hat}, variant {variant}. Missing: {', '.join(cell['missing'])}.")
    lines.append("")

    lines += ["## Per-variant comparison", ""]
    for index, case in enumerate(run["cases"], start=1):
        lines += [f"### {case}", ""]
        for hat in run["hats"]:
            for question in run["questions"][hat]:
                lines += [f"#### {hat}, Q{question['id']}: {question['text']}", ""]
                for variant in run["variants"]:
                    cell = cells[(hat, variant)]
                    answer = cell["answers"].get(index, {}).get(question["id"])
                    lines += [f"**{variant}**", "", _quote(answer) if answer else "> (did not finish)", ""]
    if run["comparative"]:
        lines += ["### Comparative questions", ""] + [f"- {q}" for q in run["comparative"]] + [""]
    lines += [written["comparison"].strip(), ""]

    lines += ["## Where the hats disagree", "", written["disagreement"].strip(), ""]

    lines += ["## Full answers", ""]
    for variant in run["variants"]:
        lines += [f"### Variant: {variant}", ""]
        for hat in run["hats"]:
            cell = cells[(hat, variant)]
            lines += [f"#### Hat: {hat}", ""]
            if not cell["finished"]:
                lines += [f"Did not finish. Missing: {', '.join(cell['missing'])}.", ""]
            for case_index in sorted(cell["answers"]):
                lines += [f"##### Case {case_index}", ""]
                for qid, text in sorted(cell["answers"][case_index].items()):
                    lines += [f"Q{qid}: {text}", ""]
            if cell["quoted"]:
                lines += ["Quoted blocks:", "", _quote(cell["quoted"]), ""]
    return "\n".join(lines).rstrip() + "\n"


def _situation_questions(text: str) -> List[str]:
    body = personas.sections(text).get("Questions", [])
    bullets: List[str] = []
    open_bullet = False
    for line in body:
        stripped = line.strip()
        if not stripped:
            open_bullet = False
        elif stripped.startswith(("- ", "* ")):
            bullets.append(stripped[2:].strip())
            open_bullet = True
        elif open_bullet and line[:1] in (" ", "\t"):
            bullets[-1] += " " + stripped
        else:
            open_bullet = False
    return bullets or [line.strip() for line in body if line.strip()]


def _vet_question(text: str, terms: Sequence[str], source: str) -> Optional[str]:
    """Return why a question cannot go in a brief, or None."""
    hits = names_variant_content(text, terms)
    if hits:
        return (
            f"{source} question `{text}` names variant content (`{hits[0]}`). Restate it neutrally, "
            "such as asking what anything in the case did to your attention, and run again."
        )
    if OPINION.search(text):
        return (
            f"{source} question `{text}` asks for an opinion. Ask what the hat would do instead, "
            "such as `What would you do after reading this?`"
        )
    return None


def ensure_outside_git(path: Path) -> None:
    """Refuse a run directory inside a git work tree, or one git cannot be asked about.

    A file in a work tree shows in every hat's git status block. A git error other than "not a git
    repository", such as dubious ownership, leaves the answer unknown, so it refuses too.
    """
    probe = path.expanduser()
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        result = subprocess.run(
            ["git", "-C", str(probe), "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True
        )
    except FileNotFoundError:
        return
    except OSError as error:
        raise Refusal(f"cannot tell whether `{path}` is inside a git work tree: {error.strerror}")
    if result.returncode == 0:
        if result.stdout.strip() == "true":
            raise Refusal(f"the run directory `{path}` is inside a git work tree. Its files would show in every hat's git status.")
        return
    if "not a git repository" in result.stderr.lower():
        return
    raise Refusal(f"cannot tell whether `{path}` is inside a git work tree: {result.stderr.strip()}")


def _load_artifact(value: Any, base: Path) -> Tuple[bytes, Optional[str]]:
    if isinstance(value, str):
        return value.encode("utf-8"), None
    if isinstance(value, dict) and isinstance(value.get("file"), str):
        path = base / Path(value["file"]).expanduser()
        try:
            return path.read_bytes(), path.name
        except OSError as error:
            raise Refusal(f"cannot read the artifact `{path}`: {error.strerror}")
    raise Refusal("an artifact is a string or {\"file\": path}")


def plan(spec: Dict[str, Any], run_dir: Path, root: Path, rng: Any = None, base: Optional[Path] = None) -> Dict[str, Any]:
    """Validate a spec and write run.json and one brief per agent. Nothing is written on a refusal."""
    rng = rng or secrets.SystemRandom()
    base = base or Path.cwd()
    mode = spec.get("mode", "panel")
    if mode not in ("panel", "control"):
        raise Refusal("mode is `panel` or `control`")
    require_two_variants(spec)

    hats = spec.get("hats")
    if not isinstance(hats, list) or not hats:
        raise Refusal("a run needs at least one hat")
    hat_names = [h.get("name") for h in hats]
    if len(set(hat_names)) != len(hat_names) or not all(isinstance(n, str) and n for n in hat_names):
        raise Refusal("every hat needs a distinct name")
    for hat in hats:
        lenses = hat.get("lenses")
        if not isinstance(lenses, list) or not any(str(s).startswith("roles/") for s in lenses):
            raise Refusal(f"hat `{hat['name']}` has no role lens. Name one, such as `roles/sre`.")
    specs = sorted({s for hat in hats for s in hat["lenses"]})
    try:
        resolved = dict(personas.resolve(root, specs))
    except personas.MissingLens as error:
        raise Refusal("missing lens: " + ", ".join(error.specs) + ". Nothing improvises a lens. No brief was written.")

    variant_names = [v["name"] for v in spec["variants"]]
    case_names = list(spec["variants"][0]["cases"].keys())
    raw: Dict[str, Dict[str, bytes]] = {}
    sources: List[str] = []
    for variant in spec["variants"]:
        for case in case_names:
            data, source = _load_artifact(variant["cases"][case], base)
            raw.setdefault(case, {})[variant["name"]] = data
            if source:
                sources.append(source)
    texts: Dict[str, Dict[str, str]] = {}
    for case in case_names:
        decoded = {}
        for name, data in raw[case].items():
            others = [d.decode("utf-8", "replace") for n, d in raw[case].items() if n != name]
            decoded[name] = check_artifact(data, others, variant_names)
        texts[case] = decoded
    terms = difference_terms(texts, list(variant_names) + sources)

    problems: List[str] = []

    def vet(text: str, source: str) -> None:
        message = _vet_question(text, terms, source)
        if message and message not in problems:
            problems.append(message)

    caller = []
    comparative = []
    for question in spec.get("questions", []):
        item = {"text": question} if isinstance(question, str) else dict(question)
        if not isinstance(item.get("text"), str) or not item["text"].strip():
            raise Refusal("every question needs text")
        if item.get("comparative"):
            comparative.append(item["text"])
        else:
            vet(item["text"], "A caller's")
            caller.append(item["text"])
    for question in CORE_QUESTIONS:
        vet(question, "A core")

    questions: Dict[str, List[Dict[str, Any]]] = {}
    for hat in hats:
        asked = [("core", q) for q in CORE_QUESTIONS]
        for spec_name in hat["lenses"]:
            if spec_name.startswith("situations/"):
                for question in _situation_questions(resolved[spec_name]):
                    vet(question, f"The `{spec_name}` situation's")
                    asked.append(("situation", question))
        asked += [("caller", q) for q in caller]
        questions[hat["name"]] = [{"id": i, "text": q, "kind": kind} for i, (kind, q) in enumerate(asked, start=1)]

    if problems:
        raise Refusal("\n".join(problems))

    ensure_outside_git(run_dir)
    if (run_dir / "run.json").exists():
        raise Refusal(f"the run directory `{run_dir}` already holds a run. Use a new directory.")

    layout = assign_labels(spec, rng)
    case_texts = {v["name"]: [texts[c][v["name"]] for c in case_names] for v in spec["variants"]}
    briefs = []
    frames: Dict[Tuple[str, ...], str] = {}
    for agent in layout["agents"]:
        members = [
            {
                "label": agent["hat_labels"][h["name"]],
                "lenses": [(s, resolved[s]) for s in h["lenses"]],
                "questions": questions[h["name"]],
            }
            for h in hats
            if h["name"] in agent["hats"]
        ]
        text, frame = compose_brief(agent["label"], members, case_texts[agent["variant"]], mode == "control")
        for label in [agent["label"], *agent["hat_labels"].values()]:
            frame = frame.replace(label, "LABEL")
        seen = frames.setdefault(tuple(agent["hats"]), frame)
        if frame != seen:
            raise Refusal("two briefs for the same hats differ outside their artifacts. The briefs would tell the variants apart.")
        if len(text.encode("utf-8")) > MAX_BRIEF_BYTES:
            raise Refusal(f"a brief is over the {MAX_BRIEF_BYTES} byte limit. Use smaller artifacts or fewer hats.")
        briefs.append((agent, text))

    lens_hits = [
        {"lens": lens, "term": term}
        for lens in specs
        for term in names_variant_content(resolved[lens], terms)
    ]
    run = {
        "version": 1,
        "created": time.time(),
        "mode": mode,
        "hats": hat_names,
        "variants": variant_names,
        "cases": layout["cases"],
        "questions": questions,
        "comparative": comparative,
        "terms": terms,
        "lens_hits": lens_hits,
        "agents": [dict(agent, file=f"brief-{agent['n']:02d}.md") for agent in layout["agents"]],
    }
    run_dir.mkdir(parents=True, exist_ok=True)
    for agent, text in briefs:
        (run_dir / f"brief-{agent['n']:02d}.md").write_text(text)
    (run_dir / "run.json").write_text(json.dumps(run, indent=2) + "\n")
    return run


def _read_replies(run: Dict[str, Any], run_dir: Path) -> Dict[int, Optional[str]]:
    replies: Dict[int, Optional[str]] = {}
    for agent in run["agents"]:
        path = run_dir / f"reply-{agent['n']:02d}.md"
        replies[agent["n"]] = path.read_text() if path.is_file() else None
    return replies


def _load_run(run_dir: Path) -> Dict[str, Any]:
    try:
        return json.loads((run_dir / "run.json").read_text())
    except (OSError, ValueError):
        raise Refusal(f"`{run_dir}` holds no run. Run `plan` first.")


def cmd_version(args: argparse.Namespace) -> int:
    version = parse_agent_version(os.environ.get("AI_AGENT"))
    print("Claude Code " + ".".join(str(part) for part in version))
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    try:
        spec = json.loads(args.spec.read_text())
    except (OSError, ValueError) as error:
        raise Refusal(f"cannot read the spec `{args.spec}`: {error}")
    run = plan(spec, args.run_dir, args.root, base=args.spec.parent)
    print(f"{len(run['agents'])} briefs in {args.run_dir}")
    for agent in run["agents"]:
        print(f"{agent['file']}  {agent['label']}")
    return 0


def cmd_canary_brief(args: argparse.Namespace) -> int:
    sys.stdout.write(CANARY_BRIEF)
    return 0


def cmd_canary(args: argparse.Namespace) -> int:
    try:
        reply = args.reply.read_text()
    except OSError as error:
        raise Refusal(f"cannot read the canary reply `{args.reply}`: {error.strerror}")
    result = check_canary(reply)
    if args.run_dir:
        ensure_outside_git(args.run_dir)
        args.run_dir.mkdir(parents=True, exist_ok=True)
        (args.run_dir / "canary.json").write_text(json.dumps(result, indent=2) + "\n")
    for caveat in result["caveats"]:
        print(f"caveat: {caveat}")
    if not result["ok"]:
        raise Refusal("the canary failed. " + " ".join(result["refusals"]))
    print("canary passed")
    return 0


def cmd_leaks(args: argparse.Namespace) -> int:
    run = _load_run(args.run_dir)
    leaks = leak_report(run, _read_replies(run, args.run_dir))
    for leak in leaks:
        print(leak)
    if not leaks:
        print("no leaks")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    run = _load_run(args.run_dir)
    ensure_outside_git(args.run_dir)
    try:
        canary = json.loads((args.run_dir / "canary.json").read_text())
    except (OSError, ValueError):
        raise Refusal("the canary has not run in this run directory. Run `canary --run-dir` first.")
    if not canary.get("ok"):
        raise Refusal("the canary failed, so no report can be written.")
    written = {}
    for key in ("summary", "comparison", "disagreement"):
        path = args.run_dir / f"{key}.md"
        if not path.is_file() or not path.read_text().strip():
            raise Refusal(f"write `{path.name}` in the run directory first. The report needs it.")
        written[key] = path.read_text()
    replies = _read_replies(run, args.run_dir)
    report = assemble_report(run, replies, written, canary)
    (args.run_dir / "report.md").write_text(report)
    sys.stdout.write(report)
    elapsed = int(time.time() - run["created"])
    print(f"agents: {len(run['agents']) + 1} including the canary. run time: {elapsed}s", file=sys.stderr)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("version", help="refuse unless AI_AGENT names a supported Claude Code").set_defaults(run=cmd_version)

    plan_parser = commands.add_parser("plan", help="validate a spec and write the briefs")
    plan_parser.add_argument("spec", type=Path)
    plan_parser.add_argument("--run-dir", type=Path, required=True)
    plan_parser.add_argument("--root", type=Path, default=personas.default_root())
    plan_parser.set_defaults(run=cmd_plan)

    commands.add_parser("canary-brief", help="print the canary brief").set_defaults(run=cmd_canary_brief)

    canary_parser = commands.add_parser("canary", help="check the canary agent's reply")
    canary_parser.add_argument("reply", type=Path)
    canary_parser.add_argument("--run-dir", type=Path)
    canary_parser.set_defaults(run=cmd_canary)

    leaks_parser = commands.add_parser("leaks", help="test every agent's quoted blocks for variant content")
    leaks_parser.add_argument("run_dir", type=Path)
    leaks_parser.set_defaults(run=cmd_leaks)

    report_parser = commands.add_parser("report", help="assemble the report from the replies and the written sections")
    report_parser.add_argument("run_dir", type=Path)
    report_parser.set_defaults(run=cmd_report)

    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except Refusal as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
