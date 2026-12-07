"""Tests for the usage segments of statusline.sh.

Each test runs the real script with a private TMPDIR, so its caches start empty. `curl` and `security` are
stubs on PATH. No test reaches the network or the keychain.

The tests cover where the quota comes from and which windows it shows. They cannot prove the shape the live
usage endpoint returns. That shape is undocumented, so the fixtures copy what an Ultra account sends.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("statusline.sh")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
DATETIME = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}")

# An Ultra account has no five-hour window, so the endpoint sends it as null.
ULTRA_USAGE = {
    "five_hour": None,
    "seven_day": {"utilization": 42.0, "resets_at": "2026-12-10T08:00:00+00:00"},
    "extra_usage": {"is_enabled": False},
}

# Max accounts, and Ultra accounts that still have a five-hour quota, send both windows.
TWO_WINDOW_USAGE = {
    "five_hour": {"utilization": 17.0, "resets_at": "2026-12-07T05:00:00+00:00"},
    "seven_day": {"utilization": 33.0, "resets_at": "2026-12-10T08:00:00+00:00"},
    "extra_usage": {"is_enabled": False},
}


def _stub(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


@pytest.fixture
def env(tmp_path: Path) -> dict:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "tmp").mkdir()

    _stub(bin_dir, "curl", 'cat "$FAKE_USAGE_FILE" 2>/dev/null\n')
    _stub(bin_dir, "security", "exit 1\n")

    return {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "TMPDIR": str(tmp_path / "tmp"),
        "CLAUDE_CODE_OAUTH_TOKEN": "test-token",
        "FAKE_USAGE_FILE": str(tmp_path / "usage.json"),
        "TZ": "UTC",
    }


def _write_cache(env: dict, usage: dict) -> None:
    cache_dir = Path(env["TMPDIR"]) / "claude"
    cache_dir.mkdir(exist_ok=True)
    (cache_dir / "statusline-usage-cache.json").write_text(json.dumps(usage))
    (cache_dir / "statusline-usage-attempt").touch()


def _raw_usage_tail(env: dict, rate_limits: dict | None = None, args: tuple[str, ...] = ()) -> str:
    """Run the script and return its output after the clock, which is only the usage segments, colors kept."""
    payload = {
        "model": {"id": "claude-opus-5-5", "display_name": "Opus"},
        "workspace": {"current_dir": env["HOME"]},
    }
    if rate_limits is not None:
        payload["rate_limits"] = rate_limits

    result = subprocess.run(
        ["bash", str(SCRIPT), *args],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=True,
    )

    match = DATETIME.search(result.stdout)
    assert match, result.stdout
    return result.stdout[match.end():]


def _usage_tail(env: dict, rate_limits: dict | None = None, args: tuple[str, ...] = ()) -> str:
    """The usage segments as plain text."""
    return ANSI.sub("", _raw_usage_tail(env, rate_limits, args))


def _percents(tail: str) -> list[str]:
    return re.findall(r"(\d+)%", tail)


def test_fetch_caches_a_response_with_no_five_hour_window(env: dict) -> None:
    """An Ultra response has five_hour null. Dropping it left the statusline frozen on the last cached quota."""
    Path(env["FAKE_USAGE_FILE"]).write_text(json.dumps(ULTRA_USAGE))

    tail = _usage_tail(env)

    cache = Path(env["TMPDIR"]) / "claude" / "statusline-usage-cache.json"
    assert cache.exists()
    assert _percents(tail) == ["42"]


def test_fetch_rejects_an_error_body(env: dict) -> None:
    """An error body must not replace the cache, or the quota segments vanish until the next good fetch."""
    Path(env["FAKE_USAGE_FILE"]).write_text(json.dumps({"error": {"type": "rate_limit_error"}}))

    _usage_tail(env)

    assert not (Path(env["TMPDIR"]) / "claude" / "statusline-usage-cache.json").exists()


def test_cached_quota_hides_a_missing_five_hour_window(env: dict) -> None:
    """A null window must be left out, not drawn as 0% with no reset time."""
    _write_cache(env, ULTRA_USAGE)

    assert _percents(_usage_tail(env)) == ["42"]


def test_cached_quota_shows_both_windows(env: dict) -> None:
    _write_cache(env, TWO_WINDOW_USAGE)

    assert _percents(_usage_tail(env)) == ["17", "33"]


def test_stdin_rate_limits_win_over_the_cache(env: dict) -> None:
    """Claude Code's own numbers are fresher than a cache up to 120s old."""
    _write_cache(env, TWO_WINDOW_USAGE)
    reset = int(time.time()) + 3 * 86400

    tail = _usage_tail(env, {"seven_day": {"used_percentage": 64.4, "resets_at": reset}})

    assert _percents(tail) == ["64"]


