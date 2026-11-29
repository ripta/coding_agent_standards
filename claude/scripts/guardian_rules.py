#!/usr/bin/env python3
"""Find a guardian's guidance files, classify their rules, and keep the acceptance record.

    python3 guardian_rules.py scan DOMAIN_NAME [--extra PATH ...] [--state-dir DIR] [--today DATE] < domain.json
    python3 guardian_rules.py status DOMAIN_NAME [--extra PATH ...] [--state-dir DIR] [--today DATE] < domain.json
    python3 guardian_rules.py covers DOMAIN_NAME --path CHECKOUT REL ... [--rule CHECKOUT FILE ID ...]
        [--extra PATH ...] [--state-dir DIR] [--today DATE] [--fallback] < domain.json
    python3 guardian_rules.py pins DOMAIN_NAME [--extra PATH ...] [--state-dir DIR] [--today DATE] [--out PATH] < domain.json
    python3 guardian_rules.py hash [--normalization NAME] < rule-text
    python3 guardian_rules.py accept DOMAIN_NAME --checkout DIR --file REL --rule ID [--precedent P ...] [--offer ID]
        [--state-dir DIR] [--today DATE] < domain.json
    python3 guardian_rules.py update DOMAIN_NAME --checkout DIR --file REL --rule ID [--precedent P ...] [--offer ID]
        [--state-dir DIR] [--today DATE] < domain.json
    python3 guardian_rules.py revoke DOMAIN_NAME --checkout DIR --file REL --rule ID [--state-dir DIR] [--today DATE] < domain.json

The domain arrives on stdin as JSON, as `guardian_hooks.py start` takes it. Only `checkout` and
`scopes` of each entry matter here. The prose in project-management/guardian.md "Guidance Files"
is the contract. This script implements it, so the guardian never hashes or matches globs by hand.

`scan` finds the files named exactly guidance.md inside each entry's scopes. It reads the files git
tracks, the untracked files git does not ignore, and present submodules. It also reads spec/,
specs/, and docs/ at the checkout's root, even when they are symlinks or git ignores them. Paths
named with --extra are added. Each file is deduplicated by real path and anchored to the checkout
it was found through. A fenced code block is never read as rules.

`status` runs the same scan and classifies every rule against the acceptance record. A rule is
accepted, stale, new, unknown, malformed, revoked, or previously revoked. A rule whose revisit date
has come reports past_revisit. A rule that reads as "always ask the user" reports binds, even when
it is malformed.

`covers` answers whether accepted rules let the guardian decide a fix without asking. Each --path
names a checkout of the domain and a path inside it that a candidate fix touches. A rule counts
only when it is accepted, active, and its verdict is `choose`. Active means its revisit date has
not come. A rule past its date only informs. It never blocks, and `notes` names it when its globs
match a path. The result is decidable only when one such rule covers every path in each checkout. No
path may be a guidance file or a file that defines the guardian's authority, by name in any case or
through a symlink. No binding pin may match a path. The ledger must not be in the scratchpad fallback. With --fallback, rules only inform. A fix
across checkouts needs a covering rule in each, all from one offer and sharing a precedent. The
caller compares the verdicts' prose. A joint decision is expedient only when every rule is. With
--rule, only the named rules count. Globs use `*` within a directory, `**` across directories, `?`
for one character, and a trailing `/` for everything beneath.

`pins` lists every binding "always ask the user" rule as `{rule_id, file, checkout, topic, paths}`.
With --out it writes that JSON array atomically for a `/work-queue` run. Otherwise it prints it. A
pin with no readable paths covers its whole checkout, so its paths are `**`.

`hash` prints the hash of the rule text on stdin under a named normalization. `accept`, `update`,
and `revoke` write acceptance.json beside the ledger, atomically. They are the only code that
writes it. They take the domain on stdin and refuse a checkout it does not hold, or a --file that
is absolute or leaves the checkout. The record lives in --state-dir, which defaults to
~/.local/state/coding_agent_standards/guardians/DOMAIN_NAME.

Results are JSON on stdout. The exit status is 1 for a usage error, an unreadable domain, or a
write that is refused.
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import hashlib
import json
import os
import posixpath
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

from guardian_hooks import DOMAIN_NAME, guardians_dir, validate

GUIDANCE_NAME = "guidance.md"
SPEC_DIRS = ("spec", "specs", "docs")
SKIPPED_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__", ".tox", ".mypy_cache"})
RECORD_NAME = "acceptance.json"
RECORD_VERSION = 1
NORMALIZATION = "ws1"
MAX_SUBMODULE_DEPTH = 8

RULE_FIELDS = ("Paths", "Topic", "Verdict", "Rationale", "Precedents", "Expedient", "Revisit", "Revoked")
DECLINE_FIELDS = ("Topic", "Reason", "Date")
ALWAYS_ASK = "always ask the user"

HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*$")
FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})(.*)$")
FIELD = re.compile(r"^- ([^:\n]+?):[ \t]*(.*)$")
RULE_TITLE = re.compile(r"^Rule:[ \t]*(.*)$")
DECLINE_TITLE = re.compile(r"^Do not propose:[ \t]*(.*)$")
RULE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
BACKTICKED = re.compile(r"`([^`]+)`")


def normalize_ws1(text: str) -> str:
    """Collapse each whitespace run, newlines included, to one space, and trim the ends."""
    return re.sub(r"\s+", " ", text).strip()


NORMALIZATIONS = {NORMALIZATION: normalize_ws1}


def hash_text(text: str, normalization: str = NORMALIZATION) -> str:
    normalized = NORMALIZATIONS[normalization](text)
    return "sha256:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()


ON_OR_AFTER = re.compile(r"\bon or after\s+(\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)


def parse_date(value: str) -> Optional[datetime.date]:
    """Return the date after "on or after" when the value has one, else its first date."""
    match = ON_OR_AFTER.search(value) or DATE.search(value)
    if not match:
        return None
    try:
        return datetime.date.fromisoformat(match.group(1))
    except ValueError:
        return None


# -- parsing ---------------------------------------------------------------------------------


def parse_body(body: list[str], known: tuple[str, ...]) -> tuple[dict[str, list[str]], list[str]]:
    """Split a section's lines into known fields and unknown lines.

    Every non-blank line is a field or an unknown. Nothing reads as free prose, so a field added
    later cannot hide in a line an older reader skips. A line indented two spaces continues the
    line before it.
    """
    fields: dict[str, list[str]] = {}
    unknown: list[str] = []
    target: Optional[tuple[list[str], int]] = None

    for raw in body:
        if not raw.strip():
            continue

        match = FIELD.match(raw)
        if match:
            name, value = match.group(1).strip(), match.group(2).strip()
            if name in known:
                values = fields.setdefault(name, [])
                values.append(value)
                target = (values, len(values) - 1)
            else:
                unknown.append(raw.strip())
                target = (unknown, len(unknown) - 1)
        elif raw.startswith("  ") and target is not None:
            values, index = target
            values[index] = (values[index] + " " + raw.strip()).strip()
        else:
            unknown.append(raw.strip())
            target = (unknown, len(unknown) - 1)

    fields = {name: [normalize_ws1(v) for v in values] for name, values in fields.items()}
    return fields, [normalize_ws1(line) for line in unknown]


def sections(text: str) -> list[dict[str, Any]]:
    """Return each rule and decline section: its heading, level, and lines through its last line."""
    lines = text.splitlines()
    headings: list[tuple[int, int, str]] = []
    fence: Optional[tuple[str, int]] = None

    for index, line in enumerate(lines):
        match = FENCE.match(line)
        if fence is None:
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                fence = (match.group(1)[0], len(match.group(1)))
                continue
        else:
            closes = match and match.group(1)[0] == fence[0] and len(match.group(1)) >= fence[1]
            if closes and not match.group(2).strip():
                fence = None
            continue

        heading = HEADING.match(line)
        if heading:
            headings.append((index, len(heading.group(1)), heading.group(2)))

    found = []
    for position, (index, level, title) in enumerate(headings):
        kind = None
        if level >= 2 and RULE_TITLE.match(title):
            kind = "rule"
        elif level >= 2 and DECLINE_TITLE.match(title):
            kind = "decline"
        if kind is None:
            continue

        end = len(lines)
        for next_index, next_level, _ in headings[position + 1:]:
            if next_level <= level:
                end = next_index
                break

        last = index
        for candidate in range(index + 1, end):
            if lines[candidate].strip():
                last = candidate

        found.append({
            "kind": kind,
            "line": index + 1,
            "level": level,
            "title": title,
            "text": "\n".join(lines[index:last + 1]),
            "body": lines[index + 1:last + 1],
        })
    return found


def read_verdict(value: str) -> Optional[str]:
    """Return 'always_ask', 'choose', or None for a verdict the guardian does not know.

    The restricting verdict is read leniently on case and a final period. The permitting one is
    read exactly. A misreading then only removes authority.
    """
    text = normalize_ws1(value)
    if text.lower().rstrip(".") == ALWAYS_ASK:
        return "always_ask"
    if re.match(r"^choose: \S", text):
        return "choose"
    return None


def read_paths(value: str) -> tuple[list[str], Optional[str]]:
    globs = BACKTICKED.findall(value)
    leftover = BACKTICKED.sub("", value)
    if not globs or leftover.replace(",", "").strip():
        return [], "Paths must be comma-separated backticked globs"

    for glob in globs:
        parts = glob.split("/")
        if glob.startswith("/") or ".." in parts:
            return [], f"Paths must be relative to the checkout and stay inside it: {glob}"
    return globs, None


def build_rule(section: dict[str, Any], today: datetime.date) -> dict[str, Any]:
    title = RULE_TITLE.match(section["title"])
    rule_id = title.group(1).strip() if title else ""
    fields, unknown = parse_body(section["body"], RULE_FIELDS)

    problems: list[str] = []
    if not rule_id:
        problems.append("the heading has no rule ID")
    elif not RULE_ID.fullmatch(rule_id):
        problems.append(f"invalid rule ID: {rule_id}")

    for name, values in fields.items():
        if len(values) > 1:
            problems.append(f"duplicate field: {name}")

    verdicts = [read_verdict(value) for value in fields.get("Verdict", [])]
    reads_as_pin = "always_ask" in verdicts
    if not verdicts:
        verdict = None
    elif reads_as_pin:
        verdict = "always_ask"
    else:
        verdict = verdicts[0]
    if verdicts and verdict is None:
        unknown.append("Verdict: " + fields["Verdict"][0])

    def value(name: str) -> str:
        values = fields.get(name, [])
        return values[0] if values else ""

    required = ["Paths", "Topic", "Verdict", "Rationale"]
    if not reads_as_pin:
        required.append("Precedents")
    if "Expedient" in fields:
        required.append("Expedient")
    for name in required:
        if not value(name):
            problems.append(f"missing field: {name}")

    paths: list[str] = []
    if value("Paths"):
        paths, error = read_paths(value("Paths"))
        if error:
            problems.append(error)

    revisit_date = parse_date(value("Revisit")) if "Revisit" in fields else None
    if "Revisit" in fields and reads_as_pin:
        problems.append("an always-ask rule carries no Revisit")
    if "Expedient" in fields and not reads_as_pin and revisit_date is None:
        problems.append("an Expedient rule needs a Revisit with an on-or-after date")

    return {
        "id": rule_id,
        "line": section["line"],
        "level": section["level"],
        "text": section["text"],
        "hash": hash_text(section["text"]),
        "normalization": NORMALIZATION,
        "topic": value("Topic"),
        "paths": paths,
        "verdict": verdict,
        "rationale": value("Rationale"),
        "precedents": [p.strip() for p in value("Precedents").split(",") if p.strip()],
        "expedient": value("Expedient") if "Expedient" in fields else None,
        "revisit": value("Revisit") or None,
        "revisit_date": revisit_date.isoformat() if revisit_date else None,
        "past_revisit": bool(revisit_date and today >= revisit_date),
        "revoked_marker": "Revoked" in fields,
        "reads_as_pin": reads_as_pin,
        "unknown": unknown,
        "problems": problems,
    }


def build_decline(section: dict[str, Any]) -> dict[str, Any]:
    title = DECLINE_TITLE.match(section["title"])
    fields, unknown = parse_body(section["body"], DECLINE_FIELDS)

    problems = []
    for name in DECLINE_FIELDS:
        if not fields.get(name, [""])[0]:
            problems.append(f"missing field: {name}")
        elif len(fields[name]) > 1:
            problems.append(f"duplicate field: {name}")
    if fields.get("Date") and parse_date(fields["Date"][0]) is None:
        problems.append("Date is not YYYY-MM-DD")
    if unknown:
        problems.append("unknown lines: " + "; ".join(unknown))

    def value(name: str) -> str:
        values = fields.get(name, [])
        return values[0] if values else ""

    return {
        "heading_topic": title.group(1).strip() if title else "",
        "line": section["line"],
        "topic": value("Topic"),
        "reason": value("Reason"),
        "date": value("Date"),
        "problems": problems,
    }


def parse_guidance(text: str, today: datetime.date) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rules, declines = [], []
    for section in sections(text):
        if section["kind"] == "rule":
            rules.append(build_rule(section, today))
        else:
            declines.append(build_decline(section))

    counts: dict[str, int] = {}
    for rule in rules:
        counts[rule["id"]] = counts.get(rule["id"], 0) + 1
    for rule in rules:
        if counts[rule["id"]] > 1:
            rule["problems"].append(f"duplicate rule ID in this file: {rule['id']}")
    return rules, declines


# -- discovery -------------------------------------------------------------------------------


def git_list(cwd: str, *args: str) -> Optional[list[str]]:
    proc = subprocess.run(["git", "-C", cwd, *args, "-z"], capture_output=True)
    if proc.returncode != 0:
        return None
    return [p for p in proc.stdout.decode("utf-8", "replace").split("\0") if p]


def git_ok(cwd: str, *args: str) -> bool:
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True).returncode == 0


def toplevel(directory: str) -> Optional[str]:
    proc = subprocess.run(
        ["git", "-C", directory, "rev-parse", "--show-toplevel"], capture_output=True, text=True
    )
    return os.path.realpath(proc.stdout.strip()) if proc.returncode == 0 else None


def in_scope(rel: str, scopes: list[str]) -> bool:
    if not scopes:
        return True
    for scope in scopes:
        scope = scope.strip().removeprefix("./").rstrip("/")
        if scope in ("", "."):
            return True
        if rel == scope or rel.startswith(scope + "/"):
            return True
    return False


def git_guidance(root: str, prefix: str, depth: int, problems: list[str]) -> list[tuple[str, str]]:
    """List guidance files git tracks or does not ignore, recursing into present submodules."""
    staged = git_list(root, "ls-files", "--stage")
    cached = None if staged is None else [entry.split("\t", 1)[1] for entry in staged]
    gitlinks = set() if staged is None else {e.split("\t", 1)[1] for e in staged if e.startswith("160000 ")}
    others = git_list(root, "ls-files", "--others", "--exclude-standard")
    if cached is None or others is None:
        problems.append(f"{root} is not a git checkout, so only its spec and docs directories were read")
        return []

    found = []
    inside = "submodule" if depth else None

    for path in cached:
        full = os.path.join(root, path)
        if path in gitlinks and not os.path.islink(full) and os.path.exists(os.path.join(full, ".git")):
            if depth < MAX_SUBMODULE_DEPTH:
                found += git_guidance(full, prefix + path + "/", depth + 1, problems)
        elif os.path.basename(path) == GUIDANCE_NAME:
            found.append((prefix + path, inside or "tracked"))

    for path in others:
        if os.path.basename(path) == GUIDANCE_NAME:
            found.append((prefix + path, inside or "untracked"))
    return found


def spec_guidance(root: str) -> list[str]:
    """Walk spec/, specs/, and docs/ at the root, following symlinks and ignoring git."""
    found = []
    visited: set[str] = set()

    for name in SPEC_DIRS:
        top = os.path.join(root, name)
        if not os.path.isdir(top):
            continue

        for current, dirs, files in os.walk(top, followlinks=True):
            real = os.path.realpath(current)
            if real in visited:
                dirs[:] = []
                continue
            visited.add(real)
            dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS)

            if GUIDANCE_NAME in files:
                found.append(os.path.relpath(os.path.join(current, GUIDANCE_NAME), root))
    return found


def anchor(path: str, entries: list[dict[str, Any]]) -> Optional[tuple[str, str]]:
    """Return the checkout that holds a user-named path, and the path relative to it."""
    for entry in entries:
        checkout = entry["checkout"]
        candidates = [path] if os.path.isabs(path) else [os.path.join(checkout, path)]
        for candidate in candidates:
            for resolve in (False, True):
                left = os.path.realpath(candidate) if resolve else os.path.normpath(candidate)
                right = os.path.realpath(checkout) if resolve else checkout
                if left == right or left.startswith(right + os.sep):
                    return checkout, os.path.relpath(left, right)
    return None


def describe(checkout: str, rel: str, found_by: str, today: datetime.date) -> Optional[dict[str, Any]]:
    path = os.path.join(checkout, rel)
    if not os.path.isfile(path):
        return None

    real = os.path.realpath(path)
    holder = toplevel(os.path.dirname(real))
    tracked = bool(holder) and git_ok(holder, "ls-files", "--error-unmatch", "--", os.path.relpath(real, holder))
    ignored = bool(holder) and not tracked and git_ok(holder, "check-ignore", "-q", "--", os.path.relpath(real, holder))
    checkout_real = os.path.realpath(checkout)

    try:
        text = Path(real).read_text(encoding="utf-8", errors="replace")
        rules, declines = parse_guidance(text, today)
        error = None
    except OSError as e:
        rules, declines, error = [], [], str(e)

    for rule in rules:
        rule["checkout"] = checkout
        rule["file"] = rel

    return {
        "checkout": checkout,
        "file": rel,
        "real_path": real,
        "found_by": found_by,
        "symlinked": not (real == checkout_real or real.startswith(checkout_real + os.sep)),
        "holder": holder,
        "tracked": tracked,
        "ignored": ignored,
        "error": error,
        "rules": rules,
        "declines": declines,
    }


def scan(entries: list[dict[str, Any]], extras: list[str], today: datetime.date) -> dict[str, Any]:
    problems: list[str] = []
    files: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(checkout: str, rel: str, found_by: str) -> None:
        real = os.path.realpath(os.path.join(checkout, rel))
        if real in seen:
            return
        info = describe(checkout, rel, found_by, today)
        if info is not None:
            seen.add(real)
            files.append(info)

    for entry in entries:
        checkout = entry["checkout"]
        if not os.path.isdir(checkout):
            problems.append(f"{checkout} does not exist")
            continue

        for rel, found_by in git_guidance(checkout, "", 0, problems):
            if in_scope(rel, entry["scopes"]):
                add(checkout, rel, found_by)

        for rel in spec_guidance(checkout):
            if in_scope(rel, entry["scopes"]):
                add(checkout, rel, "specs-dir")

    for extra in extras:
        anchored = anchor(extra, entries)
        if anchored is None:
            problems.append(f"{extra} is outside every domain checkout, so it was not read")
        elif not os.path.isfile(os.path.join(*anchored)):
            problems.append(f"{extra} is not a file")
        else:
            add(anchored[0], anchored[1], "user-named")
    return {"files": files, "problems": problems}


# -- the acceptance record -------------------------------------------------------------------


ENTRY_KEYS = {
    "checkout": str, "file": str, "rule": str, "normalization": str, "hash": str, "text": str, "state": str,
    "history": list,
}


class RecordError(Exception):
    pass


def record_path(domain_name: str, state_dir: Optional[str]) -> Path:
    base = Path(state_dir) if state_dir else guardians_dir() / domain_name
    return base / RECORD_NAME


def load_record(path: Path) -> dict[str, Any]:
    """Read the record. A missing file is an empty record. Anything unreadable raises RecordError."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": RECORD_VERSION, "entries": []}
    except (OSError, ValueError) as e:
        raise RecordError(f"unreadable acceptance record at {path}: {e}")

    if not isinstance(record, dict) or not isinstance(record.get("entries"), list):
        raise RecordError(f"malformed acceptance record at {path}")
    if record.get("version") != RECORD_VERSION:
        raise RecordError(f"acceptance record at {path} has format version {record.get('version')!r}, not {RECORD_VERSION}")

    for entry in record["entries"]:
        if not isinstance(entry, dict):
            raise RecordError(f"malformed acceptance record at {path}: an entry is not an object")

        missing = [key for key in ENTRY_KEYS if not isinstance(entry.get(key), ENTRY_KEYS[key])]
        if missing:
            raise RecordError(f"malformed acceptance record at {path}: an entry lacks {', '.join(missing)}")
    return record


