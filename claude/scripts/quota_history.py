#!/usr/bin/env python3
"""Read the usage history the statusline records.

    python3 quota_history.py daily [--type subscription|bedrock] [--account ID] [--by-model] [--json]
    python3 quota_history.py at TIME [--account UUID] [--json]
    python3 quota_history.py windows [--account UUID] [--json]
    python3 quota_history.py export --csv [--account UUID]

Every command also takes `--db PATH` for the quota history and `--bedrock-db PATH` for the Bedrock history, before
the command name.

`statusline.sh` writes two databases under `~/.local/state/coding_agent_standards/statusline/`, and this script only
reads them. `quota-history.db` holds one sample per successful fetch of a subscription's usage quota.
`bedrock-history.db` holds Bedrock token counts per AWS account, region, model, and hour, as CloudWatch reports them
for the whole AWS account.

`daily` covers both kinds of account in one table, one row per local day per account, with a type column. A
subscription row shows the extra-usage credits spent that day and the peak 5-hour and 7-day utilization sampled. A
Bedrock row shows its token counts and estimated cost, priced at the rates in effect when each hour was recorded. A
spend that ends in `+` is a lower bound: some tokens had no price, or only the cheapest tier's. A Bedrock row whose
note names an `arn account` counted hours for a model whose ARN named a different account than the one CloudWatch was
read from, so those numbers may not be the session's usage. `--by-model` splits
each Bedrock row by model. `--type` limits the table to one kind. A database that does not exist yet is skipped,
unless `--type` asks for it.

The other commands read only the quota history.

`at` prints the latest sample at or before TIME. TIME is ISO 8601, such as `2026-12-14T14:00` or
`2026-12-14 14:00:00+00:00`. A time with no offset is local time.

`windows` lists each 5-hour window, oldest first: when it started and reset, its first and last samples, its peak
utilization, and its burn rate in percentage points per hour between its first and last samples. A window is
identified by its reset time, rounded to the minute, since the endpoint's reset time jitters by under a second
between fetches.

`export --csv` writes every sample row to stdout, without the raw response, with times as ISO 8601 in UTC.

For `at`, `windows`, and `export`, a quota history that holds more than one account needs `--account`, so a window
never mixes two accounts' quota. `daily` keeps accounts apart on its own, so there `--account` only filters. Pass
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

HISTORY_DIR = Path.home() / ".local/state/coding_agent_standards/statusline"
DEFAULT_DB = HISTORY_DIR / "quota-history.db"
DEFAULT_BEDROCK_DB = HISTORY_DIR / "bedrock-history.db"
SCHEMA_VERSION = 1
BEDROCK_SCHEMA_VERSION = 1
TYPES = ("subscription", "bedrock")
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


def connect(path: Path, kind: str = "subscription") -> sqlite3.Connection:
    if not path.exists():
        if kind == "bedrock":
            raise UsageError(f"no Bedrock history at {path}. The statusline creates it on its first Bedrock usage fetch")
        raise UsageError(f"no quota history at {path}. The statusline creates it on its first usage fetch")

    expected = BEDROCK_SCHEMA_VERSION if kind == "bedrock" else SCHEMA_VERSION
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version != expected:
        raise UsageError(f"{path} is at schema version {version}, and this script reads version {expected}")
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


def local_day(epoch: int) -> str:
    return datetime.fromtimestamp(epoch).date().isoformat()


def daily_row(day: str, kind: str, account: str | None) -> dict[str, Any]:
    """A daily row with every column, so both kinds of account share one shape. A column the kind lacks stays None."""
    return {
        "date": day,
        "type": kind,
        "account": account,
        "region": None,
        "model_id": None,
        "foundation_model": None,
        "spend": None,
        "currency": None,
        "spend_partial": False,
        "input_tokens": None,
        "output_tokens": None,
        "cache_read_tokens": None,
        "cache_write_tokens": None,
        "five_hour_peak_pct": None,
        "seven_day_peak_pct": None,
        "samples": None,
        "arn_accounts": None,
    }


def subscription_daily(db: sqlite3.Connection, account: str | None) -> list[dict[str, Any]]:
    """One row per account per local day of quota samples.

    `extra_used` is cumulative and resets each month. A day's spend sums the increases between one account's
    consecutive samples, credited to the later sample's day. A drop is a reset, so the new value is what was spent
    since it. Credits are minor units, shown in major units like the statusline does.

    A reset shows only as a drop. When spend after a reset passes the value before it by the next sample, no drop
    shows, and that day's spend reads low."""
    where, params = "1 = 1", ()
    if account == "none":
        where = "account_uuid IS NULL"
    elif account is not None:
        where, params = "account_uuid = ?", (account,)

    rows: dict[tuple[str | None, str], dict[str, Any]] = {}
    last_used: dict[str | None, float] = {}
    for acct, fetched, five, seven, used, currency in db.execute(
        "SELECT account_uuid, fetched_at, five_hour_pct, seven_day_pct, extra_used, extra_currency FROM samples "
        f"WHERE {where} ORDER BY fetched_at, id",
        params,
    ):
        day = local_day(fetched)
        row = rows.setdefault((acct, day), daily_row(day, "subscription", acct))
        row["samples"] = (row["samples"] or 0) + 1
        for column, pct in (("five_hour_peak_pct", five), ("seven_day_peak_pct", seven)):
            if pct is not None and (row[column] is None or pct > row[column]):
                row[column] = pct
        if currency is not None:
            row["currency"] = currency

        if used is None:
            continue
        if acct in last_used:
            delta = used - last_used[acct]
            row["spend"] = (row["spend"] or 0) + (delta if delta >= 0 else used) / 100
        else:
            # What was spent before the account's first sample is unknown, so its day's spend is a lower bound
            row["spend"] = row["spend"] or 0.0
            row["spend_partial"] = True
        last_used[acct] = used

    return list(rows.values())