def test_stdin_rate_limits_show_both_windows_in_order(env: dict) -> None:
    _write_cache(env, ULTRA_USAGE)
    now = int(time.time())

    tail = _usage_tail(
        env,
        {
            "seven_day": {"used_percentage": 50, "resets_at": now + 86400},
            "five_hour": {"used_percentage": 9.6, "resets_at": now + 3600},
        },
    )

    assert _percents(tail) == ["10", "50"]


def test_empty_stdin_rate_limits_fall_back_to_the_cache(env: dict) -> None:
    """Before the first API response Claude Code may send no windows. The cached quota is better than nothing."""
    _write_cache(env, TWO_WINDOW_USAGE)

    assert _percents(_usage_tail(env, {})) == ["17", "33"]


def _windows(tail: str) -> list[tuple[str, str]]:
    """Each quota window as (percent, reset text). The reset text is empty when the window has none."""
    return re.findall(r"(\d+)% ?([a-z]{3}-\d{2}|\d{2}:\d{2})?", tail)


def _reset_text(epoch: int, style: str) -> str:
    moment = datetime.fromtimestamp(epoch, tz=timezone.utc)
    return moment.strftime("%H:%M") if style == "time" else moment.strftime("%b-%d").lower()


def test_cached_resets_show_a_time_and_a_date(env: dict) -> None:
    """The cache gives ISO 8601. The five-hour reset reads as a clock time, the weekly one as a date."""
    _write_cache(env, TWO_WINDOW_USAGE)

    assert _windows(_usage_tail(env)) == [("17", "05:00"), ("33", "dec-10")]


def test_stdin_resets_read_as_epoch_seconds(env: dict) -> None:
    """stdin gives epoch seconds. Parsing them as ISO 8601 would drop the reset text."""
    _write_cache(env, ULTRA_USAGE)
    five_reset = 1_796_000_000
    seven_reset = 1_796_400_000

    tail = _usage_tail(
        env,
        {
            "five_hour": {"used_percentage": 5, "resets_at": five_reset},
            "seven_day": {"used_percentage": 6, "resets_at": seven_reset},
        },
    )

    assert _windows(tail) == [
        ("5", _reset_text(five_reset, "time")),
        ("6", _reset_text(seven_reset, "date")),
    ]


def _with_extra_usage(usage: dict, seven_day_pct: float) -> dict:
    usage = json.loads(json.dumps(usage))
    usage["seven_day"]["utilization"] = seven_day_pct
    usage["extra_usage"] = {"is_enabled": True, "used_credits": 1234, "utilization": 25, "monthly_limit": 5000}
    return usage


def test_extra_usage_shows_near_a_limit(env: dict) -> None:
    """Credits are in cents. The segment appears once a window reaches 90%."""
    _write_cache(env, _with_extra_usage(ULTRA_USAGE, 90))

    assert "$12.34/$50.00" in _usage_tail(env)


def test_extra_usage_hides_below_the_threshold(env: dict) -> None:
    _write_cache(env, _with_extra_usage(ULTRA_USAGE, 89))

    assert "$" not in _usage_tail(env)


def test_extra_usage_threshold_reads_the_stdin_windows(env: dict) -> None:
    """With stdin windows shown, the threshold must follow them, not the older cached percentages."""
    _write_cache(env, _with_extra_usage(ULTRA_USAGE, 10))

    tail = _usage_tail(env, {"seven_day": {"used_percentage": 92, "resets_at": int(time.time()) + 86400}})

    assert "$12.34/$50.00" in tail


# The usage endpoint lists model-scoped weekly limits under `limits`. The field is undocumented, so this copies the
# shape an Ultra account received, with synthetic values.
def _with_fable_limit(usage: dict, resets_at: str, percent: float = 40.0, active: bool = True) -> dict:
    usage = json.loads(json.dumps(usage))
    usage["limits"] = [
        {"kind": "weekly_all", "group": "weekly", "percent": 42, "resets_at": usage["seven_day"]["resets_at"]},
        {
            "kind": "weekly_scoped",
            "group": "weekly",
            "percent": round(percent),
            "percent_precise": percent,
            "resets_at": resets_at,
            "scope": {"model": {"id": None, "display_name": "Fable"}, "surface": None},
            "is_active": active,
        },
    ]
    return usage


