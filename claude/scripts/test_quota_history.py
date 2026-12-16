"""Tests for quota_history.py, the reader of the quota history the statusline records.

The schema is the contract between the two scripts, so every fixture database is created by running the real
statusline once. Rows are then replaced with synthetic samples whose expected answers are computed by hand. No test
reaches the network or the keychain.

These tests cannot prove what the live endpoint sends. That is test_statusline.py's job, as far as it can go.
"""

from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
import stat
import subprocess
from pathlib import Path

import pytest

import quota_history

HERE = Path(__file__).parent
STATUSLINE = HERE / "statusline.sh"
ACCOUNT_A = "aaaaaaaa-0000-4000-8000-000000000001"
ACCOUNT_B = "bbbbbbbb-0000-4000-8000-000000000002"

# 2026-12-14T00:00:00Z, and a reset 5 hours later
T0 = 1_797_206_400
RESET = T0 + 5 * 3600


@pytest.fixture
def db(tmp_path: Path) -> Path:
    """A history database the statusline created, emptied of its first sample."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    usage = tmp_path / "usage.json"
    usage.write_text(json.dumps({"five_hour": {"utilization": 1.0, "resets_at": "2026-12-14T05:00:00+00:00"}}))
    curl = bin_dir / "curl"
    curl.write_text(f'#!/bin/bash\ncat "{usage}"\n')
    curl.chmod(curl.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "tmp").mkdir()

    subprocess.run(
        ["bash", str(STATUSLINE)],
        input=json.dumps({"model": {"id": "claude-opus-5-5"}, "workspace": {"current_dir": str(tmp_path)}}),
        capture_output=True,
        text=True,
        env={
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "TMPDIR": str(tmp_path / "tmp"),
            "CLAUDE_CODE_OAUTH_TOKEN": "test-token",
            "TZ": "UTC",
        },
        timeout=30,
        check=True,
    )

    path = tmp_path / ".local/state/coding_agent_standards/statusline/quota-history.db"
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM limits")
        conn.execute("DELETE FROM samples")
    return path


def _add(path: Path, fetched_at: int, pct: float | None, resets: int | None, account: str | None = ACCOUNT_A,
         limits: list[tuple] = ()) -> None:
    with sqlite3.connect(path) as conn:
        cur = conn.execute(
            "INSERT INTO samples (fetched_at, account_uuid, five_hour_pct, five_hour_resets_at, extra_enabled, "
            "extra_used, extra_limit, extra_currency) VALUES (?, ?, ?, ?, 1, 3360.0, 20000.0, 'USD')",
            (fetched_at, account, pct, resets),
        )
        for limit in limits:
            conn.execute(
                "INSERT INTO limits (sample_id, kind, model, percent, resets_at, is_active) VALUES (?, ?, ?, ?, ?, ?)",
                (cur.lastrowid, *limit),
            )


def _run(path: Path, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    import contextlib

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = quota_history.main(["--db", str(path), *args])
    return code, out.getvalue(), err.getvalue()


def _json(path: Path, *args: str):
    code, out, err = _run(path, *args, "--json")
    assert code == 0, err
    return json.loads(out)


def test_at_picks_the_latest_sample_at_or_before_the_time(db: Path) -> None:
    """The question the history exists to answer. A sample after the time, or an earlier one than the latest, would
    report quota the user did not have then."""
    _add(db, T0 + 600, 10.0, RESET)
    _add(db, T0 + 1800, 25.5, RESET, limits=[("weekly_scoped", "Fable", 4.1, RESET + 86400, 0)])
    _add(db, T0 + 3600, 40.0, RESET)

    view = _json(db, "at", "2026-12-14T00:45:00+00:00")
    assert view["age_seconds"] == 900
    assert view["five_hour"]["used_pct"] == 25.5
    assert view["five_hour"]["remaining_pct"] == 74.5
    assert view["limits"] == [
        {"kind": "weekly_scoped", "model": "Fable", "percent": 4.1, "resets_at": view["limits"][0]["resets_at"],
         "is_active": False}
    ]
    assert quota_history.parse_time(view["limits"][0]["resets_at"]) == RESET + 86400


def test_at_before_any_sample_is_an_error(db: Path) -> None:
    _add(db, T0 + 600, 10.0, RESET)
    code, _, err = _run(db, "at", "2026-12-14T00:05:00Z")
    assert code == 1
    assert "no sample at or before" in err


def test_windows_group_by_reset_and_compute_peak_and_burn(db: Path) -> None:
    """Reset times jitter by under a second between fetches, so grouping on the raw second would split one window in
    two. The second window's first sample comes after a reset, so its burn starts from there, not from the first
    window. Burn is (last - first) / hours between them: (30 - 10) / 2h = 10 points an hour."""
    _add(db, T0 + 0, 10.0, RESET)
    _add(db, T0 + 3600, 35.0, RESET - 1)
    _add(db, T0 + 7200, 30.0, RESET)
    _add(db, RESET + 60, 2.0, RESET + 5 * 3600)

    rows = _json(db, "windows")
    assert [(r["samples"], r["peak_pct"], r["burn_pct_per_hour"]) for r in rows] == [(3, 35.0, 10.0), (1, 2.0, None)]
    assert quota_history.parse_time(rows[0]["started_at"]) == T0
    assert quota_history.parse_time(rows[1]["resets_at"]) == RESET + 5 * 3600


def test_two_accounts_need_an_account_choice(db: Path) -> None:
    """A window that mixed two accounts' samples would report a burn rate neither had."""
    _add(db, T0, 10.0, RESET, account=ACCOUNT_A)
    _add(db, T0 + 60, 50.0, RESET, account=ACCOUNT_B)
    _add(db, T0 + 120, 60.0, RESET, account=None)

    code, _, err = _run(db, "windows")
    assert code == 1
    assert ACCOUNT_A in err and ACCOUNT_B in err and "none" in err

    assert [r["peak_pct"] for r in _json(db, "windows", "--account", ACCOUNT_B)] == [50.0]
    assert [r["peak_pct"] for r in _json(db, "windows", "--account", "none")] == [60.0]