def save_record(path: Path, record: dict[str, Any]) -> None:
    """Write the record by temp file and rename, so a reader never sees half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".acceptance-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(record, out, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


def find_entry(record: dict[str, Any], checkout: str, file: str, rule: str) -> Optional[dict[str, Any]]:
    for entry in record["entries"]:
        if (entry.get("checkout"), entry.get("file"), entry.get("rule")) == (checkout, file, rule):
            return entry
    return None


# -- status ----------------------------------------------------------------------------------


def signature(rule: dict[str, Any]) -> list[Any]:
    """The parts of a rule that mean something. ws1 ignores line breaks, but the parse does not."""
    keys = ("id", "topic", "paths", "verdict", "rationale", "precedents", "expedient", "revisit", "revoked_marker",
            "reads_as_pin", "unknown", "problems")
    return [rule[key] for key in keys]


def parse_signature(text: str) -> Optional[list[Any]]:
    """Parse the accepted copy. None means it no longer reads as exactly one rule."""
    rules, _ = parse_guidance(text, datetime.date.today())
    return signature(rules[0]) if len(rules) == 1 else None


def classify(rule: dict[str, Any], entry: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Return the rule's state against its record entry, and its diff when stale."""
    result: dict[str, Any] = {"entry_state": entry.get("state") if entry else None}

    if entry and entry["state"] == "revoked":
        state = "previously_revoked"
        result["matches_revoked_text"] = entry["hash"] == rule["hash"]
    elif rule["revoked_marker"]:
        state = "revoked"
    elif rule["problems"]:
        state = "malformed"
    elif rule["unknown"]:
        state = "unknown"
    elif entry is None:
        state = "new"
    elif entry["state"] != "accepted":
        state = "unknown"
        result["unknown_entry_state"] = entry["state"]
    else:
        normalization = entry["normalization"]
        current = hash_text(rule["text"], normalization) if normalization in NORMALIZATIONS else None
        if normalization not in NORMALIZATIONS:
            state = "stale"
            result["unknown_normalization"] = normalization
        elif current == entry["hash"]:
            same = parse_signature(entry["text"]) == signature(rule)
            state = ("past_revisit" if rule["past_revisit"] else "accepted") if same else "stale"
        elif rule["hash"] in entry.get("revoked_hashes", []):
            state = "previously_revoked"
            result["matches_revoked_text"] = True
        else:
            state = "stale"

        if state == "stale":
            accepted = str(entry.get("text", "")).splitlines()
            result["diff"] = "\n".join(
                difflib.unified_diff(accepted, rule["text"].splitlines(), "accepted", "current", lineterm="")
            )

    result["state"] = state
    result["binds"] = rule["reads_as_pin"] and state not in ("previously_revoked", "revoked")
    result["active"] = state == "accepted" and rule["verdict"] == "choose"
    return result


