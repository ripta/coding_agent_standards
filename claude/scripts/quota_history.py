#!/usr/bin/env python3
"""Read the quota history the statusline records.

    python3 quota_history.py at TIME [--account UUID] [--json] [--db PATH]
    python3 quota_history.py windows [--account UUID] [--json] [--db PATH]
    python3 quota_history.py export --csv [--account UUID] [--db PATH]

`statusline.sh` writes one sample per successful usage fetch to
`~/.local/state/coding_agent_standards/statusline/quota-history.db`. This script only reads it.

`at` prints the latest sample at or before TIME. TIME is ISO 8601, such as `2026-12-14T14:00` or
`2026-12-14 14:00:00+00:00`. A time with no offset is local time.

`windows` lists each 5-hour window, oldest first: when it started and reset, its first and last samples, its peak
utilization, and its burn rate in percentage points per hour between its first and last samples. A window is
identified by its reset time, rounded to the minute, since the endpoint's reset time jitters by under a second
between fetches.

`export --csv` writes every sample row to stdout, without the raw response, with times as ISO 8601 in UTC.

A database that holds more than one account needs `--account`, so a window never mixes two accounts' quota. Pass
`--account none` for the rows of sessions whose account was unknown. Errors go to stderr with exit status 1.
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_DB = Path.home() / ".local/state/coding_agent_standards/statusline/quota-history.db"
SCHEMA_VERSION = 1
WINDOW_SECONDS = 5 * 3600

SAMPLE_COLUMNS = [
    "id",
    "fetched_at",
    "account_uuid",
    "org_uuid",
    "five_hour_pct",
    "five_hour_resets_at",
    "seven_day_pct",
    "seven_day_resets_at",
    "extra_enabled",
    "extra_used",
    "extra_limit",
    "extra_currency",
]
TIME_COLUMNS = {"fetched_at", "five_hour_resets_at", "seven_day_resets_at"}


class UsageError(Exception):
    pass


def connect(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise UsageError(f"no quota history at {path}. The statusline creates it on its first usage fetch")

    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version != SCHEMA_VERSION:
        raise UsageError(f"{path} is at schema version {version}, and this script reads version {SCHEMA_VERSION}")
    return db


def account_filter(db: sqlite3.Connection, account: str | None) -> tuple[str, tuple[Any, ...]]:
    """Return a WHERE clause and its parameters that pick one account's rows."""
    if account == "none":
        return "account_uuid IS NULL", ()
    if account is not None:
        return "account_uuid = ?", (account,)

    accounts = [row[0] for row in db.execute("SELECT DISTINCT account_uuid FROM samples")]
    if len(accounts) > 1:
        named = ", ".join("none" if a is None else a for a in accounts)
        raise UsageError(f"the history holds more than one account, so pass --account. Accounts: {named}")
    return "1 = 1", ()


def parse_time(text: str) -> int:
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        raise UsageError(f"cannot read {text!r} as a time. Use ISO 8601, such as 2026-12-14T14:00") from None
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return int(moment.timestamp())


def iso(epoch: int | None, utc: bool = False) -> str | None:
    if epoch is None:
        return None
    moment = datetime.fromtimestamp(epoch, timezone.utc)
    return moment.isoformat() if utc else moment.astimezone().isoformat()


def at(db: sqlite3.Connection, account: str | None, when: int) -> dict[str, Any]:
    where, params = account_filter(db, account)
    row = db.execute(
        f"SELECT {', '.join(SAMPLE_COLUMNS)} FROM samples WHERE {where} AND fetched_at <= ? "
        "ORDER BY fetched_at DESC, id DESC LIMIT 1",
        (*params, when),
    ).fetchone()
    if row is None:
        raise UsageError(f"no sample at or before {iso(when)}")

    sample = dict(zip(SAMPLE_COLUMNS, row))
    limits = [
        {"kind": kind, "model": model, "percent": percent, "resets_at": iso(resets), "is_active": bool(active)}
        for kind, model, percent, resets, active in db.execute(
            "SELECT kind, model, percent, resets_at, is_active FROM limits WHERE sample_id = ? ORDER BY rowid",
            (sample["id"],),
        )
    ]

    return {
        "fetched_at": iso(sample["fetched_at"]),
        "age_seconds": when - sample["fetched_at"],
        "account_uuid": sample["account_uuid"],
        "five_hour": window_view(sample["five_hour_pct"], sample["five_hour_resets_at"]),
        "seven_day": window_view(sample["seven_day_pct"], sample["seven_day_resets_at"]),
        "extra_usage": {
            "enabled": None if sample["extra_enabled"] is None else bool(sample["extra_enabled"]),
            "used": sample["extra_used"],
            "limit": sample["extra_limit"],
            "currency": sample["extra_currency"],
        },
        "limits": limits,
    }