def test_export_writes_every_sample_with_utc_times(db: Path) -> None:
    _add(db, T0 + 600, 10.0, RESET)
    _add(db, T0 + 1200, 12.0, RESET)

    code, out, err = _run(db, "export", "--csv")
    assert code == 0, err
    rows = list(csv.DictReader(io.StringIO(out)))
    assert [r["five_hour_pct"] for r in rows] == ["10.0", "12.0"]
    assert rows[0]["fetched_at"] == "2026-12-14T00:10:00+00:00"
    assert rows[0]["five_hour_resets_at"] == "2026-12-14T05:00:00+00:00"
    assert "raw" not in rows[0]


def test_a_missing_database_says_how_it_gets_made(tmp_path: Path) -> None:
    code, _, err = _run(tmp_path / "missing.db", "windows")
    assert code == 1
    assert "creates it on its first usage fetch" in err


def test_a_newer_schema_is_refused(db: Path) -> None:
    """Columns may have moved in a newer schema. Reading them by version 1's names would report wrong numbers."""
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA user_version = 2")
    code, _, err = _run(db, "windows")
    assert code == 1
    assert "schema version 2" in err


def test_an_unreadable_time_is_an_error(db: Path) -> None:
    code, _, err = _run(db, "at", "yesterday")
    assert code == 1
    assert "ISO 8601" in err


# --- daily ---

BEDROCK_ARN = "arn:aws:bedrock:us-east-1:123456789012:application-inference-profile/abc123def456"
AWS_ACCOUNT = "123456789012"
DAY = 86400


@pytest.fixture
def utc(monkeypatch: pytest.MonkeyPatch) -> None:
    """Days are local days. Pinning the zone makes them UTC days, so expected dates can be written by hand."""
    import time

    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def bedrock_db(tmp_path: Path) -> Path:
    """A Bedrock history the statusline created, emptied of its first fetch's rows."""
    home = tmp_path / "bedrock-home"
    bin_dir = home / "bin"
    bin_dir.mkdir(parents=True)
    (home / "tmp").mkdir()
    cloudwatch = home / "cloudwatch.json"
    cloudwatch.write_text(json.dumps({"MetricDataResults": [
        {"Id": "m0_in", "Timestamps": ["2026-12-14T00:00:00+00:00"], "Values": [1.0]}]}))
    aws = bin_dir / "aws"
    aws.write_text(
        "#!/bin/bash\n"
        'case "$*" in\n'
        f"    *get-caller-identity*) echo {AWS_ACCOUNT} ;;\n"
        '    *modelArn*) echo "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-opus-5-5" ;;\n'
        f'    *get-metric-data*) cat "{cloudwatch}" ;;\n'
        "    *) exit 1 ;;\n"
        "esac\n"
    )
    aws.chmod(aws.stat().st_mode | stat.S_IXUSR)

    subprocess.run(
        ["bash", str(STATUSLINE)],
        input=json.dumps({"model": {"id": BEDROCK_ARN}, "workspace": {"current_dir": str(home)}}),
        capture_output=True,
        text=True,
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(home), "TMPDIR": str(home / "tmp"),
             "AWS_REGION": "us-east-1", "TZ": "UTC"},
        timeout=30,
        check=True,
    )

    path = home / ".local/state/coding_agent_standards/statusline/bedrock-history.db"
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM hours")
    return path