def status(
    entries: list[dict[str, Any]], extras: list[str], today: datetime.date, path: Path
) -> dict[str, Any]:
    scanned = scan(entries, extras, today)

    record_error = None
    try:
        record = load_record(path)
    except RecordError as e:
        record = {"version": RECORD_VERSION, "entries": []}
        record_error = str(e)

    rules, declines, counts = [], [], {}
    for info in scanned["files"]:
        for rule in info["rules"]:
            entry = None if record_error else find_entry(record, info["checkout"], info["file"], rule["id"])
            verdict = classify(rule, entry)
            counts[verdict["state"]] = counts.get(verdict["state"], 0) + 1
            rules.append({
                "checkout": info["checkout"],
                "file": info["file"],
                "id": rule["id"],
                "line": rule["line"],
                "topic": rule["topic"],
                "paths": rule["paths"],
                "verdict": rule["verdict"],
                "expedient": rule["expedient"],
                "revisit": rule["revisit"],
                "revisit_date": rule["revisit_date"],
                "past_revisit": rule["past_revisit"],
                "reads_as_pin": rule["reads_as_pin"],
                "offer": entry.get("offer") if entry else None,
                "entry_precedents": entry.get("precedents", []) if entry else [],
                "hash": rule["hash"],
                "unknown": rule["unknown"],
                "problems": rule["problems"],
                **verdict,
            })
        for decline in info["declines"]:
            declines.append({"checkout": info["checkout"], "file": info["file"], **decline})

    return {
        "today": today.isoformat(),
        "record": {"path": str(path), "error": record_error},
        "files": [
            {key: info[key] for key in (
                "checkout", "file", "real_path", "found_by", "symlinked", "holder", "tracked", "ignored", "error"
            )}
            for info in scanned["files"]
        ],
        "rules": rules,
        "declines": declines,
        "counts": counts,
        "binding": [
            {"checkout": r["checkout"], "file": r["file"], "id": r["id"], "malformed": r["state"] == "malformed"}
            for r in rules if r["binds"]
        ],
        "problems": scanned["problems"],
    }