def bedrock_daily(db: sqlite3.Connection, account: str | None, by_model: bool) -> list[dict[str, Any]]:
    """One row per AWS account per local day, or per model too. Each hour is priced at the rates stored with it.

    `arn_accounts` lists every other account a counted hour's model ARN named. Those hours came from the caller's
    CloudWatch, which may not hold the session's usage."""
    where, params = "1 = 1", ()
    if account == "none":
        return []
    if account is not None:
        where, params = "aws_account = ?", (account,)

    rows: dict[tuple, dict[str, Any]] = {}
    for (acct, region, model_id, foundation, arn_acct, hour, tin, tout, tcr, tcw, pin, pout, pcr, pcw, floor) in db.execute(
        "SELECT aws_account, region, model_id, foundation_model, arn_account, hour_start, input_tokens, output_tokens, "
        "cache_read_tokens, cache_write_tokens, input_price, output_price, cache_read_price, cache_write_price, "
        f"price_is_floor FROM hours WHERE {where} ORDER BY hour_start",
        params,
    ):
        day = local_day(hour)
        key = (acct, day, region, model_id) if by_model else (acct, day)
        row = rows.get(key)
        if row is None:
            row = rows[key] = daily_row(day, "bedrock", acct)
            row.update(currency="USD", input_tokens=0, output_tokens=0, cache_read_tokens=0, cache_write_tokens=0,
                       arn_accounts=[])
            if by_model:
                row.update(region=region, model_id=model_id, foundation_model=foundation)

        if arn_acct is not None and arn_acct != acct and arn_acct not in row["arn_accounts"]:
            row["arn_accounts"] = sorted([*row["arn_accounts"], arn_acct])

        row["input_tokens"] += tin
        row["output_tokens"] += tout
        row["cache_read_tokens"] += tcr
        row["cache_write_tokens"] += tcw

        used = tin + tout + tcr + tcw
        if pin is None or pout is None:
            row["spend_partial"] = row["spend_partial"] or used > 0
            continue
        cost = (tin * pin + tout * pout + tcr * (pcr or 0) + tcw * (pcw or 0)) / 1_000_000
        row["spend"] = (row["spend"] or 0) + cost
        row["spend_partial"] = row["spend_partial"] or (bool(floor) and used > 0)

    return list(rows.values())


