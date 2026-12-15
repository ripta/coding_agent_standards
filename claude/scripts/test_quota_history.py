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