# -- covers and pins -------------------------------------------------------------------------

EXCLUDED_FILES = (
    "rules/decision-making.md",
    "project-management/guardian.md",
    "commands/guardian.md",
    "rules/disclosure.md",
    "rules/guardian-requests.md",
)


def glob_regex(glob: str) -> "re.Pattern[str]":
    """Translate a rule glob. `*` stays in a directory, `**` crosses them, and `dir/` means all beneath."""
    text = glob.strip()
    while text.startswith("./"):
        text = text[2:]
    if text.endswith("/"):
        text += "**"

    out, i = [], 0
    while i < len(text):
        if text.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif text.startswith("**", i):
            out.append(".*")
            i += 2
        elif text[i] == "*":
            out.append("[^/]*")
            i += 1
        elif text[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(text[i]))
            i += 1
    return re.compile("".join(out))


def glob_matches(globs: list[str], rel: str) -> bool:
    """An empty list is a rule with no readable paths. It covers its whole checkout."""
    return not globs or any(glob_regex(g).fullmatch(rel) for g in globs)


def clean_candidate(path: str) -> str:
    normal = posixpath.normpath(path.replace("\\", "/"))
    if path.startswith("/") or normal == ".." or normal.startswith("../") or normal == ".":
        raise RecordError(f"a candidate path must be relative and stay inside its checkout: {path}")
    return normal


