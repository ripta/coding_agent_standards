#!/usr/bin/env python3
"""Own an effort's shared directory for the coordination protocol.

    python3 coordination.py open EFFORT [--reclaim]
    python3 coordination.py join EFFORT --role participant|fixer SCOPE_NAME RAW_SCOPE [--reclaim]
    python3 coordination.py row EFFORT SCOPE_NAME
    python3 coordination.py state EFFORT
    python3 coordination.py gone EFFORT --claim N
    python3 coordination.py end --session-id ID [--detach]

The protocol is in project-management/coordination.md. Nobody edits the directory by hand.

Efforts live under ~/.local/state/coding_agent_standards/coordination/. Each effort has numbered
generations, `<effort>/<n>/`. A generation is made by an atomic mkdir, and the highest is current.
Opening a closed effort makes the next generation, so a reused name never inherits a roster. A
generation holds `format.json`, a `lock` file, and one `<claim>.jsonl` event file per claim. The
directories are mode 0700 and the files 0600.

`open` claims the coordinator row. A session that holds the current coordinator claim gets it back.
Another session needs --reclaim, which says its user confirmed that no live session holds the
name. `join` registers a participant or a fixer. A fixer's raw scope is an absolute repo path. It
refuses a scope name the roster holds, a raw scope a participant holds, and an overlapping repo
path among participants. `row` prints one roster row, with its raw scope. `state` prints the
roster. `gone` records that a registered session is no longer listed, and only the current
coordinator may write it. `end` writes the session's `leave` and runs its stop hooks, and
--detach does that in a new session so SessionEnd's budget is never at risk.

The session ID comes from --session-id, or else CLAUDE_CODE_SESSION_ID. Each claim records it, and
only that session may append to the claim's file. A fork or a /clear gets a new ID, so it claims
again with --reclaim. By-session records live in coordination/_by-session/, outside the alphabet
of effort names and apart from the guardian's.

Names use [A-Za-z0-9][A-Za-z0-9.-]*. A raw scope is never a path component or a session name.

Exit status: 0 ok, 1 invalid input, 2 the effort is not open, 3 refused, 4 the directory cannot
be used. Success prints JSON on stdout. Every other status prints a message on stderr.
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
from typing import Any, Iterator, NoReturn, Optional

import session_hooks

NAME = r"[A-Za-z0-9][A-Za-z0-9.-]*"
SESSION_ID = r"[A-Za-z0-9-]+"
ROLES = ("coordinator", "participant", "fixer")
JOINING_ROLES = ("participant", "fixer")
FORMAT_MAJOR = 1
FORMAT_MINOR = 0
LOCK_DEADLINE = 10.0
LOCK_POLL = 0.02
MAX_RAW_SCOPE = 1024

EXIT_INVALID = 1
EXIT_NOT_OPEN = 2
EXIT_REFUSED = 3
EXIT_UNAVAILABLE = 4

# The kinds an append may write after a claim. M3 adds the rest.
APPEND_KINDS = ("leave", "gone", "close")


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


def generations(effort_dir: Path) -> list[int]:
    if not effort_dir.is_dir():
        return []
    return sorted(int(p.name) for p in effort_dir.iterdir() if re.fullmatch(r"[0-9]+", p.name) and p.is_dir())


def init_generation(gen_dir: Path) -> None:
    """Create format.json and the lock file once. Neither is ever rewritten or replaced."""
    tmp = gen_dir / f"format.json.tmp.{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(json.dumps({"major": FORMAT_MAJOR, "minor": FORMAT_MINOR}) + "\n")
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


def check_format(gen_dir: Path) -> None:
    try:
        meta = json.loads((gen_dir / "format.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError) as e:
        raise Unavailable(f"unreadable {gen_dir / 'format.json'}: {e}")

    major = meta.get("major") if isinstance(meta, dict) else None
    if not isinstance(major, int) or major > FORMAT_MAJOR:
        raise Unavailable(
            f"{gen_dir} uses format major {major}, and this plugin reads {FORMAT_MAJOR}. "
            "Update the plugin on this session's side."
        )


@contextmanager
def locked(gen_dir: Path, deadline: float = LOCK_DEADLINE) -> Iterator[None]:
    """Hold the generation's flock, or raise Unavailable when the deadline passes."""
    try:
        fd = os.open(gen_dir / "lock", os.O_RDWR)
    except FileNotFoundError:
        raise NotOpen("the effort is not open")
    except OSError as e:
        raise Unavailable(f"cannot open the lock in {gen_dir}: {e}")

    try:
        limit = time.monotonic() + deadline
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= limit:
                    raise Unavailable(f"timed out after {deadline:g}s waiting for the lock in {gen_dir}")
                time.sleep(LOCK_POLL)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