def daily(
    quota_db: Path, bedrock_db: Path, kind: str | None, account: str | None, by_model: bool
) -> list[dict[str, Any]]:
    """Both kinds of account in one list. A database that does not exist yet is skipped, unless `kind` asks for it,
    since a machine that never ran a Bedrock session has no Bedrock history. A database at another schema version is
    an error, never skipped, so a total never silently leaves an account out."""
    sources = [("subscription", quota_db), ("bedrock", bedrock_db)]
    if kind is not None:
        sources = [source for source in sources if source[0] == kind]

    present = [(name, path) for name, path in sources if kind is not None or path.exists()]
    if not present:
        raise UsageError(
            f"no usage history at {quota_db} or {bedrock_db}. The statusline creates them on its first usage fetch"
        )

    rows: list[dict[str, Any]] = []
    for name, path in present:
        db = connect(path, name)
        rows += subscription_daily(db, account) if name == "subscription" else bedrock_daily(db, account, by_model)

    for row in rows:
        if row["spend"] is not None:
            row["spend"] = round(row["spend"], 2)
    rows.sort(key=lambda r: (r["date"], TYPES.index(r["type"]), r["account"] or "", r["model_id"] or ""))
    return rows


def print_daily(rows: list[dict[str, Any]], by_model: bool) -> None:
    if not rows:
        print("No usage recorded")
        return

    def number(value: Any) -> str:
        return "" if value is None else f"{value:,}"

    def pct(value: Any) -> str:
        return "" if value is None else f"{value:.1f}"

    def spend(row: dict[str, Any]) -> str:
        if row["spend"] is None:
            return "?" if row["spend_partial"] else ""
        mark = "+" if row["spend_partial"] else ""
        return f"{row['spend']:.2f}{mark} {row['currency'] or ''}".strip()

    header = ["date", "type", "account"]
    if by_model:
        header.append("model")
    header += ["spend", "input", "output", "cache_read", "cache_write", "5h_peak%", "7d_peak%", "note"]

    table = [header]
    for row in rows:
        line = [row["date"], row["type"], row["account"] or "none"]
        if by_model:
            line.append(row["foundation_model"] or row["model_id"] or "")
        line += [
            spend(row),
            number(row["input_tokens"]),
            number(row["output_tokens"]),
            number(row["cache_read_tokens"]),
            number(row["cache_write_tokens"]),
            pct(row["five_hour_peak_pct"]),
            pct(row["seven_day_peak_pct"]),
            ", ".join(f"arn account {a}" for a in row["arn_accounts"] or []),
        ]
        table.append(line)

    text_columns = 4 if by_model else 3
    note = len(header) - 1
    widths = [max(len(line[i]) for line in table) for i in range(len(header))]
    for line in table:
        cells = [
            cell.ljust(widths[i]) if i < text_columns or i == note else cell.rjust(widths[i])
            for i, cell in enumerate(line)
        ]
        print("  ".join(cells).rstrip())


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
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="the quota history database to read")
    parser.add_argument("--bedrock-db", type=Path, default=DEFAULT_BEDROCK_DB, help="the Bedrock history database")
    sub = parser.add_subparsers(dest="command", required=True)

    p_daily = sub.add_parser("daily", help="usage per day for every account, subscription and Bedrock")
    p_daily.add_argument("--type", choices=TYPES, help="show only one kind of account")
    p_daily.add_argument("--by-model", action="store_true", help="split each Bedrock day by model")
    p_at = sub.add_parser("at", help="the latest sample at or before a time")
    p_at.add_argument("time")
    p_windows = sub.add_parser("windows", help="each 5-hour window, with its peak and burn rate")
    p_export = sub.add_parser("export", help="every sample row")
    p_export.add_argument("--csv", action="store_true", required=True, help="write CSV to stdout")

    p_daily.add_argument("--account", help="the account UUID or AWS account ID to read, or `none` for unknown accounts")
    for p in (p_at, p_windows, p_export):
        p.add_argument("--account", help="the account UUID to read, or `none` for unknown accounts")
    for p in (p_daily, p_at, p_windows):
        p.add_argument("--json", action="store_true", help="print JSON")

    args = parser.parse_args(argv)
    try:
        if args.command == "daily":
            rows = daily(args.db, args.bedrock_db, args.type, args.account, args.by_model)
            print(json.dumps(rows, indent=2)) if args.json else print_daily(rows, args.by_model)
            return 0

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