def named(path: str, name: str) -> bool:
    return path == name or path.endswith("/" + name)


def same_file(left: str, right: str) -> bool:
    try:
        return os.path.samefile(left, right)
    except OSError:
        return False


def excluded_reason(checkout: str, rel: str, guidance: set[str]) -> Optional[str]:
    """Say why a path may never be decided by rule, or return None.

    The names are compared case-folded, since a case-insensitive filesystem opens the same file
    under any casing. The candidate is also resolved through symlinks, and compared by identity with
    the guidance files found and the authority files the checkout holds.
    """
    full = os.path.join(checkout, rel)
    spellings = [rel.casefold(), os.path.realpath(full).replace(os.sep, "/").casefold()]

    for spelling in spellings:
        if posixpath.basename(spelling) == GUIDANCE_NAME:
            return "a guidance file"
    for name in EXCLUDED_FILES:
        if any(named(spelling, name) for spelling in spellings):
            return f"defines the guardian's authority: {name}"

    for known in guidance:
        if same_file(full, known):
            return "a guidance file"
    for name in EXCLUDED_FILES:
        if same_file(full, os.path.join(checkout, name)):
            return f"defines the guardian's authority: {name}"
    return None


def rule_key(rule: dict[str, Any]) -> list[str]:
    return [rule["checkout"], rule["file"], rule["id"]]


