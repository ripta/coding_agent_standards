#!/usr/bin/env python3
"""Own an effort's shared directory for the coordination protocol.

    python3 coordination.py open EFFORT [--description TEXT] [--reclaim]
    python3 coordination.py join EFFORT --role participant|fixer SCOPE_NAME RAW_SCOPE [--reclaim]
    python3 coordination.py row EFFORT SCOPE_NAME
    python3 coordination.py state EFFORT
    python3 coordination.py render EFFORT [--generation N]
    python3 coordination.py gone EFFORT --claim N
    python3 coordination.py finding EFFORT --text T --confidence C (--evidence T | --evidence-file PATH)
                            [--replaces F] [--disputes F | --corroborates F]
    python3 coordination.py mark EFFORT FINDING --status open|confirmed|retracted
    python3 coordination.py query EFFORT --scope S --text T
    python3 coordination.py ask EFFORT --text T [--to SCOPE ...] [--about F]
    python3 coordination.py answer EFFORT QUESTION --text T [--finding F ...]
    python3 coordination.py settle EFFORT QUESTION
    python3 coordination.py questions EFFORT
    python3 coordination.py handoff EFFORT --item T --kind K --to DEST [--finding F ...] [--question Q ...]
    python3 coordination.py ack EFFORT HANDOFF (--file PATH | --to-user)
    python3 coordination.py close EFFORT
    python3 coordination.py end --session-id ID [--detach]

The protocol is in project-management/coordination.md. Nobody edits the directory by hand.

Efforts live under ~/.local/state/coding_agent_standards/coordination/. Each effort has numbered
generations, `<effort>/<n>/`. A generation is made by an atomic mkdir, and the highest is current.
Opening a closed effort makes the next generation, so a reused name never inherits a roster. A
generation holds `format.json`, a `lock` file, and one `<claim>.jsonl` event file per claim. The
directories are mode 0700 and the files 0600. An effort name that differs only by case from an
existing one is refused on every filesystem, under the root lock `_lock`.

`open` claims the coordinator row, and records the effort's description. A session that holds the
current coordinator claim gets it back. Another session needs --reclaim, which says its user
confirmed that no live session holds the name. `join` registers a participant or a fixer. A fixer's
raw scope is an absolute repo path. It refuses a scope name the roster holds, a raw scope a
participant holds, and an overlapping repo path among participants. `row` prints one roster row,
with its raw scope. `state` prints the roster, findings, questions, and hand-offs as JSON. `render`
prints the same as Markdown, with times in the user's zone. `gone` records that a registered
session is no longer listed, and only the current coordinator may write it.

A participant writes `finding`, `mark`, `query`, and `answer`, and only while its row is active.
Only a finding's author marks it. A fixer writes none of them. The coordinator writes `ask`,
`settle`, `handoff`, `ack`, and `close`. Close is refused while any hand-off has no acknowledgment.
`ack --file` must name an absolute path outside a session scratchpad. `end` writes the session's
`leave` and runs its stop hooks, and --detach does that in a new session so SessionEnd's budget is
never at risk.

The session ID comes from --session-id, or else CLAUDE_CODE_SESSION_ID. Each claim records it, and
only that session may append to the claim's file. A fork or a /clear gets a new ID, so it claims
again with --reclaim. By-session records live in coordination/_by-session/, outside the alphabet
of effort names and apart from the guardian's.

Names use [A-Za-z0-9][A-Za-z0-9.-]*. A raw scope is never a path component or a session name.

Exit status: 0 ok, 1 invalid input, 2 the effort is not open, 3 refused, 4 the directory cannot
be used. Success prints JSON on stdout, except `render`, which prints Markdown. Every other status
prints a message on stderr.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, NoReturn, Optional

import session_hooks

NAME = r"[A-Za-z0-9][A-Za-z0-9.-]*"
SESSION_ID = r"[A-Za-z0-9-]+"
ROLES = ("coordinator", "participant", "fixer")
JOINING_ROLES = ("participant", "fixer")
SUPPORTED_MAJORS = (1,)
FORMAT_MINOR = 0
LOCK_DEADLINE = 10.0
LOCK_POLL = 0.02
MAX_RAW_SCOPE = 1024
MAX_TEXT = 8 * 1024
MAX_EVIDENCE = 64 * 1024

CONFIDENCES = ("low", "medium", "high")
STATUSES = ("open", "confirmed", "retracted")
ITEM_KINDS = ("guardian", "fixer-pr", "mitigation", "user", "other")
ID_PREFIXES = ("F", "Q", "H")

EXIT_INVALID = 1
EXIT_NOT_OPEN = 2
EXIT_REFUSED = 3
EXIT_UNAVAILABLE = 4

# The kinds an append may write after a claim.
PARTICIPANT_KINDS = ("finding", "mark", "query", "answer")
COORDINATOR_KINDS = ("describe", "ask", "settle", "handoff", "ack", "gone", "close")
APPEND_KINDS = ("leave",) + PARTICIPANT_KINDS + COORDINATOR_KINDS


class CoordinationError(Exception):
    status = EXIT_INVALID


class Invalid(CoordinationError):
    status = EXIT_INVALID


class NotOpen(CoordinationError):
    status = EXIT_NOT_OPEN


class Refused(CoordinationError):
    status = EXIT_REFUSED


class Unavailable(CoordinationError):
    status = EXIT_UNAVAILABLE


def state_root() -> Path:
    return Path.home() / ".local" / "state" / "coding_agent_standards" / "coordination"


def by_session_dir() -> Path:
    return state_root() / "_by-session"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def shown_time(stamp: Any) -> str:
    """Show a stored time in the user's zone, with the zone named: 2026-12-21 10:00 PST (-08:00)."""
    try:
        local = datetime.fromisoformat(stamp).astimezone()
    except (TypeError, ValueError):
        return str(stamp)

    offset = local.strftime("%z")
    return f"{local.strftime('%Y-%m-%d %H:%M')} {local.tzname()} ({offset[:3]}:{offset[3:]})"


def session_name(role: str, effort: str, scope_name: Optional[str]) -> str:
    if role == "coordinator":
        return f"{effort}_coordinator"
    return f"{effort}_{scope_name}_{role}"


def grant_hint(path: Path) -> str:
    return (
        f"cannot write {path}. Grant this session write access to the coordination state directory, "
        "and rerun. Findings never fall back to a scratchpad, where peers cannot see them."
    )


# -- directories ------------------------------------------------------------------------------


def private_dir(path: Path) -> None:
    """Create a directory with mode 0700, whatever the umask says."""
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(path, 0o700)
    except OSError as e:
        raise Unavailable(f"{grant_hint(path)} ({e})")


def generations(effort_path: Path) -> list[int]:
    if not effort_path.is_dir():
        return []
    return sorted(int(p.name) for p in effort_path.iterdir() if re.fullmatch(r"[0-9]+", p.name) and p.is_dir())