# -- events -----------------------------------------------------------------------------------


def _parses(line: str) -> bool:
    try:
        return isinstance(json.loads(line), dict)
    except ValueError:
        return False


def load_events(gen_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Read every event in seq order. A torn final line is skipped. Other bad lines are warnings."""
    events: list[dict[str, Any]] = []
    warnings: list[str] = []

    files = sorted(
        (int(p.stem), p) for p in gen_dir.glob("*.jsonl") if re.fullmatch(r"[0-9]+", p.stem)
    )
    for number, path in files:
        try:
            raw = path.read_bytes().decode("utf-8", errors="replace")
        except OSError as e:
            raise Unavailable(f"cannot read {path}: {e}")

        if not any(_parses(line) for line in raw.split("\n")):
            warnings.append(f"{path.name}: no readable claim event")

        lines = raw.split("\n")
        torn_tail = lines[-1] != ""
        if not torn_tail:
            lines.pop()

        for index, line in enumerate(lines):
            try:
                event = json.loads(line)
            except ValueError:
                event = None

            if not isinstance(event, dict) or not isinstance(event.get("seq"), int):
                if index == len(lines) - 1 and torn_tail:
                    continue
                warnings.append(f"{path.name}:{index + 1}: unreadable line skipped")
                continue

            event["_file"] = number
            events.append(event)

    events.sort(key=lambda e: e["seq"])
    return events, warnings


def derive(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Derive the roster and the effort's status from events in sequence order.

    A leave or gone changes a row only when it names the row's current claim, so a reclaim
    survives a late one. A leave counts only from its own claim's file. A gone counts only from a
    coordinator claim's file.
    """
    claims: dict[int, dict[str, Any]] = {}
    ended: dict[int, str] = {}
    rows: dict[str, dict[str, Any]] = {}
    coordinator: Optional[dict[str, Any]] = None
    closed = False

    for event in events:
        kind = event.get("kind")
        seq = event["seq"]
        source = claims.get(event["_file"])

        if kind == "claim":
            role = event.get("role")
            if event["_file"] != seq or role not in ROLES:
                continue
            claims[seq] = event
            if role == "coordinator":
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
            if claim and claim["role"] in JOINING_ROLES and source and source["role"] == "coordinator":
                ended[target] = "gone"

        elif kind == "close":
            if source and source["role"] == "coordinator":
                closed = True

    roster = []
    for name, claim in sorted(rows.items(), key=lambda item: item[1]["seq"]):
        roster.append({
            "scope_name": name,
            "role": claim["role"],
            "session_name": claim.get("session_name"),
            "raw_scope": claim.get("raw_scope"),
            "claim": claim["seq"],
            "session_id": claim.get("session_id"),
            "status": ended.get(claim["seq"], "active"),
        })

    return {
        "claims": claims,
        "coordinator": coordinator,
        "closed": closed,
        "open": coordinator is not None and not closed,
        "roster": roster,
    }


def write_line(path: Path, line: str, create_only: bool = False) -> None:
    """Append one line. A file that does not end in a newline gets one first."""
    flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | (os.O_EXCL if create_only else 0)
    fd = os.open(path, flags, 0o600)
    try:
        size = os.fstat(fd).st_size
        prefix = b""
        if size > 0 and os.pread(fd, 1, size - 1) != b"\n":
            prefix = b"\n"
        os.write(fd, prefix + (line + "\n").encode("utf-8"))
    finally:
        os.close(fd)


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

    write_line(gen_dir / f"{seq}.jsonl", json.dumps(event, sort_keys=True), create_only=True)
    return event


def append(gen_dir: Path, owner_claim: int, kind: str, session_id: str, **fields: Any) -> dict[str, Any]:
    """Append one event to a claim's own file, and return it.

    Only the session that made the claim may append to its file. A leave names its own claim. A
    gone and a close come only from the current coordinator claim.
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

        if kind == "leave":
            if owner["role"] not in JOINING_ROLES:
                raise Refused("only a participant or a fixer leaves")
            fields = {"claim": owner_claim}
        else:
            if owner["role"] != "coordinator" or derived["coordinator"]["seq"] != owner_claim:
                raise Refused(f"only the current coordinator claim writes {kind}")
            if kind == "gone":
                target = derived["claims"].get(fields.get("claim"))
                if target is None or target["role"] not in JOINING_ROLES:
                    raise Refused("a gone must name a participant's or a fixer's claim")

        event = {"seq": next_seq(gen_dir, events), "kind": kind, "time": now(), "session_id": session_id, **fields}
        write_line(gen_dir / f"{owner_claim}.jsonl", json.dumps(event, sort_keys=True))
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
    the same repo, and two fixers in one repo both register.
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


# -- commands ---------------------------------------------------------------------------------


def current_generation(effort: str) -> Optional[Path]:
    effort_dir = state_root() / effort
    numbers = generations(effort_dir)
    return effort_dir / str(numbers[-1]) if numbers else None


def read_state(effort: str) -> tuple[Optional[Path], dict[str, Any], list[str]]:
    gen_dir = current_generation(effort)
    if gen_dir is None:
        return None, derive([]), []

    check_format(gen_dir)
    events, warnings = load_events(gen_dir)
    return gen_dir, derive(events), warnings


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
    effort_dir = state_root() / effort
    private_dir(effort_dir)

    while True:
        numbers = generations(effort_dir)
        newest = numbers[-1] if numbers else 0

        if newest:
            gen_dir = effort_dir / str(newest)
            check_format(gen_dir)
            events, _ = load_events(gen_dir)
            if not derive(events)["closed"]:
                return gen_dir

        gen_dir = effort_dir / str(newest + 1)
        try:
            os.mkdir(gen_dir, 0o700)
        except FileExistsError:
            continue
        except OSError as e:
            raise Unavailable(f"{grant_hint(gen_dir)} ({e})")

        os.chmod(gen_dir, 0o700)
        init_generation(gen_dir)
        return gen_dir


def command_open(args: argparse.Namespace) -> dict[str, Any]:
    effort = check_name("effort", args.effort)
    session_id = check_session_id(args.session_id)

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

    record_claim(session_id, gen_dir, claim, effort)

    result: dict[str, Any] = {
        "effort": effort,
        "generation": int(gen_dir.name),
        "role": "coordinator",
        "claim": claim["seq"],
        "session_name": claim["session_name"],
        "reclaimed": fresh and held is not None,
        "existing": not fresh,
        "hooks": [],
    }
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

    record_claim(session_id, gen_dir, claim, effort)

    result: dict[str, Any] = {
        "effort": effort,
        "generation": int(gen_dir.name),
        "role": role,
        "scope_name": scope_name,
        "claim": claim["seq"],
        "session_name": claim["session_name"],
        "reclaimed": reclaimed,
        "existing": not fresh,
        "hooks": [],
    }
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
    held = derived["coordinator"]
    coordinator = None
    if held:
        coordinator = {
            "session_name": held["session_name"],
            "claim": held["seq"],
            "session_id": held["session_id"],
        }

    return {
        "effort": effort,
        "generation": int(gen_dir.name) if gen_dir else None,
        "open": derived["open"],
        "coordinator": coordinator,
        "roster": [{k: v for k, v in row.items() if k != "session_id"} for row in derived["roster"]],
        "warnings": warnings,
    }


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
            append(gen_dir, record["claim"], "leave", session_id)
            result["left"] = True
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

    def common(p: argparse.ArgumentParser, effort: bool = True) -> None:
        if effort:
            p.add_argument("effort")
        p.add_argument("--session-id", help="the calling session; defaults to CLAUDE_CODE_SESSION_ID")

    p = sub.add_parser("open", help="open an effort, or claim its coordinator row")
    common(p)
    p.add_argument("--reclaim", action="store_true", help="the user confirmed that no live session holds the name")
    p.set_defaults(run=command_open)

    p = sub.add_parser("join", help="register a participant or a fixer")
    common(p)
    p.add_argument("--role", required=True, choices=JOINING_ROLES)
    p.add_argument("scope_name")
    p.add_argument("raw_scope")
    p.add_argument("--reclaim", action="store_true", help="the user confirmed that no live session holds the name")
    p.set_defaults(run=command_join)

    p = sub.add_parser("row", help="print one roster row, with its raw scope")
    p.add_argument("effort")
    p.add_argument("scope_name")
    p.set_defaults(run=command_row)

    p = sub.add_parser("state", help="print the roster")
    p.add_argument("effort")
    p.set_defaults(run=command_state)

    p = sub.add_parser("gone", help="record that a registered session is no longer listed")
    common(p)
    p.add_argument("--claim", required=True, type=int, help="the claim the coordinator read before it called ListAgents")
    p.set_defaults(run=command_gone)

    p = sub.add_parser("end", help="write a session's leave and run its stop hooks")
    common(p, effort=False)
    p.add_argument("--detach", action="store_true", help="run in a new session and return at once")
    p.set_defaults(run=command_end)

    return parser


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv[1:])

    try:
        result = args.run(args)
    except CoordinationError as e:
        print(f"coordination: {e}", file=sys.stderr)
        return e.status

    json.dump(result, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