def covers(
    entries: list[dict[str, Any]], extras: list[str], today: datetime.date, path: Path,
    candidates: list[tuple[str, str]], keys: list[tuple[str, str, str]], fallback: bool,
) -> dict[str, Any]:
    checkouts = {entry["checkout"] for entry in entries}
    cleaned = []
    for checkout, rel in candidates:
        checkout = os.path.normpath(checkout)
        if checkout not in checkouts:
            raise RecordError(f"{checkout} is not a checkout of the domain")
        cleaned.append((checkout, clean_candidate(rel)))
    if not cleaned:
        raise RecordError("name at least one candidate path with --path")

    scanned = scan(entries, extras, today)
    guidance = {info["real_path"] for info in scanned["files"]}
    report = status(entries, extras, today, path)
    rules = report["rules"]

    for checkout, file, rule_id in keys:
        if not any((r["checkout"], r["file"], r["id"]) == (os.path.normpath(checkout), file, rule_id) for r in rules):
            raise RecordError(f"no rule {rule_id} in {file} of {checkout}")
    wanted = {(os.path.normpath(c), f, i) for c, f, i in keys}

    reasons: list[str] = []
    notes: list[str] = []
    candidate_report = []
    for checkout, rel in cleaned:
        reason = excluded_reason(checkout, rel, guidance)
        candidate_report.append({"checkout": checkout, "path": rel, "excluded": reason is not None,
                                 "excluded_reason": reason})
        if reason:
            reasons.append(f"{rel} is excluded: {reason}")

    applicable = []
    for rule in rules:
        if rule["verdict"] != "choose" or rule["state"] not in ("accepted", "past_revisit"):
            continue
        if wanted and (rule["checkout"], rule["file"], rule["id"]) not in wanted:
            continue
        paths = [rel for checkout, rel in cleaned if checkout == rule["checkout"]]
        if not paths:
            continue

        uncovered = [rel for rel in paths if not glob_matches(rule["paths"], rel)]
        applicable.append({
            "checkout": rule["checkout"], "file": rule["file"], "id": rule["id"], "state": rule["state"],
            "active": rule["active"], "expedient": rule["expedient"] is not None, "verdict": rule["verdict"],
            "topic": rule["topic"], "offer": rule["offer"], "precedents": rule["entry_precedents"],
            "covers_all": not uncovered, "uncovered": uncovered,
        })
        if rule["past_revisit"] and len(uncovered) < len(paths):
            notes.append(f"rule {rule['id']} is past its revisit date, so it only informs")

    pins = []
    for rule in rules:
        if not rule["binds"]:
            continue
        matched = [rel for checkout, rel in cleaned if checkout == rule["checkout"] and glob_matches(rule["paths"], rel)]
        if matched:
            pins.append({"checkout": rule["checkout"], "file": rule["file"], "id": rule["id"],
                         "topic": rule["topic"], "matched": matched})
            reasons.append(f"the always-ask rule {rule['id']} matches {', '.join(matched)}")

    if fallback:
        reasons.append("the ledger sits in the scratchpad fallback, so rules only inform")

    covering: dict[str, list[dict[str, Any]]] = {}
    for checkout in dict.fromkeys(c for c, _ in cleaned):
        covering[checkout] = [r for r in applicable if r["checkout"] == checkout and r["active"] and r["covers_all"]]
        if not covering[checkout]:
            reasons.append(f"no active accepted rule covers every path in {checkout}")

    via: list[dict[str, Any]] = []
    if all(covering.values()):
        if len(covering) == 1:
            via = next(iter(covering.values()))
        else:
            via = joint(covering, reasons)

    decidable = bool(via) and not reasons
    marked = [r["expedient"] for r in via]
    return {
        "today": today.isoformat(),
        "fallback": fallback,
        "candidates": candidate_report,
        "rules": applicable,
        "pins": pins,
        "decidable": decidable,
        "via": via if decidable else [],
        "expedient": decidable and all(marked),
        "mixed_expedient": decidable and any(marked) and not all(marked),
        "reasons": reasons,
        "notes": notes,
        "problems": scanned["problems"],
    }