def test_scoped_limit_hides_a_reset_within_a_minute_of_the_weekly_one(env: dict) -> None:
    """The weekly and Fable resets differ by a fraction of a second. Drawing both dates wastes width."""
    _write_cache(env, _with_fable_limit(ULTRA_USAGE, "2026-12-10T08:00:59+00:00"))

    tail = _usage_tail(env)

    assert _windows(tail) == [("42", "dec-10"), ("40", "")]
    assert re.search(r"fable \S+ 40%", tail)


def test_scoped_limit_shows_a_reset_that_differs_from_the_weekly_one(env: dict) -> None:
    _write_cache(env, _with_fable_limit(ULTRA_USAGE, "2026-12-10T08:01:01+00:00"))

    assert _windows(_usage_tail(env)) == [("42", "dec-10"), ("40", "dec-10")]


def test_scoped_limit_reset_is_compared_with_the_stdin_weekly_reset(env: dict) -> None:
    """With stdin windows shown, the weekly reset to compare against is the stdin one, in epoch seconds."""
    _write_cache(env, _with_fable_limit(ULTRA_USAGE, "2026-12-12T00:00:00+00:00"))
    stdin_reset = int(datetime(2026, 12, 12, 0, 0, 30, tzinfo=timezone.utc).timestamp())

    tail = _usage_tail(env, {"seven_day": {"used_percentage": 50, "resets_at": stdin_reset}})

    assert _windows(tail) == [("50", "dec-12"), ("40", "")]


def test_scoped_limit_shows_its_reset_with_no_weekly_window(env: dict) -> None:
    usage = _with_fable_limit(ULTRA_USAGE, "2026-12-10T08:00:00+00:00")
    usage["seven_day"] = None
    _write_cache(env, usage)

    assert _windows(_usage_tail(env)) == [("40", "dec-10")]


def test_inactive_scoped_limit_is_drawn_dim(env: dict) -> None:
    """is_active is undocumented. An inactive limit still shows, dimmed, so nothing is hidden by a guess."""
    _write_cache(env, _with_fable_limit(ULTRA_USAGE, "2026-12-10T08:00:00+00:00", percent=97, active=False))

    raw = _raw_usage_tail(env)

    fable = raw[raw.index("fable"):]
    assert "\x1b[2m97%" in fable
    assert "\x1b[31m" not in fable


def test_active_scoped_limit_uses_the_severity_color(env: dict) -> None:
    _write_cache(env, _with_fable_limit(ULTRA_USAGE, "2026-12-10T08:00:00+00:00", percent=97))

    raw = _raw_usage_tail(env)

    assert "\x1b[31m97%" in raw[raw.index("fable"):]


def test_no_scoped_limits_flag_hides_the_segment(env: dict) -> None:
    _write_cache(env, _with_fable_limit(ULTRA_USAGE, "2026-12-10T08:00:00+00:00"))

    tail = _usage_tail(env, args=("--no-scoped-limits",))

    assert "fable" not in tail
    assert _percents(tail) == ["42"]


@pytest.mark.parametrize(
    "limits",
    [
        "not a list",
        [None, 3, "x"],
        [{"kind": "weekly_scoped"}],
        [{"kind": "weekly_scoped", "percent": 10, "scope": {"model": {"display_name": None}}}],
        [{"kind": "weekly_scoped", "percent": "ten", "scope": {"model": {"display_name": "Fable"}}}],
    ],
)
def test_malformed_scoped_limits_are_skipped(env: dict, limits: object) -> None:
    """The field is undocumented. A shape change must drop the segment, never the rest of the line."""
    usage = json.loads(json.dumps(ULTRA_USAGE))
    usage["limits"] = limits
    _write_cache(env, usage)

    tail = _usage_tail(env)

    assert _windows(tail) == [("42", "dec-10")]
    assert "fable" not in tail.lower()


def test_a_window_with_no_reset_shows_none(env: dict) -> None:
    """GNU date reads `date -d ""` as today's midnight. The stub does the same on macOS, so a missing reset would
    show a made-up time if the script passed it on."""
    bin_dir = Path(env["PATH"].split(":", 1)[0])
    _stub(bin_dir, "date", 'if [ "$1" = "-d" ] && [ -z "$2" ]; then echo 1700000000; exit 0; fi\nexec /bin/date "$@"\n')
    usage = json.loads(json.dumps(TWO_WINDOW_USAGE))
    usage["five_hour"]["resets_at"] = None
    _write_cache(env, usage)

    assert _windows(_usage_tail(env)) == [("17", ""), ("33", "dec-10")]