def window_view(pct: float | None, resets: int | None) -> dict[str, Any] | None:
    if pct is None:
        return None
    return {"used_pct": pct, "remaining_pct": round(100 - pct, 4), "resets_at": iso(resets)}


def windows(db: sqlite3.Connection, account: str | None) -> list[dict[str, Any]]:
    where, params = account_filter(db, account)
    rows = db.execute(
        f"SELECT fetched_at, five_hour_pct, five_hour_resets_at FROM samples WHERE {where} "
        "AND five_hour_pct IS NOT NULL AND five_hour_resets_at IS NOT NULL ORDER BY fetched_at, id",
        params,
    ).fetchall()

    grouped: dict[int, list[tuple[int, float]]] = {}
    for fetched, pct, resets in rows:
        grouped.setdefault(round(resets / 60) * 60, []).append((fetched, pct))

    result = []
    for resets, samples in sorted(grouped.items()):
        (first_at, first_pct), (last_at, last_pct) = samples[0], samples[-1]
        hours = (last_at - first_at) / 3600
        result.append(
            {
                "started_at": iso(resets - WINDOW_SECONDS),
                "resets_at": iso(resets),
                "samples": len(samples),
                "first_sample_at": iso(first_at),
                "last_sample_at": iso(last_at),
                "first_pct": first_pct,
                "last_pct": last_pct,
                "peak_pct": max(pct for _, pct in samples),
                "burn_pct_per_hour": round((last_pct - first_pct) / hours, 4) if hours > 0 else None,
            }
        )
    return result


def export_csv(db: sqlite3.Connection, account: str | None, out: Any) -> None:
    where, params = account_filter(db, account)
    writer = csv.writer(out)
    writer.writerow(SAMPLE_COLUMNS)
    for row in db.execute(f"SELECT {', '.join(SAMPLE_COLUMNS)} FROM samples WHERE {where} ORDER BY fetched_at, id", params):
        writer.writerow(
            iso(value, utc=True) if column in TIME_COLUMNS else value for column, value in zip(SAMPLE_COLUMNS, row)
        )


def print_at(view: dict[str, Any]) -> None:
    print(f"Sample from {view['fetched_at']}, {view['age_seconds']}s before the time asked")
    for name in ("five_hour", "seven_day"):
        window = view[name]
        if window is not None:
            print(f"  {name}: {window['used_pct']}% used, {window['remaining_pct']}% left, resets {window['resets_at']}")
    for limit in view["limits"]:
        label = limit["kind"] if limit["model"] is None else f"{limit['kind']} ({limit['model']})"
        state = "" if limit["is_active"] else ", inactive"
        print(f"  {label}: {limit['percent']}%, resets {limit['resets_at']}{state}")
    extra = view["extra_usage"]
    if extra["enabled"]:
        print(f"  extra usage: {extra['used']} of {extra['limit']} {extra['currency']} minor units")


def print_windows(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("No 5-hour windows recorded")
        return
    print("started_at                 resets_at                  samples  peak%   burn%/h")
    for row in rows:
        burn = "-" if row["burn_pct_per_hour"] is None else f"{row['burn_pct_per_hour']:.2f}"
        print(f"{row['started_at']:<26} {row['resets_at']:<26} {row['samples']:>7}  {row['peak_pct']:>5.1f}  {burn:>8}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="quota_history.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="the history database to read")
    sub = parser.add_subparsers(dest="command", required=True)

    p_at = sub.add_parser("at", help="the latest sample at or before a time")
    p_at.add_argument("time")
    p_windows = sub.add_parser("windows", help="each 5-hour window, with its peak and burn rate")
    p_export = sub.add_parser("export", help="every sample row")
    p_export.add_argument("--csv", action="store_true", required=True, help="write CSV to stdout")

    for p in (p_at, p_windows, p_export):
        p.add_argument("--account", help="the account UUID to read, or `none` for unknown accounts")
    for p in (p_at, p_windows):
        p.add_argument("--json", action="store_true", help="print JSON")

    args = parser.parse_args(argv)
    try:
        db = connect(args.db)
        if args.command == "at":
            view = at(db, args.account, parse_time(args.time))
            print(json.dumps(view, indent=2)) if args.json else print_at(view)
        elif args.command == "windows":
            rows = windows(db, args.account)
            print(json.dumps(rows, indent=2)) if args.json else print_windows(rows)
        else:
            export_csv(db, args.account, sys.stdout)
    except UsageError as e:
        print(f"quota_history.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