def joint(covering: dict[str, list[dict[str, Any]]], reasons: list[str]) -> list[dict[str, Any]]:
    """Pick one rule per checkout from a single offer, with a precedent they all share."""
    offers = None
    for rules in covering.values():
        found = {r["offer"] for r in rules if r["offer"]}
        offers = found if offers is None else offers & found
    if not offers:
        reasons.append("the rules that cover each checkout do not come from one offer")
        return []

    for offer in sorted(offers):
        chosen = [[r for r in rules if r["offer"] == offer] for rules in covering.values()]
        common = set.intersection(*(set(p for r in group for p in r["precedents"]) for group in chosen))
        if common:
            return [r for group in chosen for r in group]

    reasons.append("the rules from one offer do not share a precedent")
    return []


def pin_list(entries: list[dict[str, Any]], extras: list[str], today: datetime.date, path: Path) -> list[dict[str, Any]]:
    pins = []
    for rule in status(entries, extras, today, path)["rules"]:
        if rule["binds"]:
            pins.append({
                "rule_id": rule["id"],
                "file": rule["file"],
                "checkout": rule["checkout"],
                "topic": rule["topic"] or rule["id"],
                "paths": rule["paths"] or ["**"],
            })
    return pins


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".pins-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, indent=2)
            out.write("\n")
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


# -- writes ----------------------------------------------------------------------------------


def locate_rule(checkout: str, file: str, rule_id: str, today: datetime.date) -> Optional[dict[str, Any]]:
    """Return the rule as the file holds it now, or None when the file has no such rule."""
    path = os.path.join(checkout, file)
    try:
        text = Path(os.path.realpath(path)).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise RecordError(f"cannot read {path}: {e}")

    rules, _ = parse_guidance(text, today)
    matches = [rule for rule in rules if rule["id"] == rule_id]
    return matches[0] if matches else None


def require_acceptable(rule: Optional[dict[str, Any]], rule_id: str) -> dict[str, Any]:
    if rule is None:
        raise RecordError(f"no rule {rule_id} in that file")

    reasons = rule["problems"] + [f"unknown: {line}" for line in rule["unknown"]]
    if rule["revoked_marker"]:
        reasons.append("the rule is marked Revoked")
    if reasons:
        raise RecordError(f"rule {rule_id} cannot be accepted: " + "; ".join(reasons))
    return rule


def write_change(args: argparse.Namespace) -> dict[str, Any]:
    today = args.today.isoformat()
    checkout = os.path.normpath(args.checkout)
    if checkout not in args.domain_checkouts:
        raise RecordError(f"{checkout} is not a checkout of the domain")
    if os.path.isabs(args.file) or ".." in args.file.replace("\\", "/").split("/"):
        raise RecordError(f"--file must be a path inside the checkout, not {args.file}")
    path = record_path(args.domain_name, args.state_dir)
    record = load_record(path)
    entry = find_entry(record, checkout, args.file, args.rule)
    rule = locate_rule(checkout, args.file, args.rule, args.today)

    if args.command == "accept":
        rule = require_acceptable(rule, args.rule)
        if entry and entry["state"] == "accepted":
            raise RecordError(f"{args.rule} is already accepted. Use update to replace its hash")

        change = "re-accepted" if entry else "accepted"
        fresh = {
            "checkout": checkout,
            "file": args.file,
            "rule": args.rule,
            "normalization": NORMALIZATION,
            "hash": rule["hash"],
            "text": rule["text"],
            "state": "accepted",
            "history": (entry["history"] if entry else []) + [{"date": today, "change": change}],
            "precedents": args.precedent or [],
            "offer": args.offer,
        }
        if entry:
            revoked = list(entry.get("revoked_hashes", []))
            if entry["hash"] not in revoked and entry["hash"] != rule["hash"]:
                revoked.append(entry["hash"])
            fresh["revoked_hashes"] = revoked
            if entry["hash"] == rule["hash"]:
                fresh["revoked_hashes"] = [h for h in revoked if h != rule["hash"]]
            record["entries"][record["entries"].index(entry)] = fresh
        else:
            record["entries"].append(fresh)
        entry = fresh

    elif args.command == "update":
        if entry is None or entry["state"] != "accepted":
            raise RecordError(f"{args.rule} has no accepted entry to update. Use accept")

        rule = require_acceptable(rule, args.rule)
        entry["normalization"] = NORMALIZATION
        entry["hash"] = rule["hash"]
        entry["text"] = rule["text"]
        entry["history"].append({"date": today, "change": "updated"})
        if args.precedent:
            entry["precedents"] = args.precedent
        if args.offer:
            entry["offer"] = args.offer

    else:
        if entry is None and rule is None:
            raise RecordError(f"{args.rule} has no entry and no text in the file, so there is nothing to revoke")
        if entry and entry["state"] == "revoked":
            raise RecordError(f"{args.rule} is already revoked")

        if entry is None:
            entry = {
                "checkout": checkout,
                "file": args.file,
                "rule": args.rule,
                "normalization": NORMALIZATION,
                "hash": rule["hash"],
                "text": rule["text"],
                "state": "revoked",
                "history": [],
                "precedents": rule["precedents"],
                "offer": None,
            }
            record["entries"].append(entry)

        entry["state"] = "revoked"
        entry["history"].append({"date": today, "change": "revoked"})

    save_record(path, record)
    return {"record": str(path), "entry": entry}