def init_generation(gen_dir: Path) -> None:
    """Create format.json and the lock file once. Neither is ever rewritten or replaced.

    The creator writes the oldest major it supports, so a coordinator that runs a working tree does
    not lock out participants on an older snapshot.
    """
    tmp = gen_dir / f"format.json.tmp.{os.getpid()}"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(json.dumps({"major": min(SUPPORTED_MAJORS), "minor": FORMAT_MINOR}) + "\n")
        try:
            os.link(tmp, gen_dir / "format.json")
        except FileExistsError:
            pass
        finally:
            os.unlink(tmp)

        try:
            os.close(os.open(gen_dir / "lock", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            pass
    except OSError as e:
        raise Unavailable(f"{grant_hint(gen_dir)} ({e})")


def read_format(gen_dir: Path) -> Optional[dict[str, Any]]:
    try:
        meta = json.loads((gen_dir / "format.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Unavailable(f"unreadable {gen_dir / 'format.json'}: {e}")

    return meta if isinstance(meta, dict) else {}


def check_format(gen_dir: Path) -> int:
    """Return the directory's major, or refuse it and say which side to update."""
    meta = read_format(gen_dir)
    if meta is None:
        return min(SUPPORTED_MAJORS)

    major = meta.get("major")
    if not isinstance(major, int):
        raise Unavailable(f"{gen_dir} has no format major")
    if major > max(SUPPORTED_MAJORS):
        raise Unavailable(
            f"{gen_dir} uses format major {major}, and this plugin reads {min(SUPPORTED_MAJORS)} to "
            f"{max(SUPPORTED_MAJORS)}. Update the plugin on this session's side."
        )
    if major < min(SUPPORTED_MAJORS):
        raise Unavailable(
            f"{gen_dir} uses format major {major}, which this plugin no longer reads. "
            "Finish the effort with the plugin that started it, then start a new one."
        )
    return major


@contextmanager
def flocked(lock_path: Path, deadline: float, missing: Callable[[], CoordinationError]) -> Iterator[None]:
    """Hold an flock on a lock file that already exists, or raise Unavailable at the deadline."""
    try:
        fd = os.open(lock_path, os.O_RDWR)
    except FileNotFoundError:
        raise missing()
    except OSError as e:
        raise Unavailable(f"cannot open the lock {lock_path}: {e}")

    try:
        limit = time.monotonic() + deadline
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= limit:
                    raise Unavailable(f"timed out after {deadline:g}s waiting for the lock {lock_path}")
                time.sleep(LOCK_POLL)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def locked(gen_dir: Path, deadline: float = LOCK_DEADLINE) -> Any:
    """Hold the generation's flock, or raise Unavailable when the deadline passes."""
    return flocked(gen_dir / "lock", deadline, lambda: NotOpen("the effort is not open"))


@contextmanager
def root_locked(deadline: float = LOCK_DEADLINE) -> Iterator[None]:
    """Hold the lock that serializes the creation of effort directories."""
    private_dir(state_root())
    path = state_root() / "_lock"
    try:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        pass
    except OSError as e:
        raise Unavailable(f"{grant_hint(path)} ({e})")

    with flocked(path, deadline, lambda: Unavailable(f"cannot open the lock {path}")):
        yield


def effort_names() -> list[str]:
    try:
        entries = list(state_root().iterdir())
    except FileNotFoundError:
        return []
    except OSError as e:
        raise Unavailable(f"cannot read {state_root()}: {e}")

    return [p.name for p in entries if not p.name.startswith("_") and p.is_dir()]


def existing_effort(effort: str) -> Optional[Path]:
    """Find the effort's directory by its exact name, and refuse one that differs only by case.

    Two efforts that differ only by case would share one directory on a case-insensitive
    filesystem, so the refusal holds on every filesystem.
    """
    names = effort_names()
    if effort in names:
        return state_root() / effort

    for name in names:
        if name.casefold() == effort.casefold():
            raise Refused(f"effort `{effort}` differs only by case from the existing effort `{name}`; use `{name}` or another name")
    return None


def effort_dir(effort: str, create: bool = False) -> Path:
    """Resolve an effort's directory. Creating it runs the case check and the mkdir under the root lock."""
    found = existing_effort(effort)
    if found is not None:
        return found
    if not create:
        return state_root() / effort

    with root_locked():
        found = existing_effort(effort)
        if found is not None:
            return found

        path = state_root() / effort
        private_dir(path)
        return path


# -- events -----------------------------------------------------------------------------------


def _parses(line: str) -> bool:
    try:
        return isinstance(json.loads(line), dict)
    except ValueError:
        return False


def _event_line(line: str) -> Optional[dict[str, Any]]:
    try:
        event = json.loads(line)
    except ValueError:
        return None
    if not isinstance(event, dict) or not isinstance(event.get("seq"), int):
        return None
    return event


def load_events(gen_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Read every event in seq order.

    A torn final line is skipped silently. So is a torn line that the next append repaired and
    marked with `repairs_line`, since that was reported once, by the writer. Any other bad line is
    a warning on every read.
    """
    events: list[dict[str, Any]] = []
    warnings: list[str] = []
    unreadable: list[tuple[int, str]] = []

    files = sorted(
        (int(p.stem), p) for p in gen_dir.glob("*.jsonl") if re.fullmatch(r"[0-9]+", p.stem)
    )
    for number, path in files:
        try:
            raw = path.read_bytes().decode("utf-8", errors="replace")
        except OSError as e:
            raise Unavailable(f"cannot read {path}: {e}")

        if not any(_parses(line) for line in raw.split("\n")):
            unreadable.append((number, path.name))

        lines = raw.split("\n")
        torn_tail = lines[-1] != ""
        if not torn_tail:
            lines.pop()

        parsed = [_event_line(line) for line in lines]
        for index, event in enumerate(parsed):
            if event is None:
                if index == len(lines) - 1 and torn_tail:
                    continue

                following = parsed[index + 1] if index + 1 < len(parsed) else None
                if following is not None and following.get("repairs_line") == index + 1:
                    continue

                warnings.append(f"{path.name}:{index + 1}: unreadable line skipped")
                continue

            event["_file"] = number
            events.append(event)

    # A claim file that a crash left with no readable event is reported once, by the next claim, which
    # marks it in `skipped_files`. Until then every read warns.
    skipped = {n for e in events for n in e.get("skipped_files", []) if isinstance(n, int)}
    warnings = [f"{name}: no readable claim event" for number, name in unreadable if number not in skipped] + warnings

    events.sort(key=lambda e: e["seq"])
    return events, warnings


def _text(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else None


def _id(value: Any, prefix: str) -> Optional[str]:
    if isinstance(value, str) and re.fullmatch(prefix + r"[0-9]+", value):
        return value
    return None


def _strings(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def finding_views(findings: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Derive each finding's status, disputes, and corroborations. See "Findings" in the protocol."""
    replacers: dict[str, list[str]] = {}
    for f in findings.values():
        if f["replaces"]:
            replacers.setdefault(f["replaces"], []).append(f["id"])

    stands_memo: dict[str, bool] = {}

    def stands(fid: str) -> bool:
        # A replacement stands while its author has not retracted it. One that is itself replaced
        # stands while its own replacement stands. A replacement names only earlier findings, so
        # the recursion ends.
        if fid not in stands_memo:
            stands_memo[fid] = findings[fid]["own"] != "retracted" or any(stands(r) for r in replacers.get(fid, []))
        return stands_memo[fid]

    def link(fid: str) -> Optional[tuple[str, str]]:
        # A replacement inherits the link of the finding it replaces, unless it names its own.
        f = findings[fid]
        for kind in ("disputes", "corroborates"):
            if f[kind]:
                return kind, f[kind]
        return link(f["replaces"]) if f["replaces"] else None

    views: dict[str, dict[str, Any]] = {}
    lapsed_ids: dict[str, list[str]] = {}
    for f in findings.values():
        standing = [r for r in replacers.get(f["id"], []) if stands(r)]
        lapsed = [r for r in replacers.get(f["id"], []) if not stands(r)]
        lapsed_ids[f["id"]] = lapsed
        note = None
        if lapsed and not standing:
            note = "replacement " + ", ".join(lapsed) + " retracted"

        views[f["id"]] = {
            "id": f["id"],
            "scope": f["author"],
            "claim": f["claim"],
            "seq": f["seq"],
            "time": f["time"],
            "text": f["text"],
            "evidence": f["evidence"],
            "confidence": f["confidence"],
            "own_status": f["own"],
            "status": "replaced" if standing else f["own"],
            "replaced_by": standing,
            "replaces": f["replaces"],
            "disputes": f["disputes"],
            "corroborates": f["corroborates"],
            "note": note,
            "disputed_by": [],
            "corroborated_by": [],
        }

    for fid, view in views.items():
        found = link(fid)
        # A dispute that its author replaced, and then retracted the replacement of, has ended. It
        # does not revive through the original.
        if found is None or view["status"] in ("retracted", "replaced") or lapsed_ids[fid]:
            continue
        kind, target = found
        views[target]["disputed_by" if kind == "disputes" else "corroborated_by"].append(fid)

    for view in views.values():
        view["disputed"] = bool(view["disputed_by"])
        view["links"] = link(view["id"])
    return views


def derive(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Derive the roster, the findings, the questions, the hand-offs, and the effort's status.

    Events are read in sequence order. Each kind counts only from the role its claim file's claim
    holds. A leave or gone changes a row only when it names the row's current claim, so a reclaim
    survives a late one. A leave counts only from its own claim's file. A mark counts only from the
    scope that authored the finding. A duplicate ID counts only its first event. An event that
    names something that does not exist, or that breaks a rule above, is ignored.
    """
    claims: dict[int, dict[str, Any]] = {}
    ended: dict[int, str] = {}
    rows: dict[str, dict[str, Any]] = {}
    coordinator: Optional[dict[str, Any]] = None
    closed = False
    description: Optional[dict[str, Any]] = None

    findings: dict[str, dict[str, Any]] = {}
    queries: list[dict[str, Any]] = []
    questions: dict[str, dict[str, Any]] = {}
    answers: list[dict[str, Any]] = []
    settled: dict[str, int] = {}
    handoffs: dict[str, dict[str, Any]] = {}
    acks: dict[str, dict[str, Any]] = {}
    top = {prefix: 0 for prefix in ID_PREFIXES}

    for event in events:
        kind = event.get("kind")
        seq = event["seq"]
        source = claims.get(event["_file"])
        role = source["role"] if source else None

        event_id = event.get("id")
        if isinstance(event_id, str) and re.fullmatch(r"[FQH][0-9]+", event_id):
            top[event_id[0]] = max(top[event_id[0]], int(event_id[1:]))

        if kind == "claim":
            claim_role = event.get("role")
            if event["_file"] != seq or claim_role not in ROLES:
                continue
            claims[seq] = event
            if claim_role == "coordinator":
                coordinator = event
            elif isinstance(event.get("scope_name"), str):
                rows[event["scope_name"]] = event

        elif kind == "leave":
            target = event.get("claim")
            claim = claims.get(target) if isinstance(target, int) else None
            if claim and claim["role"] in JOINING_ROLES and event["_file"] == target:
                ended[target] = "left"

        elif kind == "gone":
            target = event.get("claim")
            claim = claims.get(target) if isinstance(target, int) else None
            if claim and claim["role"] in JOINING_ROLES and role == "coordinator":
                ended[target] = "gone"

        elif kind == "close":
            if role == "coordinator":
                closed = True

        elif kind == "describe":
            if role == "coordinator" and _text(event.get("text")) is not None:
                description = {"text": event["text"], "time": event.get("time"), "seq": seq}

        elif kind == "finding" and role == "participant":
            fid = _id(event.get("id"), "F")
            if fid is None or fid in findings or event.get("confidence") not in CONFIDENCES:
                continue
            if _text(event.get("text")) is None:
                continue

            author = source["scope_name"]
            finding = {
                "id": fid, "seq": seq, "author": author, "claim": source["seq"], "time": event.get("time"),
                "text": event["text"], "evidence": _text(event.get("evidence")) or "",
                "confidence": event["confidence"], "own": "open",
                "replaces": None, "disputes": None, "corroborates": None,
            }

            target = _text(event.get("replaces"))
            if target in findings and findings[target]["author"] == author:
                finding["replaces"] = target

            for key in ("disputes", "corroborates"):
                target = _text(event.get(key))
                if target in findings and findings[target]["author"] != author and not (finding["disputes"] or finding["corroborates"]):
                    finding[key] = target
            findings[fid] = finding

        elif kind == "mark" and role == "participant":
            target = _text(event.get("finding"))
            if target in findings and findings[target]["author"] == source["scope_name"] and event.get("status") in STATUSES:
                findings[target]["own"] = event["status"]

        elif kind == "query" and role == "participant":
            if _text(event.get("target")) and _text(event.get("text")):
                queries.append({
                    "seq": seq, "time": event.get("time"), "scope": source["scope_name"],
                    "target": event["target"], "text": event["text"],
                })

        elif kind == "ask" and role == "coordinator":
            qid = _id(event.get("id"), "Q")
            if qid is None or qid in questions or _text(event.get("text")) is None:
                continue
            about = _text(event.get("about"))
            questions[qid] = {
                "id": qid, "seq": seq, "time": event.get("time"), "text": event["text"],
                "about": about if about in findings else None,
                "stored": _strings(event.get("addressees")), "all": event.get("all") is True,
            }

        elif kind == "answer" and role == "participant":
            qid = _text(event.get("question"))
            if qid in questions and _text(event.get("text")) is not None:
                answers.append({
                    "question": qid, "seq": seq, "time": event.get("time"), "scope": source["scope_name"],
                    "text": event["text"], "findings": [f for f in _strings(event.get("findings")) if f in findings],
                })

        elif kind == "settle" and role == "coordinator":
            qid = _text(event.get("question"))
            if qid in questions and qid not in settled:
                settled[qid] = seq

        elif kind == "handoff" and role == "coordinator":
            hid = _id(event.get("id"), "H")
            if hid is None or hid in handoffs or event.get("item_kind") not in ITEM_KINDS:
                continue
            if _text(event.get("item")) is None or _text(event.get("destination")) is None:
                continue
            handoffs[hid] = {
                "id": hid, "seq": seq, "time": event.get("time"), "item": event["item"],
                "item_kind": event["item_kind"], "destination": event["destination"],
                "findings": _strings(event.get("findings")), "questions": _strings(event.get("questions")),
            }

        elif kind == "ack" and role == "coordinator":
            hid = _text(event.get("handoff"))
            if hid in handoffs and hid not in acks:
                acks[hid] = {"seq": seq, "time": event.get("time"), "file": _text(event.get("file")), "to_user": event.get("to_user") is True}

    roster = []
    for name, claim in sorted(rows.items(), key=lambda item: item[1]["seq"]):
        roster.append({
            "scope_name": name,
            "role": claim["role"],
            "session_name": claim.get("session_name"),
            "raw_scope": claim.get("raw_scope"),
            "claim": claim["seq"],
            "session_id": claim.get("session_id"),
            "since": claim.get("time"),
            "status": ended.get(claim["seq"], "active"),
        })
    status_of = {row["scope_name"]: row["status"] for row in roster}

    participant_claims = [(c["seq"], c["scope_name"]) for c in claims.values() if c["role"] == "participant" and isinstance(c.get("scope_name"), str)]
    question_views = []
    for q in questions.values():
        end = settled.get(q["id"])
        addressees = list(dict.fromkeys(q["stored"]))
        if q["all"]:
            for claim_seq, scope in sorted(participant_claims):
                if claim_seq > q["seq"] and (end is None or claim_seq < end) and scope not in addressees:
                    addressees.append(scope)

        answered = {
            a["scope"] for a in answers
            if a["question"] == q["id"] and a["scope"] in addressees and a["seq"] > q["seq"] and (end is None or a["seq"] < end)
        }
        states = []
        for scope in addressees:
            held = status_of.get(scope, "active")
            states.append({"scope": scope, "state": "answered" if scope in answered else ("pending" if held == "active" else held)})

        question_views.append({
            "id": q["id"], "seq": q["seq"], "time": q["time"], "text": q["text"], "about": q["about"],
            "all": q["all"], "settled": end is not None, "addressees": states,
            "unanswered": [s["scope"] for s in states if s["state"] != "answered"],
            "answers": [a for a in answers if a["question"] == q["id"] and a["scope"] in addressees],
        })

    handoff_views = [{**h, "ack": acks.get(h["id"])} for h in handoffs.values()]

    return {
        "claims": claims,
        "coordinator": coordinator,
        "closed": closed,
        "open": coordinator is not None and not closed,
        "description": description,
        "roster": roster,
        "findings": list(finding_views(findings).values()),
        "queries": queries,
        "questions": question_views,
        "handoffs": handoff_views,
        "unacknowledged": [h["id"] for h in handoff_views if h["ack"] is None],
        "top_ids": top,
    }


def write_event(path: Path, event: dict[str, Any], create_only: bool = False) -> Optional[int]:
    """Append one event as a line. The caller holds the lock.

    A file that does not end in a newline gets one first. The event then carries `repairs_line`, the
    number of the torn line, so that line is reported once, by this writer, and never by a reader.
    Returns that line number, or None.
    """
    flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | (os.O_EXCL if create_only else 0)
    try:
        fd = os.open(path, flags, 0o600)
        try:
            size = os.fstat(fd).st_size
            prefix = b""
            repaired = None
            if size > 0 and os.pread(fd, 1, size - 1) != b"\n":
                prefix = b"\n"
                repaired = os.pread(fd, size, 0).count(b"\n") + 1
                event["repairs_line"] = repaired

            os.write(fd, prefix + (json.dumps(event, sort_keys=True) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except OSError as e:
        raise Unavailable(f"{grant_hint(path)} ({e})")
    return repaired


def next_seq(gen_dir: Path, events: list[dict[str, Any]]) -> int:
    """Allocate past every parsed event and every numbered event file.

    A crash between creating a claim file and writing its line leaves a file with no event. Its
    number must never be handed out again.
    """
    named = (int(p.stem) for p in gen_dir.glob("*.jsonl") if re.fullmatch(r"[0-9]+", p.stem))
    return 1 + max(max((e["seq"] for e in events), default=0), max(named, default=0))


def make_claim(
    gen_dir: Path,
    events: list[dict[str, Any]],
    *,
    role: str,
    session_id: str,
    effort: str,
    scope_name: Optional[str] = None,
    raw_scope: Optional[str] = None,
) -> dict[str, Any]:
    """Write a claim as the first line of its own file. The caller holds the lock."""
    seq = next_seq(gen_dir, events)
    event: dict[str, Any] = {
        "seq": seq,
        "kind": "claim",
        "time": now(),
        "session_id": session_id,
        "role": role,
        "session_name": session_name(role, effort, scope_name),
    }
    if role != "coordinator":
        event["scope_name"] = scope_name
        event["raw_scope"] = raw_scope

    seen = {e["_file"] for e in events}
    named = (int(p.stem) for p in gen_dir.glob("*.jsonl") if re.fullmatch(r"[0-9]+", p.stem))
    skipped = sorted(n for n in named if n < seq and n not in seen)
    if skipped:
        event["skipped_files"] = skipped

    write_event(gen_dir / f"{seq}.jsonl", event, create_only=True)
    return event


def skipped_notes(claim: dict[str, Any]) -> list[str]:
    return [
        f"{n}.jsonl: a claim file from a crash with no readable event, benign"
        for n in claim.get("skipped_files", [])
    ]


# -- appending --------------------------------------------------------------------------------


def require_text(fields: dict[str, Any], key: str, cap: int = MAX_TEXT) -> str:
    value = fields.get(key)
    if not isinstance(value, str) or not value.strip():
        raise Invalid(f"{key} must be non-empty text")
    if len(value.encode("utf-8")) > cap:
        raise Invalid(f"{key} is longer than {cap} bytes")
    return value


def view_by_id(items: list[dict[str, Any]], item_id: Any, what: str) -> dict[str, Any]:
    for item in items:
        if item["id"] == item_id:
            return item
    raise Invalid(f"there is no {what} {item_id}")


def in_scratchpad(path: str) -> bool:
    """Whether a path is under Claude Code's per-session temporary root, where a scratchpad lives.

    A repo directory that happens to be named scratchpad is not a session scratchpad.
    """
    return any(
        candidate.startswith(("/tmp/claude", "/private/tmp/claude"))
        for candidate in {os.path.normpath(path), os.path.realpath(path)}
    )


def participant_rows(derived: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["scope_name"]: r for r in derived["roster"] if r["role"] == "participant"}


def check_finding(derived: dict[str, Any], owner: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    stored: dict[str, Any] = {
        "text": require_text(fields, "text"),
        "evidence": require_text(fields, "evidence", MAX_EVIDENCE),
    }
    if fields.get("confidence") not in CONFIDENCES:
        raise Invalid(f"confidence must be one of {', '.join(CONFIDENCES)}")
    stored["confidence"] = fields["confidence"]

    named = [k for k in ("replaces", "disputes", "corroborates") if fields.get(k)]
    if "disputes" in named and "corroborates" in named:
        raise Invalid("a finding disputes or corroborates, not both")

    findings = derived["findings"]
    for key in named:
        target = view_by_id(findings, fields[key], "finding")
        if key == "replaces":
            if target["scope"] != owner["scope_name"]:
                raise Refused(f"only the author replaces a finding, and {target['id']} is {target['scope']}'s")
            if target["replaced_by"]:
                raise Refused(f"{target['id']} already has a standing replacement, {', '.join(target['replaced_by'])}")
        elif target["scope"] == owner["scope_name"]:
            raise Refused(f"{key} names another participant's finding, and {target['id']} is this scope's own")
        stored[key] = target["id"]
    return stored


def check_mark(derived: dict[str, Any], owner: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    target = view_by_id(derived["findings"], fields.get("finding"), "finding")
    if fields.get("status") not in STATUSES:
        raise Invalid(f"status must be one of {', '.join(STATUSES)}")
    if target["scope"] != owner["scope_name"]:
        raise Refused(f"only the author changes a finding's status, and {target['id']} is {target['scope']}'s")
    return {"finding": target["id"], "status": fields["status"]}


def check_query(derived: dict[str, Any], owner: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    target = fields.get("target")
    if target not in {r["scope_name"] for r in derived["roster"]}:
        raise Invalid(f"the roster has no scope {target!r} to query")
    return {"target": target, "text": require_text(fields, "text")}


def check_answer(derived: dict[str, Any], owner: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    question = view_by_id(derived["questions"], fields.get("question"), "question")
    if question["settled"]:
        raise Refused(f"{question['id']} is settled")
    if owner["scope_name"] not in [a["scope"] for a in question["addressees"]]:
        raise Refused(f"{question['id']} was not addressed to {owner['scope_name']}")

    refs = [view_by_id(derived["findings"], f, "finding")["id"] for f in fields.get("findings") or []]
    return {"question": question["id"], "text": require_text(fields, "text"), "findings": refs}


def check_describe(derived: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    return {"text": require_text(fields, "text")}


def check_ask(derived: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    stored: dict[str, Any] = {"text": require_text(fields, "text")}
    about = fields.get("about")
    target = view_by_id(derived["findings"], about, "finding") if about else None
    if target:
        stored["about"] = target["id"]

    rows = {r["scope_name"]: r for r in derived["roster"]}
    to = list(dict.fromkeys(fields.get("to") or []))
    for scope in to:
        row = rows.get(scope)
        if row is None:
            raise Refused(f"the roster has no scope {scope!r} to ask")
        if row["role"] != "participant":
            raise Refused(f"{scope} is a {row['role']}, and only participants are addressees")

    if to:
        stored.update(addressees=to, all=False)
    elif target and target["links"] and target["links"][0] == "disputes":
        owner = next(f for f in derived["findings"] if f["id"] == target["links"][1])
        stored.update(addressees=[owner["scope"]], all=False)
    else:
        active = [r["scope_name"] for r in participant_rows(derived).values() if r["status"] == "active"]
        stored.update(addressees=active, all=True)
    return stored


def check_handoff(derived: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    if fields.get("item_kind") not in ITEM_KINDS:
        raise Invalid(f"kind must be one of {', '.join(ITEM_KINDS)}")

    return {
        "item": require_text(fields, "item"),
        "item_kind": fields["item_kind"],
        "destination": require_text(fields, "destination"),
        "findings": [view_by_id(derived["findings"], f, "finding")["id"] for f in fields.get("findings") or []],
        "questions": [view_by_id(derived["questions"], q, "question")["id"] for q in fields.get("questions") or []],
    }


def check_ack(derived: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    handoff = view_by_id(derived["handoffs"], fields.get("handoff"), "hand-off")
    path, to_user = fields.get("file"), fields.get("to_user")
    if bool(path) == bool(to_user):
        raise Invalid("an acknowledgment names a saved file, or says the item went to the user, and not both")
    if path:
        if not isinstance(path, str) or not os.path.isabs(path):
            raise Invalid("the acknowledged file must be an absolute path")
        if in_scratchpad(path):
            raise Invalid(
                f"{path} is in a session scratchpad, which counts as unanswered. Give {handoff['id']} to the user, "
                "with its evidence, and acknowledge it with --to-user."
            )
    return {"handoff": handoff["id"], **({"file": path} if path else {"to_user": True})}


def append(gen_dir: Path, owner_claim: int, kind: str, session_id: str, **fields: Any) -> dict[str, Any]:
    """Append one event to a claim's own file, and return it.

    Only the session that made the claim may append to its file. A leave names its own claim. A
    participant's kinds need its row's current, active claim. The coordinator's kinds, a gone and a
    close among them, come only from the current coordinator claim. A close waits on every
    hand-off's acknowledgment. IDs are allocated here, under the lock, past every ID in the log.
    A second settle or acknowledgment of the same thing returns the first, marked `duplicate`.
    """
    if kind not in APPEND_KINDS:
        raise Invalid(f"unknown event kind {kind!r}")

    with locked(gen_dir):
        events, _ = load_events(gen_dir)
        derived = derive(events)

        owner = derived["claims"].get(owner_claim)
        if owner is None:
            raise Refused(f"no claim {owner_claim} in {gen_dir}")
        if owner["session_id"] != session_id:
            raise Refused(f"claim {owner_claim} belongs to another session, so this one cannot append to it")

        if derived["closed"] and kind != "leave":
            raise NotOpen("the effort is closed, so nothing but a leave is written to it")

        ids = derived["top_ids"]
        if kind == "leave":
            if owner["role"] not in JOINING_ROLES:
                raise Refused("only a participant or a fixer leaves")
            fields = {"claim": owner_claim}

        elif kind in PARTICIPANT_KINDS:
            if owner["role"] == "fixer":
                raise Refused("a fixer authors no findings, marks, queries, or answers. Its work is the PR")
            if owner["role"] != "participant":
                raise Refused(f"the coordinator does not write {kind}. It keeps the picture and asks")

            row = participant_rows(derived).get(owner["scope_name"])
            if row is None or row["claim"] != owner_claim:
                raise Refused(f"claim {owner_claim} is superseded by a reclaim, so it may write only leave. Rerun /participate")
            if row["status"] != "active":
                raise Refused(f"{owner['scope_name']} is {row['status']}. Rerun /participate to reclaim the row")

            checks = {"finding": check_finding, "mark": check_mark, "query": check_query, "answer": check_answer}
            fields = checks[kind](derived, owner, fields)
            if kind == "finding":
                fields["id"] = f"F{ids['F'] + 1}"

        else:
            if owner["role"] != "coordinator" or derived["coordinator"]["seq"] != owner_claim:
                raise Refused(f"only the current coordinator claim writes {kind}")

            if kind == "gone":
                target = derived["claims"].get(fields.get("claim"))
                if target is None or target["role"] not in JOINING_ROLES:
                    raise Refused("a gone must name a participant's or a fixer's claim")
                fields = {"claim": fields["claim"]}

            elif kind == "close":
                if derived["unacknowledged"]:
                    raise Refused(
                        "hand-offs with no acknowledgment: " + ", ".join(derived["unacknowledged"])
                        + ". Acknowledge each, or give it to the user, then close"
                    )
                fields = {}

            elif kind == "settle":
                question = view_by_id(derived["questions"], fields.get("question"), "question")
                if question["settled"]:
                    return {"kind": "settle", "question": question["id"], "duplicate": True}
                fields = {"question": question["id"]}

            elif kind == "ack":
                fields = check_ack(derived, fields)
                first = next(h["ack"] for h in derived["handoffs"] if h["id"] == fields["handoff"])
                if first:
                    return {"kind": "ack", "handoff": fields["handoff"], "duplicate": True, "seq": first["seq"]}

            elif kind == "describe":
                fields = check_describe(derived, fields)
            elif kind == "ask":
                fields = check_ask(derived, fields)
                fields["id"] = f"Q{ids['Q'] + 1}"
            elif kind == "handoff":
                fields = check_handoff(derived, fields)
                fields["id"] = f"H{ids['H'] + 1}"

        event = {"seq": next_seq(gen_dir, events), "kind": kind, "time": now(), "session_id": session_id, **fields}
        write_event(gen_dir / f"{owner_claim}.jsonl", event)
        return event


# -- by-session records -----------------------------------------------------------------------


def write_record(session_id: str, record: dict[str, Any]) -> None:
    directory = by_session_dir()
    private_dir(directory)

    tmp = directory / f".{session_id}.{os.getpid()}"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(json.dumps(record, sort_keys=True) + "\n")
        os.replace(tmp, directory / session_id)
    except OSError as e:
        raise Unavailable(f"cannot record the session under {directory}: {e}")


def read_record(session_id: str) -> Optional[dict[str, Any]]:
    path = by_session_dir() / session_id
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

    if not isinstance(record, dict):
        return None
    if not (isinstance(record.get("effort"), str) and re.fullmatch(NAME, record["effort"])):
        return None
    if not (isinstance(record.get("generation"), int) and isinstance(record.get("claim"), int)):
        return None
    if record.get("role") not in ROLES:
        return None
    return record


# -- validation -------------------------------------------------------------------------------


def check_name(kind: str, value: str) -> str:
    if not re.fullmatch(NAME, value):
        raise Invalid(f"{kind} {value!r} must match {NAME}")
    return value


def check_session_id(value: Optional[str]) -> str:
    value = value if value is not None else os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not re.fullmatch(SESSION_ID, value):
        raise Invalid("no session ID: set CLAUDE_CODE_SESSION_ID or pass --session-id")
    return value


def check_raw_scope(role: str, value: str) -> str:
    if value == "" or len(value) > MAX_RAW_SCOPE or any(ord(c) < 0x20 or ord(c) == 0x7F for c in value):
        raise Invalid(f"a raw scope must be 1 to {MAX_RAW_SCOPE} printable characters")
    if role == "fixer":
        if not os.path.isabs(value):
            raise Invalid(f"a fixer's scope must be an absolute repo path: {value}")
        return os.path.normpath(value)
    return value


def paths_overlap(a: str, b: str) -> bool:
    a, b = os.path.normpath(a), os.path.normpath(b)
    return a == b or a.startswith(b.rstrip("/") + "/") or b.startswith(a.rstrip("/") + "/")


def scope_conflict(role: str, raw_scope: str, roster: list[dict[str, Any]]) -> Optional[str]:
    """Name the participant that already holds a scope, or None.

    Only participants conflict on a raw scope. A fixer registers beside a participant that holds
    the same repo, and two fixers in one repo both register. Repo paths compare as written, so two
    spellings of one path that differ by case go undetected on a case-insensitive filesystem.
    """
    if role != "participant":
        return None

    is_path = raw_scope.startswith("/")
    for row in roster:
        if row["role"] != "participant":
            continue
        held = row["raw_scope"] or ""
        if is_path and held.startswith("/"):
            if paths_overlap(raw_scope, held):
                return f"{row['session_name']} holds a repo path that overlaps it"
        elif held == raw_scope:
            return f"{row['session_name']} holds that raw scope"
    return None


# -- reading ----------------------------------------------------------------------------------


def current_generation(effort: str) -> Optional[Path]:
    path = effort_dir(effort)
    numbers = generations(path)
    return path / str(numbers[-1]) if numbers else None


def read_state(effort: str, generation: Optional[int] = None) -> tuple[Optional[Path], dict[str, Any], list[str]]:
    gen_dir = current_generation(effort)
    if gen_dir is not None and generation is not None:
        gen_dir = gen_dir.parent / str(generation)
        if not gen_dir.is_dir():
            raise NotOpen(f"{effort} has no generation {generation}")
    if gen_dir is None:
        return None, derive([]), []

    check_format(gen_dir)
    events, warnings = load_events(gen_dir)
    return gen_dir, derive(events), warnings


def public_view(derived: dict[str, Any]) -> dict[str, Any]:
    """The derived state a person or another session reads. Times gain a local reading."""
    held = derived["coordinator"]
    coordinator = None
    if held:
        coordinator = {
            "session_name": held["session_name"],
            "claim": held["seq"],
            "session_id": held["session_id"],
            "since": held.get("time"),
            "since_shown": shown_time(held.get("time")),
        }

    def timed(item: dict[str, Any], key: str = "time") -> dict[str, Any]:
        return {**item, f"{key}_shown": shown_time(item[key])} if item.get(key) else dict(item)

    description = derived["description"]
    return {
        "open": derived["open"],
        "coordinator": coordinator,
        "description": description["text"] if description else "",
        "description_time_shown": shown_time(description["time"]) if description else None,
        "roster": [timed({k: v for k, v in row.items() if k != "session_id"}, "since") for row in derived["roster"]],
        "findings": [timed(f) for f in derived["findings"]],
        "queries": [timed(q) for q in derived["queries"]],
        "questions": [timed(q) for q in derived["questions"]],
        "handoffs": [timed(h) for h in derived["handoffs"]],
        "unacknowledged": derived["unacknowledged"],
    }


def questions_for(derived: dict[str, Any], scope: str) -> list[dict[str, Any]]:
    """Open questions that a scope has not answered."""
    return [
        {"id": q["id"], "text": q["text"], "about": q["about"]}
        for q in derived["questions"]
        if not q["settled"] and scope in q["unanswered"]
    ]


# -- commands ---------------------------------------------------------------------------------


def hook_payload(event: str, role: str, effort: str, scope_name: Optional[str], raw_scope: Optional[str]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "event": event,
        "role": role,
        "effort": effort,
        "session_name": session_name(role, effort, scope_name),
    }
    if role != "coordinator":
        payload["scope_name"] = scope_name
        payload["raw_scope"] = raw_scope
    return payload


def record_claim(session_id: str, gen_dir: Path, claim: dict[str, Any], effort: str) -> None:
    write_record(session_id, {
        "effort": effort,
        "generation": int(gen_dir.name),
        "claim": claim["seq"],
        "role": claim["role"],
        "scope_name": claim.get("scope_name"),
        "session_name": claim["session_name"],
    })


def open_generation(effort: str) -> Path:
    """Find the effort's open generation, or make the next one with an atomic mkdir."""
    path = effort_dir(effort, create=True)

    while True:
        numbers = generations(path)
        newest = numbers[-1] if numbers else 0

        if newest:
            gen_dir = path / str(newest)
            check_format(gen_dir)
            events, _ = load_events(gen_dir)
            if not derive(events)["closed"]:
                return gen_dir

        gen_dir = path / str(newest + 1)
        try:
            os.mkdir(gen_dir, 0o700)
        except FileExistsError:
            continue
        except OSError as e:
            raise Unavailable(f"{grant_hint(gen_dir)} ({e})")

        os.chmod(gen_dir, 0o700)
        init_generation(gen_dir)
        return gen_dir


def repaired_note(event: dict[str, Any], claim: int) -> Optional[str]:
    line = event.get("repairs_line")
    return f"{claim}.jsonl:{line}: a torn line from a crash, benign" if isinstance(line, int) else None


def command_open(args: argparse.Namespace) -> dict[str, Any]:
    effort = check_name("effort", args.effort)
    session_id = check_session_id(args.session_id)
    description = (args.description or "").strip()
    if description:
        require_text({"description": description}, "description")

    for _ in range(5):
        gen_dir = open_generation(effort)
        init_generation(gen_dir)

        with locked(gen_dir):
            events, _ = load_events(gen_dir)
            derived = derive(events)
            if derived["closed"]:
                continue

            held = derived["coordinator"]
            if held and held["session_id"] == session_id:
                claim, fresh = held, False
            elif held and not args.reclaim:
                raise Refused(
                    f"{effort} is open, and {held['session_name']} holds the coordinator claim. "
                    "When its user confirms that no live session holds that name, rerun with --reclaim."
                )
            else:
                claim = make_claim(gen_dir, events, role="coordinator", session_id=session_id, effort=effort)
                fresh = True
        break
    else:
        raise Unavailable(f"{effort} kept closing while it was opened")

    current = derived["description"]["text"] if derived["description"] else ""
    if description and description != current:
        append(gen_dir, claim["seq"], "describe", session_id, text=description)
        current = description

    record_claim(session_id, gen_dir, claim, effort)

    result: dict[str, Any] = {
        "effort": effort,
        "generation": int(gen_dir.name),
        "role": "coordinator",
        "claim": claim["seq"],
        "session_name": claim["session_name"],
        "reclaimed": fresh and held is not None,
        "existing": not fresh,
        "description": current,
        "hooks": [],
    }
    if fresh and skipped_notes(claim):
        result["repaired"] = skipped_notes(claim)
    if fresh:
        result["hooks"] = session_hooks.run_hooks(
            "coordination", "start", hook_payload("start", "coordinator", effort, None, None)
        )
    return result


def command_join(args: argparse.Namespace) -> dict[str, Any]:
    effort = check_name("effort", args.effort)
    scope_name = check_name("scope name", args.scope_name)
    role = args.role
    raw_scope = check_raw_scope(role, args.raw_scope)
    session_id = check_session_id(args.session_id)

    gen_dir = current_generation(effort)
    if gen_dir is None:
        raise NotOpen(f"{effort} is not open; start it with /coordinate.")
    check_format(gen_dir)

    with locked(gen_dir):
        events, _ = load_events(gen_dir)
        derived = derive(events)
        if not derived["open"]:
            raise NotOpen(f"{effort} is not open; start it with /coordinate.")

        row = next((r for r in derived["roster"] if r["scope_name"] == scope_name), None)
        if row is None:
            held = scope_conflict(role, raw_scope, derived["roster"])
            if held:
                raise Refused(f"{raw_scope!r} is already held: {held}")
            claim = make_claim(
                gen_dir, events, role=role, session_id=session_id, effort=effort,
                scope_name=scope_name, raw_scope=raw_scope,
            )
            fresh, reclaimed = True, False
        elif row["session_id"] == session_id and row["status"] == "active":
            claim = derived["claims"][row["claim"]]
            fresh, reclaimed = False, False
        elif not args.reclaim:
            raise Refused(
                f"the scope name {scope_name} is held by {row['session_name']} ({row['status']}). "
                "When its user confirms that no live session holds that name, rerun with --reclaim."
            )
        elif row["role"] != role or row["raw_scope"] != raw_scope:
            raise Refused(f"a reclaim of {scope_name} must keep the role {row['role']} and the raw scope it holds")
        else:
            claim = make_claim(
                gen_dir, events, role=role, session_id=session_id, effort=effort,
                scope_name=scope_name, raw_scope=raw_scope,
            )
            fresh, reclaimed = True, True

        derived = derive(load_events(gen_dir)[0])

    record_claim(session_id, gen_dir, claim, effort)

    description = derived["description"]
    result: dict[str, Any] = {
        "effort": effort,
        "generation": int(gen_dir.name),
        "role": role,
        "scope_name": scope_name,
        "claim": claim["seq"],
        "session_name": claim["session_name"],
        "reclaimed": reclaimed,
        "existing": not fresh,
        "description": description["text"] if description else "",
        "questions": questions_for(derived, scope_name) if role == "participant" else [],
        "hooks": [],
    }
    if fresh and skipped_notes(claim):
        result["repaired"] = skipped_notes(claim)
    if fresh:
        result["hooks"] = session_hooks.run_hooks(
            "coordination", "start", hook_payload("start", role, effort, scope_name, raw_scope)
        )
    return result


def command_row(args: argparse.Namespace) -> dict[str, Any]:
    effort = check_name("effort", args.effort)
    scope_name = check_name("scope name", args.scope_name)

    _, derived, _ = read_state(effort)
    if not derived["open"]:
        raise NotOpen(f"{effort} is not open; start it with /coordinate.")

    for row in derived["roster"]:
        if row["scope_name"] == scope_name:
            return {key: row[key] for key in ("scope_name", "role", "session_name", "raw_scope", "claim", "status")}
    raise Refused(f"{effort} has no roster row named {scope_name}")


def command_state(args: argparse.Namespace) -> dict[str, Any]:
    effort = check_name("effort", args.effort)

    gen_dir, derived, warnings = read_state(effort)
    return {
        "effort": effort,
        "generation": int(gen_dir.name) if gen_dir else None,
        "format": check_format(gen_dir) if gen_dir else None,
        **public_view(derived),
        "warnings": warnings,
    }


def fence(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def render_markdown(effort: str, gen_dir: Path, derived: dict[str, Any], warnings: list[str]) -> str:
    view = public_view(derived)
    status = "open" if view["open"] else "closed"
    lines = [f"# Effort {effort}", "", f"Generation {int(gen_dir.name)}, {status}."]
    if view["coordinator"]:
        lines[-1] += f" Coordinator: {view['coordinator']['session_name']}, since {view['coordinator']['since_shown']}."

    lines += ["", view["description"] or "No description.", "", "## Roster", ""]
    if view["roster"]:
        lines += ["| Scope | Role | Session | Status | Since |", "| --- | --- | --- | --- | --- |"]
        for row in view["roster"]:
            lines.append(f"| {row['scope_name']} | {row['role']} | {row['session_name']} | {row['status']} | {row.get('since_shown', '')} |")
    else:
        lines.append("No one has registered.")

    lines += ["", "## Findings", ""]
    if not view["findings"]:
        lines.append("No findings.")
    for f in view["findings"]:
        flags = [f["status"]]
        if f["disputed"]:
            flags.append("disputed by " + ", ".join(f["disputed_by"]))
        if f["corroborated_by"]:
            flags.append("corroborated by " + ", ".join(f["corroborated_by"]))
        if f["replaced_by"]:
            flags.append("replaced by " + ", ".join(f["replaced_by"]))
        if f["note"]:
            flags.append(f["note"])

        lines += [f"### {f['id']} from {f['scope']} ({f['confidence']}): {'; '.join(flags)}", "", f"{f['text']}", ""]
        for key, label in (("replaces", "Replaces"), ("disputes", "Disputes"), ("corroborates", "Corroborates")):
            if f[key]:
                lines += [f"{label} {f[key]}.", ""]

        marks = fence(f["evidence"])
        lines += [f"Added {f['time_shown']}. Evidence:", "", marks, f["evidence"], marks, ""]

    lines += ["## Questions", ""]
    if not view["questions"]:
        lines.append("No questions.")
    for q in view["questions"]:
        about = f", about {q['about']}" if q["about"] else ""
        lines += [f"### {q['id']}{about}: {'settled' if q['settled'] else 'open'}", "", f"{q['text']}", "", f"Asked {q['time_shown']}.", ""]
        for a in q["addressees"]:
            label = f"a gap, {a['state']}" if a["state"] in ("left", "gone") else a["state"]
            lines.append(f"- {a['scope']}: {label}")
        for a in q["answers"]:
            lines.append(f"- Answer from {a['scope']}: {a['text']}")
        lines.append("")

    unchecked = [r for r in view["roster"] if r["status"] != "active"]
    lines += ["## Unchecked scopes", ""]
    lines += [f"- {r['scope_name']} ({r['role']}): {r['status']}" for r in unchecked] or ["None."]

    lines += ["", "## Hand-offs", ""]
    for h in view["handoffs"]:
        ack = h["ack"]
        if ack is None:
            outcome = "no acknowledgment yet"
        elif ack["file"]:
            outcome = f"acknowledged, evidence saved at {ack['file']}"
        else:
            outcome = "given to the user"
        refs = ", ".join(h["findings"] + h["questions"])
        lines.append(f"- {h['id']} ({h['item_kind']}) to {h['destination']}: {h['item']}" + (f" [{refs}]" if refs else "") + f". {outcome}.")
    if not view["handoffs"]:
        lines.append("None.")

    if warnings:
        lines += ["", "## Warnings", ""] + [f"- {w}" for w in warnings]
    return re.sub(r"([^\n])\n(## )", r"\1\n\n\2", "\n".join(lines) + "\n")


def command_render(args: argparse.Namespace) -> str:
    effort = check_name("effort", args.effort)

    gen_dir, derived, warnings = read_state(effort, args.generation)
    if gen_dir is None:
        raise NotOpen(f"{effort} has no directory; start it with /coordinate.")
    return render_markdown(effort, gen_dir, derived, warnings)


def caller_claim(derived: dict[str, Any], session_id: str, role: str) -> int:
    """The current claim this session holds for a role, or a refusal that says how to get one."""
    if role == "coordinator":
        held = derived["coordinator"]
        if held and held["session_id"] == session_id:
            return held["seq"]
        raise Refused("this session does not hold the coordinator claim. Rerun /coordinate to reclaim it")

    for row in derived["roster"]:
        if row["session_id"] != session_id:
            continue
        if row["role"] != "participant":
            raise Refused("a fixer authors no findings, marks, queries, or answers. Its work is the PR")
        if row["status"] != "active":
            raise Refused(f"{row['scope_name']} is {row['status']}. Rerun /participate to reclaim the row")
        return row["claim"]
    if any(c["session_id"] == session_id and c["role"] in JOINING_ROLES for c in derived["claims"].values()):
        raise Refused("this session's claim is superseded by a reclaim, so it may write only leave. Rerun /participate")
    raise Refused("this session holds no roster row. Rerun /participate, or /coordinate if you are the coordinator")


def write_as(args: argparse.Namespace, role: str, kind: str, **fields: Any) -> dict[str, Any]:
    effort = check_name("effort", args.effort)
    session_id = check_session_id(args.session_id)

    gen_dir, derived, _ = read_state(effort)
    if gen_dir is None or not derived["open"]:
        raise NotOpen(f"{effort} is not open; start it with /coordinate.")

    claim = caller_claim(derived, session_id, role)
    event = append(gen_dir, claim, kind, session_id, **fields)

    result = {k: v for k, v in event.items() if k not in ("session_id", "repairs_line")}
    note = repaired_note(event, claim)
    if note:
        result["repaired"] = note
    return result


def read_evidence(args: argparse.Namespace) -> str:
    if args.evidence is not None:
        return args.evidence
    try:
        if args.evidence_file == "-":
            data = sys.stdin.buffer.read(MAX_EVIDENCE + 1)
        else:
            with open(args.evidence_file, "rb") as source:
                data = source.read(MAX_EVIDENCE + 1)
    except OSError as e:
        raise Invalid(f"cannot read the evidence: {e}")

    if len(data) > MAX_EVIDENCE:
        raise Invalid(f"evidence is longer than {MAX_EVIDENCE} bytes. Save the rest to a file and cite it")
    return data.decode("utf-8", errors="replace")


def command_finding(args: argparse.Namespace) -> dict[str, Any]:
    return write_as(
        args, "participant", "finding", text=args.text, evidence=read_evidence(args), confidence=args.confidence,
        replaces=args.replaces, disputes=args.disputes, corroborates=args.corroborates,
    )


def command_mark(args: argparse.Namespace) -> dict[str, Any]:
    return write_as(args, "participant", "mark", finding=args.finding, status=args.status)


def command_query(args: argparse.Namespace) -> dict[str, Any]:
    return write_as(args, "participant", "query", target=args.scope, text=args.text)


def command_ask(args: argparse.Namespace) -> dict[str, Any]:
    return write_as(args, "coordinator", "ask", text=args.text, to=args.to, about=args.about)


def command_answer(args: argparse.Namespace) -> dict[str, Any]:
    return write_as(args, "participant", "answer", question=args.question, text=args.text, findings=args.finding)


def command_settle(args: argparse.Namespace) -> dict[str, Any]:
    return write_as(args, "coordinator", "settle", question=args.question)


def command_handoff(args: argparse.Namespace) -> dict[str, Any]:
    return write_as(
        args, "coordinator", "handoff", item=args.item, item_kind=args.kind, destination=args.to,
        findings=args.finding, questions=args.question,
    )


def command_ack(args: argparse.Namespace) -> dict[str, Any]:
    return write_as(args, "coordinator", "ack", handoff=args.handoff, file=args.file, to_user=args.to_user)


def command_close(args: argparse.Namespace) -> dict[str, Any]:
    result = write_as(args, "coordinator", "close")
    return {"effort": args.effort, "closed": True, "seq": result["seq"]}


def command_questions(args: argparse.Namespace) -> dict[str, Any]:
    effort = check_name("effort", args.effort)

    _, derived, _ = read_state(effort)
    if not derived["open"]:
        raise NotOpen(f"{effort} is not open; start it with /coordinate.")

    open_questions = [q for q in public_view(derived)["questions"] if not q["settled"]]
    return {"effort": effort, "questions": open_questions}


def command_gone(args: argparse.Namespace) -> dict[str, Any]:
    effort = check_name("effort", args.effort)
    session_id = check_session_id(args.session_id)

    gen_dir, derived, _ = read_state(effort)
    if gen_dir is None or not derived["open"]:
        raise NotOpen(f"{effort} is not open; start it with /coordinate.")

    held = derived["coordinator"]
    if held["session_id"] != session_id:
        raise Refused("only the current coordinator claim writes gone")

    row = next((r for r in derived["roster"] if r["claim"] == args.claim), None)
    if row is not None and row["status"] != "active":
        return {"effort": effort, "claim": args.claim, "recorded": False, "status": row["status"]}

    event = append(gen_dir, held["seq"], "gone", session_id, claim=args.claim)
    return {"effort": effort, "claim": args.claim, "recorded": True, "seq": event["seq"]}


def end_record(session_id: str) -> tuple[Path, dict[str, Any]]:
    record = read_record(session_id)
    if record is None:
        raise NotOpen("no coordination record for this session")
    return state_root() / record["effort"] / str(record["generation"]), record


def command_end(args: argparse.Namespace) -> dict[str, Any]:
    session_id = check_session_id(args.session_id)

    try:
        gen_dir, record = end_record(session_id)
    except NotOpen:
        return {"recorded": False}

    if not gen_dir.is_dir():
        try:
            (by_session_dir() / session_id).unlink()
        except OSError:
            pass
        return {"recorded": False}

    if args.detach:
        log = gen_dir / f"stop-{record['claim']}.log"
        try:
            session_hooks.detach([sys.executable, __file__, "end", "--session-id", session_id], log)
        except OSError as e:
            raise Unavailable(f"cannot detach the stop hooks: {e}")
        return {"recorded": True, "detached": True, "log": str(log)}

    result: dict[str, Any] = {"recorded": True, "left": False}
    role = record["role"]
    effort = record["effort"]

    if role in JOINING_ROLES:
        try:
            event = append(gen_dir, record["claim"], "leave", session_id)
            result["left"] = True
            note = repaired_note(event, record["claim"])
            if note:
                result["repaired"] = note
        except CoordinationError as e:
            result["leave_error"] = str(e)

    scope_name = record.get("scope_name")
    raw_scope = None
    if role in JOINING_ROLES:
        _, derived, _ = read_state(effort)
        row = next((r for r in derived["roster"] if r["claim"] == record["claim"]), None)
        raw_scope = row["raw_scope"] if row else None

    result["hooks"] = session_hooks.run_hooks(
        "coordination", "stop", hook_payload("stop", role, effort, scope_name, raw_scope)
    )

    try:
        (by_session_dir() / session_id).unlink()
    except OSError:
        pass
    return result


# -- command line -----------------------------------------------------------------------------


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        print(f"coordination: {message}", file=sys.stderr)
        sys.exit(EXIT_INVALID)


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(prog="coordination.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser)

    def command(name: str, summary: str, run: Callable[..., Any], *positionals: str, session: bool = True) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=summary)
        for positional in positionals:
            p.add_argument(positional)
        if session:
            p.add_argument("--session-id", help="the calling session; defaults to CLAUDE_CODE_SESSION_ID")
        p.set_defaults(run=run)
        return p

    p = command("open", "open an effort, or claim its coordinator row", command_open, "effort")
    p.add_argument("--description", help="the effort's free-text description; the latest one wins")
    p.add_argument("--reclaim", action="store_true", help="the user confirmed that no live session holds the name")

    p = command("join", "register a participant or a fixer", command_join, "effort")
    p.add_argument("--role", required=True, choices=JOINING_ROLES)
    p.add_argument("scope_name")
    p.add_argument("raw_scope")
    p.add_argument("--reclaim", action="store_true", help="the user confirmed that no live session holds the name")

    command("row", "print one roster row, with its raw scope", command_row, "effort", "scope_name", session=False)
    command("state", "print the roster, findings, questions, and hand-offs as JSON", command_state, "effort", session=False)

    p = command("render", "print the effort as Markdown, with times in the user's zone", command_render, "effort", session=False)
    p.add_argument("--generation", type=int, help="a generation to print; defaults to the current one")

    p = command("gone", "record that a registered session is no longer listed", command_gone, "effort")
    p.add_argument("--claim", required=True, type=int, help="the claim the coordinator read before it called ListAgents")

    p = command("finding", "add a finding, a dispute, or a corroboration", command_finding, "effort")
    p.add_argument("--text", required=True)
    p.add_argument("--confidence", required=True, choices=CONFIDENCES)
    evidence = p.add_mutually_exclusive_group(required=True)
    evidence.add_argument("--evidence", help="the evidence text")
    evidence.add_argument("--evidence-file", help="a file holding the evidence, or - for stdin; at most 64 KiB")
    p.add_argument("--replaces", help="a finding of this scope that this one replaces")
    link = p.add_mutually_exclusive_group()
    link.add_argument("--disputes", help="another participant's finding that this one disputes")
    link.add_argument("--corroborates", help="another participant's finding that this one corroborates")

    p = command("mark", "change the status of a finding its author wrote", command_mark, "effort", "finding")
    p.add_argument("--status", required=True, choices=STATUSES)

    p = command("query", "log a read-only query that crosses scopes", command_query, "effort")
    p.add_argument("--scope", required=True, help="the scope the query reaches")
    p.add_argument("--text", required=True)

    p = command("ask", "send a question; it goes to every participant unless --to names some", command_ask, "effort")
    p.add_argument("--text", required=True)
    p.add_argument("--to", action="append", help="an addressee scope; repeat for more")
    p.add_argument("--about", help="a finding the question is about; a dispute goes to its target's owner")

    p = command("answer", "answer a question addressed to this scope", command_answer, "effort", "question")
    p.add_argument("--text", required=True)
    p.add_argument("--finding", action="append", help="a finding the answer cites; repeat for more")

    command("settle", "end a question", command_settle, "effort", "question")
    command("questions", "list each open question with who has not answered", command_questions, "effort", session=False)

    p = command("handoff", "record an item sent to its owner at close", command_handoff, "effort")
    p.add_argument("--item", required=True)
    p.add_argument("--kind", required=True, choices=ITEM_KINDS)
    p.add_argument("--to", required=True, help="the owner it goes to")
    p.add_argument("--finding", action="append", help="a finding the item carries; repeat for more")
    p.add_argument("--question", action="append", help="a question the item carries; repeat for more")

    p = command("ack", "record the owner's acknowledgment of a hand-off", command_ack, "effort", "handoff")
    ack = p.add_mutually_exclusive_group(required=True)
    ack.add_argument("--file", help="the absolute path of the evidence the owner saved, outside any scratchpad")
    ack.add_argument("--to-user", action="store_true", help="the user has the item and its evidence")

    command("close", "close the effort, once every hand-off is acknowledged", command_close, "effort")

    p = command("end", "write a session's leave and run its stop hooks", command_end, session=True)
    p.add_argument("--detach", action="store_true", help="run in a new session and return at once")

    return parser


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv[1:])

    try:
        result = args.run(args)
    except CoordinationError as e:
        print(f"coordination: {e}", file=sys.stderr)
        return e.status

    if isinstance(result, str):
        sys.stdout.write(result)
    else:
        json.dump(result, sys.stdout, indent=2)
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