def _hour(path: Path, hour: int, tokens: tuple[int, int, int, int], prices: tuple | None = (4.0, 20.0, 0.2, 5.0),
          model: str = "abc123def456", floor: bool = False, account: str = AWS_ACCOUNT,
          arn_account: str | None = AWS_ACCOUNT) -> None:
    prices = prices or (None, None, None, None)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO hours (aws_account, region, model_id, hour_start, foundation_model, arn_account, "
            "input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, input_price, output_price, "
            "cache_read_price, cache_write_price, price_is_floor, recorded_at) "
            "VALUES (?, 'us-east-1', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
            (account, model, hour, f"fm-{model}", arn_account, *tokens, *prices, int(floor)),
        )


def _sample(path: Path, fetched_at: int, five: float | None, seven: float | None, used: float | None,
            account: str | None = ACCOUNT_A) -> None:
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO samples (fetched_at, account_uuid, five_hour_pct, seven_day_pct, extra_used, extra_currency) "
            "VALUES (?, ?, ?, ?, ?, 'USD')",
            (fetched_at, account, five, seven, used),
        )


def _daily(quota: Path, bedrock: Path, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    import contextlib

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = quota_history.main(["--db", str(quota), "--bedrock-db", str(bedrock), "daily", *args])
    return code, out.getvalue(), err.getvalue()


def _daily_json(quota: Path, bedrock: Path, *args: str) -> list[dict]:
    code, out, err = _daily(quota, bedrock, *args, "--json")
    assert code == 0, err
    return json.loads(out)


def _brief(row: dict) -> tuple:
    return (row["date"], row["type"], row["account"], row["spend"], row["spend_partial"])


def test_daily_shows_both_kinds_of_account_in_one_table(db: Path, bedrock_db: Path, utc: None) -> None:
    """The one place both kinds of spend meet. A day credited to the wrong date or kind, or a cost priced off the
    wrong column, misstates what was spent.

    Subscription: credits are cumulative minor units. Day 1 goes 1000 -> 1500, so it spends $5.00, marked partial
    because spend before the first sample is unknown. Day 2 drops to 200, a monthly reset, so it spends $2.00.

    Bedrock is priced at $4 / $20 / $0.20 / $5 per Mtok. Day 1 is 1M input and 100K output, for $6.00. Day 2 is 1M
    cache reads and 200K cache writes, for $1.20."""
    _sample(db, T0 + 600, 10.0, 40.0, 1000.0)
    _sample(db, T0 + 3600, 35.0, 42.0, 1500.0)
    _sample(db, T0 + DAY + 60, 5.0, 44.5, 200.0)
    _hour(bedrock_db, T0, (1_000_000, 0, 0, 0))
    _hour(bedrock_db, T0 + 3600, (0, 100_000, 0, 0))
    _hour(bedrock_db, T0 + DAY, (0, 0, 1_000_000, 200_000))

    rows = _daily_json(db, bedrock_db)

    assert [_brief(r) for r in rows] == [
        ("2026-12-14", "subscription", ACCOUNT_A, 5.0, True),
        ("2026-12-14", "bedrock", AWS_ACCOUNT, 6.0, False),
        ("2026-12-15", "subscription", ACCOUNT_A, 2.0, False),
        ("2026-12-15", "bedrock", AWS_ACCOUNT, 1.2, False),
    ]
    assert (rows[0]["five_hour_peak_pct"], rows[0]["seven_day_peak_pct"], rows[0]["samples"]) == (35.0, 42.0, 2)
    assert rows[0]["input_tokens"] is None
    assert (rows[1]["input_tokens"], rows[1]["output_tokens"], rows[1]["five_hour_peak_pct"]) == (1_000_000, 100_000,
                                                                                                    None)

    code, out, _ = _daily(db, bedrock_db)
    assert code == 0
    lines = out.splitlines()
    assert lines[0].split() == ["date", "type", "account", "spend", "input", "output", "cache_read", "cache_write",
                                "5h_peak%", "7d_peak%", "note"]
    assert "5.00+ USD" in lines[1] and "subscription" in lines[1]
    assert "6.00 USD" in lines[2] and "1,000,000" in lines[2]


def test_daily_keeps_accounts_apart(db: Path, bedrock_db: Path, utc: None) -> None:
    """A spend that mixed two accounts' cumulative credits would subtract one account's total from the other's."""
    _sample(db, T0, None, None, 1000.0, account=ACCOUNT_A)
    _sample(db, T0 + 60, None, None, 9000.0, account=ACCOUNT_B)
    _sample(db, T0 + 120, None, None, 1100.0, account=ACCOUNT_A)
    _hour(bedrock_db, T0, (1_000_000, 0, 0, 0), account="999999999999")

    rows = _daily_json(db, bedrock_db)
    assert sorted((r["account"], r["spend"]) for r in rows) == [("999999999999", 4.0), (ACCOUNT_A, 1.0),
                                                                  (ACCOUNT_B, 0.0)]
    assert [r["account"] for r in _daily_json(db, bedrock_db, "--account", ACCOUNT_B)] == [ACCOUNT_B]


def test_daily_by_model_splits_bedrock_days(db: Path, bedrock_db: Path, utc: None) -> None:
    _hour(bedrock_db, T0, (1_000_000, 0, 0, 0), model="one")
    _hour(bedrock_db, T0, (2_000_000, 0, 0, 0), model="two")

    assert [r["input_tokens"] for r in _daily_json(db, bedrock_db, "--type", "bedrock")] == [3_000_000]
    rows = _daily_json(db, bedrock_db, "--type", "bedrock", "--by-model")
    assert [(r["model_id"], r["foundation_model"], r["spend"]) for r in rows] == [("one", "fm-one", 4.0),
                                                                                  ("two", "fm-two", 8.0)]


def test_daily_marks_a_cost_that_is_only_a_lower_bound(db: Path, bedrock_db: Path, utc: None) -> None:
    """An unpriced model's tokens, or a price that is only the cheapest tier, make the day's cost a floor. Showing
    it as exact would understate the spend."""
    _hour(bedrock_db, T0, (1_000_000, 0, 0, 0))
    _hour(bedrock_db, T0, (5, 0, 0, 0), model="unpriced", prices=None)
    _hour(bedrock_db, T0 + DAY, (1_000_000, 0, 0, 0), floor=True)
    _hour(bedrock_db, T0 + 2 * DAY, (5, 0, 0, 0), model="unpriced", prices=None)

    rows = _daily_json(db, bedrock_db, "--type", "bedrock")
    assert [(r["spend"], r["spend_partial"]) for r in rows] == [(4.0, True), (4.0, True), (None, True)]


def test_daily_skips_a_missing_database_unless_asked_for_it(db: Path, tmp_path: Path, utc: None) -> None:
    """A machine that never ran a Bedrock session has no Bedrock history. That must not hide its subscription."""
    _sample(db, T0, 1.0, 2.0, None)
    missing = tmp_path / "missing.db"

    assert [r["type"] for r in _daily_json(db, missing)] == ["subscription"]

    code, _, err = _daily(db, missing, "--type", "bedrock")
    assert code == 1
    assert "no Bedrock history" in err

    code, _, err = _daily(missing, tmp_path / "also-missing.db")
    assert code == 1
    assert "no usage history" in err


def test_daily_refuses_a_newer_bedrock_schema(db: Path, bedrock_db: Path) -> None:
    """Skipping it would leave the Bedrock account out of every total without saying so."""
    with sqlite3.connect(bedrock_db) as conn:
        conn.execute("PRAGMA user_version = 2")
    code, _, err = _daily(db, bedrock_db)
    assert code == 1
    assert "schema version 2" in err


def test_daily_notes_hours_whose_arn_named_another_account(db: Path, bedrock_db: Path, utc: None) -> None:
    """Those hours came from the caller's CloudWatch, which may not hold the session's usage. A day that mixes them
    with matched hours must still say so, or its total reads as trustworthy. An ARN with no account is no mismatch."""
    _hour(bedrock_db, T0, (1_000_000, 0, 0, 0), model="mine")
    _hour(bedrock_db, T0, (1_000_000, 0, 0, 0), model="theirs", arn_account="210987654321")
    _hour(bedrock_db, T0 + DAY, (1_000_000, 0, 0, 0), model="bare", arn_account=None)

    rows = _daily_json(db, bedrock_db, "--type", "bedrock")
    assert [(r["date"], r["arn_accounts"]) for r in rows] == [("2026-12-14", ["210987654321"]), ("2026-12-15", [])]
    assert [r["arn_accounts"] for r in _daily_json(db, bedrock_db, "--type", "bedrock", "--by-model")] == [
        [], ["210987654321"], []
    ]

    code, out, _ = _daily(db, bedrock_db, "--type", "bedrock")
    assert code == 0
    lines = out.splitlines()
    assert lines[1].endswith("arn account 210987654321")
    assert "arn account" not in lines[2]