# -- command line ----------------------------------------------------------------------------


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Any:
        self.print_usage(sys.stderr)
        print(f"guardian_rules: {message}", file=sys.stderr)
        sys.exit(1)


def date_arg(value: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a date, expected YYYY-MM-DD: {value}")


def domain_arg(value: str) -> str:
    if not re.fullmatch(DOMAIN_NAME, value):
        raise argparse.ArgumentTypeError(f"not a domain name: {value}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True, parser_class=Parser)

    def common(sub: argparse.ArgumentParser, today: bool = True) -> None:
        sub.add_argument("domain_name", type=domain_arg)
        sub.add_argument("--state-dir", help="the directory that holds acceptance.json, beside the ledger")
        if today:
            sub.add_argument("--today", type=date_arg, default=datetime.date.today(),
                             help="the date to compare revisit dates with, and to record. Defaults to today")

    for name, help_text in (
        ("scan", "find guidance files and parse their rules, with the domain on stdin"),
        ("status", "classify every rule against the acceptance record, with the domain on stdin"),
    ):
        sub = commands.add_parser(name, help=help_text)
        common(sub)
        sub.add_argument("--extra", action="append", default=[], metavar="PATH",
                         help="a guidance file the user named, absolute or relative to a checkout")

    sub = commands.add_parser("covers", help="say whether accepted rules let the guardian decide a fix, with the domain on stdin")
    common(sub)
    sub.add_argument("--extra", action="append", default=[], metavar="PATH",
                     help="a guidance file the user named, absolute or relative to a checkout")
    sub.add_argument("--path", action="append", nargs=2, default=[], metavar=("CHECKOUT", "REL"),
                     help="a path a candidate fix touches, relative to its checkout")
    sub.add_argument("--rule", action="append", nargs=3, default=[], metavar=("CHECKOUT", "FILE", "ID"),
                     help="consider only this rule. Repeat for more")
    sub.add_argument("--fallback", action="store_true", help="the ledger sits in the scratchpad, so rules only inform")

    sub = commands.add_parser("pins", help="list the binding always-ask rules for a /work-queue run, with the domain on stdin")
    common(sub)
    sub.add_argument("--extra", action="append", default=[], metavar="PATH",
                     help="a guidance file the user named, absolute or relative to a checkout")
    sub.add_argument("--out", help="write the JSON array here instead of printing it")

    sub = commands.add_parser("hash", help="print the hash of the rule text on stdin")
    sub.add_argument("--normalization", default=NORMALIZATION, choices=sorted(NORMALIZATIONS))

    for name, help_text in (
        ("accept", "add an entry for a rule the user accepted"),
        ("update", "replace the hash and text of an accepted rule the user edited"),
        ("revoke", "turn a rule's entry into a tombstone"),
    ):
        sub = commands.add_parser(name, help=help_text)
        common(sub)
        sub.add_argument("--checkout", required=True, help="the anchoring checkout, as a domain entry names it")
        sub.add_argument("--file", required=True, help="the guidance file, relative to the checkout")
        sub.add_argument("--rule", required=True, help="the rule ID")
        if name != "revoke":
            sub.add_argument("--precedent", action="append", metavar="ID", help="a precedent behind the rule")
            sub.add_argument("--offer", help="the offer that wrote the rule, shared by its per-checkout rules")
    return parser


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv[1:])

    try:
        if args.command == "hash":
            normalization = args.normalization
            result: dict[str, Any] = {
                "normalization": normalization,
                "hash": hash_text(sys.stdin.read(), normalization),
            }
        elif args.command in ("scan", "status", "covers", "pins"):
            entries = validate(json.load(sys.stdin))
            for entry in entries:
                entry["checkout"] = os.path.normpath(entry["checkout"])
            if args.command == "scan":
                result = scan(entries, args.extra, args.today)
            elif args.command == "covers":
                result = covers(entries, args.extra, args.today, record_path(args.domain_name, args.state_dir),
                                args.path, args.rule, args.fallback)
            elif args.command == "pins":
                listed = pin_list(entries, args.extra, args.today, record_path(args.domain_name, args.state_dir))
                if args.out:
                    write_json_atomic(Path(args.out), listed)
                    result = {"path": args.out, "count": len(listed)}
                else:
                    result = listed
            else:
                result = status(entries, args.extra, args.today, record_path(args.domain_name, args.state_dir))
        else:
            entries = validate(json.load(sys.stdin))
            args.domain_checkouts = {os.path.normpath(entry["checkout"]) for entry in entries}
            result = write_change(args)
    except (OSError, ValueError, RecordError) as e:
        print(f"guardian_rules: {e}", file=sys.stderr)
        return 1

    json.dump(result, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
