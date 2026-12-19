"""Tests for statusline.sh: its usage segments, and how the line fits the terminal width.

Each test runs the real script with a private TMPDIR, so its caches start empty. `curl` and `security` are
stubs on PATH. No test reaches the network or the keychain. The fixture leaves COLUMNS unset, so every line is
printed in full unless a test sets a width.

The usage tests cover where the quota comes from and which windows it shows. They cannot prove the shape the live
usage endpoint returns. That shape is undocumented, so the fixtures copy what an Ultra account sends.

The width tests cannot prove where Claude Code cuts the line. The margin the script keeps was read off one
screenshot.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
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


# --- Fitting the line to the terminal ---

# The margin statusline.sh keeps between COLUMNS and its line.
MARGIN = 6


def _fit_line(
    env: dict, columns: str | None, extra_env: dict | None = None, rate_limits: dict | None = None
) -> str:
    """Run the script on a fixed session, at a terminal width, and return the line as plain text.

    The session has every fixed segment but git, which is covered by its own cache. Both quota windows come from
    stdin, with fixed resets.
    """
    project = Path(env["HOME"]) / "proj"
    project.mkdir(exist_ok=True)
    payload = {
        "model": {"id": "claude-opus-5-5", "display_name": "Opus"},
        "workspace": {"current_dir": str(project)},
        "context_window": {"used_percentage": 86, "context_window_size": 200000, "current_usage": {}},
        "prompt_cache": {"warm": True, "expires_at": int(time.time()) + 3590, "ttl": "1h", "hit_ratio": 0.99},
        "rate_limits": rate_limits
        or {
            "five_hour": {"used_percentage": 24, "resets_at": 1_796_000_000},
            "seven_day": {"used_percentage": 33, "resets_at": 1_796_400_000},
        },
    }

    run_env = {**env, "AWS_PROFILE": "prod-core", **(extra_env or {})}
    if columns is not None:
        run_env["COLUMNS"] = columns

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=run_env,
        timeout=30,
        check=True,
    )
    return ANSI.sub("", result.stdout)


FIVE_HOUR = _reset_text(1_796_000_000, "time")
WEEKLY = _reset_text(1_796_400_000, "date")

# The full line, with the clock as a pattern. Its plain width is 114 columns: 93 of segments and seven separators of
# three. With every segment in its short form it is 70.
FULL = re.compile(
    rf"Opus │ proj │ prod-core │ ████░ 86% │ ● 59m / 1h • 99% hit │ \d{{4}}-\d{{2}}-\d{{2}} \d{{2}}:\d{{2}} │ "
    rf"█░░░░ 24% {FIVE_HOUR} │ █░░░░ 33% {WEEKLY}"
)
CLOCK = r"\d{2}:\d{2}"


def _fit_at(env: dict, budget: int, extra_env: dict | None = None, rate_limits: dict | None = None) -> str:
    return _fit_line(env, str(budget + MARGIN), extra_env, rate_limits)


@pytest.mark.parametrize("columns", [None, "", "0", "abc", "1000"])
def test_an_unknown_or_ample_width_prints_every_segment_in_full(env: dict, columns: str | None) -> None:
    """Without a usable width the script cannot fit anything. It must print the line it printed before fitting
    existed, and leave the cut to Claude Code."""
    assert FULL.fullmatch(_fit_line(env, columns))


def test_a_line_that_fits_exactly_is_left_whole(env: dict) -> None:
    assert FULL.fullmatch(_fit_at(env, 114))


def test_the_lowest_priority_shortens_first(env: dict) -> None:
    """One column short, the clock gives up its date. Nothing else changes."""
    line = _fit_at(env, 113)

    assert re.fullmatch(
        rf"Opus │ proj │ prod-core │ ████░ 86% │ ● 59m / 1h • 99% hit │ {CLOCK} │ "
        rf"█░░░░ 24% {FIVE_HOUR} │ █░░░░ 33% {WEEKLY}",
        line,
    )


def test_every_short_form_is_tried_before_anything_hides(env: dict) -> None:
    line = _fit_at(env, 70)

    assert re.fullmatch(rf"Opus │ proj │ prod-core │ 86% │ ● 59m │ {CLOCK} │ 24% {FIVE_HOUR} │ 33% {WEEKLY}", line)


@pytest.mark.parametrize(
    ("budget", "expected"),
    [
        # The clock, then the cache, then the directory, then the weekly window.
        (62, f"Opus │ proj │ prod-core │ 86% │ ● 59m │ 24% {FIVE_HOUR} │ 33% {WEEKLY}"),
        (54, f"Opus │ proj │ prod-core │ 86% │ 24% {FIVE_HOUR} │ 33% {WEEKLY}"),
        (47, f"Opus │ prod-core │ 86% │ 24% {FIVE_HOUR} │ 33% {WEEKLY}"),
        (34, f"Opus │ prod-core │ 86% │ 24% {FIVE_HOUR}"),
        # Then the five-hour window, the AWS profile, and the context. The model stays.
        (22, "Opus │ prod-core │ 86%"),
        (10, "Opus │ 86%"),
        (4, "Opus"),
        (-3, "Opus"),
    ],
)
def test_segments_hide_from_the_lowest_priority_in_order(env: dict, budget: int, expected: str) -> None:
    assert _fit_at(env, budget) == expected


@pytest.mark.parametrize(
    ("budget", "expected"),
    [
        # Hiding the clock frees 8 columns. The context bar, the highest priority in short form, grows back into 6.
        (69, f"Opus │ proj │ prod-core │ ████░ 86% │ ● 59m │ 24% {FIVE_HOUR} │ 33% {WEEKLY}"),
        # Hiding the weekly window frees 13. Both bars grow back into 12.
        (46, f"Opus │ prod-core │ ████░ 86% │ █░░░░ 24% {FIVE_HOUR}"),
    ],
)
def test_spare_room_grows_short_forms_from_the_highest_priority(env: dict, budget: int, expected: str) -> None:
    assert _fit_at(env, budget) == expected


def test_no_segment_shows_while_a_higher_one_is_hidden(env: dict) -> None:
    """The weekly window hides at this width, leaving 12 spare columns. The directory would fit in 7 of them, but it
    ranks below the weekly window, so it stays hidden."""
    assert "proj" not in _fit_at(env, 46)


def test_an_absent_segment_frees_its_room(env: dict) -> None:
    """With no AWS profile, the weekly window that hid at this width fits again."""
    assert _fit_at(env, 46, {"AWS_PROFILE": ""}) == f"Opus │ proj │ 86% │ 24% {FIVE_HOUR} │ 33% {WEEKLY}"


def test_the_weekly_window_takes_the_room_of_a_missing_five_hour_one(env: dict) -> None:
    """Bedrock and some Ultra plans have no five-hour window. The weekly window then takes its place in the line
    that fits only one quota. Its short form is one column wider, so this line is 35 columns."""
    weekly_only = {"seven_day": {"used_percentage": 33, "resets_at": 1_796_400_000}}

    assert _fit_at(env, 35, rate_limits=weekly_only) == f"Opus │ prod-core │ 86% │ 33% {WEEKLY}"


@pytest.mark.parametrize("columns", range(10, 130, 3))
def test_the_line_never_exceeds_the_budget(env: dict, columns: int) -> None:
    """The bars, the bullet, and the separator are multi-byte. A count of bytes would hide segments that fit, and a
    count that missed the color codes would overflow."""
    assert len(_fit_line(env, str(columns))) <= max(columns - MARGIN, len("Opus"))


def test_the_git_segment_shortens_to_its_branch(env: dict) -> None:
    """The git segment is cached as two lines, the full form and the branch alone. A cache read that took only the
    first line would leave the segment no short form, and it would hide instead."""
    project = Path(env["HOME"]) / "proj"
    project.mkdir()
    git = ["git", "-C", str(project), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q", "-b", "topic"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    (project / "f").write_text("x")
    subprocess.run([*git, "add", "f"], check=True)

    assert " │ topic +1 │ " in _fit_line(env, None)

    # The second run reads the cache the first one wrote. The full line is 125 columns. The clock shortens by 11,
    # the cache by 15, and then the branch by 3, so 98 columns is one short of keeping the branch status.
    assert re.fullmatch(
        rf"Opus │ proj │ topic │ prod-core │ ████░ 86% │ ● 59m │ {CLOCK} │ █░░░░ 24% {FIVE_HOUR} │ █░░░░ 33% {WEEKLY}",
        _fit_at(env, 98),
    )


BEDROCK_ARN = "arn:aws:bedrock:us-east-1:123456789012:application-inference-profile/abc123def456"


@pytest.mark.parametrize(
    "cache_name, fresh_value",
    [
        ("bedrock-profile-abc123def456.txt", "New Profile"),
        ("bedrock-model-abc123def456.txt", "anthropic.claude-new-model"),
    ],
)
def test_bedrock_name_caches_are_replaced_not_rewritten(env: dict, cache_name: str, fresh_value: str) -> None:
    """Another session may read a Bedrock name cache while this one refreshes it. Writing the file in place
    truncates it first, and the truncation makes its mtime fresh, so that reader takes an empty name as a cache
    hit. A refresh must instead rename a finished file over the cache.

    A second hard link to the stale cache tells the two apart without racing: a rename leaves the link holding the
    old name, and an in-place write changes it. The test cannot prove the reader's timing, only how the file is
    replaced."""
    _stub(
        Path(env["PATH"].split(":")[0]),
        "aws",
        'case "$*" in\n'
        '    *inferenceProfileName*) echo "New Profile" ;;\n'
        '    *modelArn*) echo "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-new-model" ;;\n'
        "    *) exit 1 ;;\n"
        "esac\n",
    )

    cache_dir = Path(env["TMPDIR"]) / "claude"
    cache_dir.mkdir()
    cache = cache_dir / cache_name
    cache.write_text("old value\n")
    stale = time.time() - 7200
    os.utime(cache, (stale, stale))
    link = cache_dir / "link-to-stale-cache"
    os.link(cache, link)

    subprocess.run(
        ["bash", str(SCRIPT)],
        input=json.dumps({"model": {"id": BEDROCK_ARN}, "workspace": {"current_dir": env["HOME"]}}),
        capture_output=True,
        text=True,
        env={**env, "AWS_REGION": "us-east-1"},
        timeout=30,
        check=True,
    )

    assert cache.read_text() == f"{fresh_value}\n"
    assert link.read_text() == "old value\n"


def _run_plain(env: dict, timeout: float = 30) -> subprocess.CompletedProcess:
    payload = {"model": {"id": "claude-opus-5-5", "display_name": "Opus"}, "workspace": {"current_dir": env["HOME"]}}
    return subprocess.run(
        ["bash", str(SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
        check=True,
    )


def test_a_hung_keychain_read_is_killed(env: dict, tmp_path: Path) -> None:
    """A keychain service that stops answering hangs `security` forever. Without a cap, the first fetch never returns
    and every later fetch adds one more stuck read. The read must give up within seconds, and its process must be
    gone. This cannot prove the cap's exact length, only that it is far below the stub's hang."""
    pid_file = tmp_path / "security.pid"
    _stub(Path(env["PATH"].split(":")[0]), "security", f'echo $$ > "{pid_file}"\nexec sleep 60\n')
    run_env = {k: v for k, v in env.items() if k != "CLAUDE_CODE_OAUTH_TOKEN"}

    start = time.monotonic()
    _run_plain(run_env, timeout=20)
    assert time.monotonic() - start < 10

    pid = int(pid_file.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def _stale_usage_with_lock(env: dict, holder_pid: int, lock_age: float) -> Path:
    """A stale usage cache and attempt stamp, so the run wants a refresh, and a lock that names a holder."""
    _write_cache(env, TWO_WINDOW_USAGE)
    cache_dir = Path(env["TMPDIR"]) / "claude"
    old = time.time() - 600
    for name in ("statusline-usage-cache.json", "statusline-usage-attempt"):
        os.utime(cache_dir / name, (old, old))

    lock = cache_dir / "statusline-usage.lock"
    lock.mkdir()
    (lock / "pid").write_text(f"{holder_pid}\n")
    aged = time.time() - lock_age
    os.utime(lock, (aged, aged))
    return lock


def _lock_holder(lock: Path) -> str | None:
    try:
        return (lock / "pid").read_text().strip()
    except FileNotFoundError:
        return None


def _hold_fetches(env: dict, tmp_path: Path) -> Path:
    """Make every usage fetch wait until the returned file exists. A takeover starts a fetch, which removes its lock
    when it ends. Holding it lets a test read the new holder first."""
    release = tmp_path / "release-fetch"
    _stub(
        Path(env["PATH"].split(":")[0]),
        "curl",
        f'while [ ! -e "{release}" ]; do sleep 0.05; done\ncat "$FAKE_USAGE_FILE" 2>/dev/null\n',
    )
    return release


def _assert_taken_over(lock: Path, old_pid: int) -> None:
    holder = _lock_holder(lock)
    assert holder is not None and holder != str(old_pid)
    os.kill(int(holder), 0)


def test_a_lock_whose_holder_is_alive_is_kept(env: dict) -> None:
    """A refresh stuck past 60s is still running. Taking its lock starts a second refresh, which gets stuck the same
    way, so a hung dependency piles up one process per fetch interval. A live holder keeps its lock."""
    holder = subprocess.Popen(["sleep", "60"])
    try:
        lock = _stale_usage_with_lock(env, holder.pid, lock_age=120)
        _run_plain(env)
        assert _lock_holder(lock) == str(holder.pid)
    finally:
        holder.kill()
        holder.wait()


def test_a_lock_whose_holder_exited_is_taken_over_at_once(env: dict, tmp_path: Path) -> None:
    """A holder that died without removing its lock would otherwise block every refresh until the lock ages out."""
    release = _hold_fetches(env, tmp_path)
    dead = subprocess.Popen(["true"])
    dead.wait()
    lock = _stale_usage_with_lock(env, dead.pid, lock_age=5)
    try:
        _run_plain(env)
        _assert_taken_over(lock, dead.pid)
    finally:
        release.touch()


def test_a_lock_held_past_the_cap_is_taken_over(env: dict, tmp_path: Path) -> None:
    """The holder's PID can be reused by an unrelated long-lived process, which would keep the lock forever. A lock
    older than the cap is taken over even when its PID is alive."""
    release = _hold_fetches(env, tmp_path)
    holder = subprocess.Popen(["sleep", "60"])
    try:
        lock = _stale_usage_with_lock(env, holder.pid, lock_age=700)
        _run_plain(env)
        _assert_taken_over(lock, holder.pid)
    finally:
        release.touch()
        holder.kill()
        holder.wait()


# Synthetic account IDs. No real account appears in a fixture.
ACCOUNT_A = "aaaaaaaa-0000-4000-8000-000000000001"
ACCOUNT_B = "bbbbbbbb-0000-4000-8000-000000000002"


def _sign_in(env: dict, account: str) -> None:
    """Write the account Claude Code would record in ~/.claude.json for a signed-in session."""
    (Path(env["HOME"]) / ".claude.json").write_text(json.dumps({"oauthAccount": {"accountUuid": account}}))


def _keychain_session(env: dict) -> dict:
    """A session whose token comes from the keychain, as an interactive login's does, not from the environment."""
    _stub(
        Path(env["PATH"].split(":")[0]),
        "security",
        'echo \'{"claudeAiOauth": {"accessToken": "keychain-token"}}\'\n',
    )
    return {k: v for k, v in env.items() if k != "CLAUDE_CODE_OAUTH_TOKEN"}


def _write_account_cache(env: dict, account: str, usage: dict) -> None:
    cache_dir = Path(env["TMPDIR"]) / "claude"
    cache_dir.mkdir(exist_ok=True)
    (cache_dir / f"statusline-usage-cache-{account}.json").write_text(json.dumps(usage))
    (cache_dir / f"statusline-usage-attempt-{account}").touch()


def _five_hour(percent: float) -> dict:
    return {
        "five_hour": {"utilization": percent, "resets_at": "2026-12-07T05:00:00+00:00"},
        "seven_day": None,
        "extra_usage": {"is_enabled": False},
    }


def test_a_switched_account_draws_its_own_quota(env: dict) -> None:
    """The usage cache is shared by every session on the machine. Unkeyed, a switch to another account draws the old
    account's quota until the next fetch, up to 120s later. This cannot prove that ~/.claude.json names the account
    behind the keychain token, only that the line follows the account the file names."""
    session = _keychain_session(env)
    _write_cache(env, _five_hour(91))
    _write_account_cache(env, ACCOUNT_A, _five_hour(11))
    _write_account_cache(env, ACCOUNT_B, _five_hour(22))

    _sign_in(env, ACCOUNT_A)
    assert _percents(_usage_tail(session)) == ["11"]

    _sign_in(env, ACCOUNT_B)
    assert _percents(_usage_tail(session)) == ["22"]


def test_another_accounts_recent_attempt_does_not_block_a_fetch(env: dict) -> None:
    """With one attempt stamp for every account, the other account's fetch suppresses this one's for up to 120s, and a
    newly switched session draws no quota at all."""
    session = _keychain_session(env)
    _write_account_cache(env, ACCOUNT_A, _five_hour(11))
    Path(env["FAKE_USAGE_FILE"]).write_text(json.dumps(_five_hour(22)))
    (Path(env["TMPDIR"]) / "claude" / "statusline-usage-attempt").touch()

    _sign_in(env, ACCOUNT_B)
    assert _percents(_usage_tail(session)) == ["22"]


@pytest.mark.parametrize(
    "case",
    ["environment token", "no account in the file", "malformed account"],
)
def test_an_untrusted_account_uses_the_unkeyed_cache(env: dict, case: str) -> None:
    """A token from CLAUDE_CODE_OAUTH_TOKEN may belong to a different account than ~/.claude.json names. Borrowing the
    file's account would draw, and later record, the wrong account's quota. A malformed ID must not reach a file
    name."""
    session = env
    if case == "environment token":
        _sign_in(env, ACCOUNT_A)
    elif case == "no account in the file":
        session = _keychain_session(env)
        (Path(env["HOME"]) / ".claude.json").write_text("{}")
    else:
        session = _keychain_session(env)
        _sign_in(env, "../../escape")

    _write_cache(env, _five_hour(91))
    _write_account_cache(env, ACCOUNT_A, _five_hour(11))
    assert _percents(_usage_tail(session)) == ["91"]


DEFAULT_KEYCHAIN_ENTRY = "Claude Code-credentials"


def _keychain_entry(config_dir: str) -> str:
    """The entry Claude Code 2.1.351 asks `security` for under a custom CLAUDE_CONFIG_DIR. Observed by running it with
    a stub `security` that logged its arguments."""
    return f"{DEFAULT_KEYCHAIN_ENTRY}-{hashlib.sha256(config_dir.encode()).hexdigest()[:8]}"


def _stub_keychain(env: dict, entries: dict[str, str], missing_status: int = 44) -> None:
    """Make `security` hold one token per entry name. Any other entry exits with missing_status: 44 is what it
    returns for an entry that does not exist, and 36 for a locked keychain that cannot prompt."""
    cases = "".join(
        f"""*" -s {name} "*) echo '{json.dumps({"claudeAiOauth": {"accessToken": token}})}' ;;\n"""
        for name, token in entries.items()
    )
    _stub(
        Path(env["PATH"].split(":")[0]),
        "security",
        f'case " $* " in\n{cases}*) exit {missing_status} ;;\nesac\n',
    )


def _stub_quota_per_token(env: dict, percents: dict[str, float]) -> None:
    """Make `curl` answer each token with its own five-hour quota, and log every request."""
    cases = "".join(
        f"""*"Bearer {token} "*) echo '{json.dumps(_five_hour(percent))}' ;;\n"""
        for token, percent in percents.items()
    )
    _stub(
        Path(env["PATH"].split(":")[0]),
        "curl",
        f'echo "$*" >> "$HOME/curl.log"\ncase "$*" in\n{cases}esac\n',
    )


def _write_credentials(config_dir: Path, token: str) -> None:
    config_dir.mkdir(exist_ok=True)
    (config_dir / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": token}}))


def _without_token(env: dict) -> dict:
    return {k: v for k, v in env.items() if k != "CLAUDE_CODE_OAUTH_TOKEN"}


@pytest.mark.parametrize("status", [44, 36], ids=["no keychain entry", "locked keychain"])
def test_a_login_in_the_credentials_file_fetches_usage(env: dict, status: int) -> None:
    """Linux keeps the login only in .credentials.json, and macOS does when the keychain refuses the write. Ignoring
    the file skips every fetch silently, so no quota is drawn or recorded."""
    _stub_keychain(env, {}, missing_status=status)
    _stub_quota_per_token(env, {"file-token": 17})
    _write_credentials(Path(env["HOME"]) / ".claude", "file-token")

    assert _percents(_usage_tail(_without_token(env))) == ["17"]
    assert _query(env, "SELECT five_hour_pct FROM samples") == [(17.0,)]


def test_the_keychain_wins_over_the_credentials_file(env: dict) -> None:
    """A login that moved back into the keychain can leave an old file behind. Preferring the file would draw the old
    login's quota."""
    _stub_keychain(env, {DEFAULT_KEYCHAIN_ENTRY: "keychain-token"})
    _stub_quota_per_token(env, {"keychain-token": 11, "file-token": 17})
    _write_credentials(Path(env["HOME"]) / ".claude", "file-token")

    assert _percents(_usage_tail(_without_token(env))) == ["11"]


def test_a_hung_keychain_does_not_fall_back_to_the_file(env: dict) -> None:
    """A read that timed out says nothing about where the login is. The keychain may hold the current one, and the
    file an older account's, whose quota would be recorded under the current account. This waits out the script's
    three-second cap, since only a real hang reaches it."""
    _stub(Path(env["PATH"].split(":")[0]), "security", "exec sleep 60\n")
    _stub_quota_per_token(env, {"file-token": 17})
    _write_credentials(Path(env["HOME"]) / ".claude", "file-token")

    assert _percents(_usage_tail(_without_token(env))) == []
    assert not (Path(env["HOME"]) / "curl.log").exists()


def test_a_custom_config_dir_reads_its_own_keychain_entry(env: dict) -> None:
    """Claude Code keys the keychain entry to a custom CLAUDE_CONFIG_DIR. Reading the default entry draws another
    account's quota."""
    custom = str(Path(env["HOME"]) / "work")
    _stub_keychain(env, {DEFAULT_KEYCHAIN_ENTRY: "default-token", _keychain_entry(custom): "work-token"})
    _stub_quota_per_token(env, {"default-token": 11, "work-token": 22})

    assert _percents(_usage_tail({**_without_token(env), "CLAUDE_CONFIG_DIR": custom})) == ["22"]


@pytest.mark.skipif(sys.platform != "darwin", reason="the keychain, and iconv's UTF-8-MAC, exist only on macOS")
def test_an_accented_config_dir_is_composed_before_it_is_hashed(env: dict) -> None:
    """Claude Code hashes the NFC form of the path. Hashing a decomposed path as typed names an entry that does not
    exist."""
    composed = str(Path(env["HOME"]) / "caf\u00e9")
    decomposed = str(Path(env["HOME"]) / "cafe\u0301")
    _stub_keychain(env, {_keychain_entry(composed): "work-token"})
    _stub_quota_per_token(env, {"work-token": 22})

    for config_dir in (composed, decomposed):
        assert _percents(_usage_tail({**_without_token(env), "CLAUDE_CONFIG_DIR": config_dir})) == ["22"]


def test_a_custom_config_dir_falls_back_to_its_own_file(env: dict) -> None:
    custom = Path(env["HOME"]) / "work"
    _stub_keychain(env, {DEFAULT_KEYCHAIN_ENTRY: "default-token"})
    _stub_quota_per_token(env, {"default-token": 11, "default-file-token": 12, "work-file-token": 22})
    _write_credentials(Path(env["HOME"]) / ".claude", "default-file-token")
    _write_credentials(custom, "work-file-token")

    assert _percents(_usage_tail({**_without_token(env), "CLAUDE_CONFIG_DIR": str(custom)})) == ["22"]


def test_a_custom_config_dir_with_no_login_borrows_nothing(env: dict) -> None:
    """Every source here belongs to the default directory: its keychain entry, its file, its account's cache, and the
    unkeyed cache. Drawing any of them shows another account's quota."""
    _stub_keychain(env, {DEFAULT_KEYCHAIN_ENTRY: "default-token"})
    _stub_quota_per_token(env, {"default-token": 11, "default-file-token": 12})
    _write_credentials(Path(env["HOME"]) / ".claude", "default-file-token")
    _sign_in(env, ACCOUNT_A)
    _write_account_cache(env, ACCOUNT_A, _five_hour(13))
    _write_cache(env, _five_hour(14))

    session = {**_without_token(env), "CLAUDE_CONFIG_DIR": str(Path(env["HOME"]) / "work")}
    assert _percents(_usage_tail(session)) == []
    assert not (Path(env["HOME"]) / "curl.log").exists()


def test_custom_config_dirs_do_not_share_a_cache(env: dict) -> None:
    """Two directories are usually two accounts. With one cache between them, the second session draws the first one's
    quota, and the first one's attempt stamp holds off its fetch."""
    _stub_quota_per_token(env, {"work-token": 22, "home-token": 33})
    work = {**env, "CLAUDE_CONFIG_DIR": str(Path(env["HOME"]) / "work"), "CLAUDE_CODE_OAUTH_TOKEN": "work-token"}
    home = {**env, "CLAUDE_CONFIG_DIR": str(Path(env["HOME"]) / "home"), "CLAUDE_CODE_OAUTH_TOKEN": "home-token"}

    assert _percents(_usage_tail(work)) == ["22"]
    assert _percents(_usage_tail(home)) == ["33"]
    assert _percents(_usage_tail(work)) == ["22"]


ORG_A = "cccccccc-0000-4000-8000-000000000003"

# The fields a history row extracts, with the shapes the live endpoint sends. The values are synthetic.
HISTORY_USAGE = {
    "five_hour": {"utilization": 16.0, "utilization_precise": 15.1, "resets_at": "2026-12-14T23:39:59.979473+00:00"},
    "seven_day": None,
    "extra_usage": {"is_enabled": True, "monthly_limit": 20000, "used_credits": 3360.0, "currency": "USD"},
    "limits": [
        {
            "kind": "session",
            "percent": 16,
            "percent_precise": 15.1,
            "resets_at": "2026-12-14T23:39:59.979473+00:00",
            "scope": None,
            "is_active": True,
        },
        {
            "kind": "weekly_scoped",
            "percent": 5,
            "percent_precise": 4.1,
            "resets_at": "2026-12-19T07:59:59.979661+00:00",
            "scope": {"model": {"id": None, "display_name": "Fable"}, "surface": None},
            "is_active": False,
        },
    ],
    "pace": None,
}


def _epoch(iso: str) -> int:
    return int(datetime.fromisoformat(iso).timestamp())


def _history_db(env: dict) -> Path:
    return Path(env["HOME"]) / ".local/state/coding_agent_standards/statusline/quota-history.db"


def _query(env: dict, sql: str, params: tuple = ()) -> list[tuple]:
    import sqlite3

    with sqlite3.connect(_history_db(env)) as db:
        return db.execute(sql, params).fetchall()


def _first_fetch(env: dict, usage: dict, extra_env: dict | None = None) -> None:
    """Run with no cache, so the script fetches in the foreground and records before it draws."""
    Path(env["FAKE_USAGE_FILE"]).write_text(json.dumps(usage))
    _run_plain({**env, **(extra_env or {})})


def test_a_fetch_records_a_sample_and_its_limits(env: dict) -> None:
    """History is the only record of past quota. A field extracted from the wrong path, or a limit dropped, is lost
    for good once its raw response is pruned. Expected values are copied from the fixture by hand. This cannot prove
    the live endpoint keeps sending these paths."""
    session = _keychain_session(env)
    (Path(env["HOME"]) / ".claude.json").write_text(
        json.dumps({"oauthAccount": {"accountUuid": ACCOUNT_A, "organizationUuid": ORG_A}})
    )
    before = int(time.time())
    _first_fetch(session, HISTORY_USAGE)

    rows = _query(
        env,
        "SELECT id, fetched_at, account_uuid, org_uuid, five_hour_pct, five_hour_resets_at, seven_day_pct, "
        "seven_day_resets_at, extra_enabled, extra_used, extra_limit, extra_currency, raw FROM samples",
    )
    assert len(rows) == 1
    sample_id, fetched_at, *fields, raw = rows[0]
    assert before <= fetched_at <= int(time.time())
    assert fields == [ACCOUNT_A, ORG_A, 15.1, 1797291599, None, None, 1, 3360.0, 20000.0, "USD"]
    assert json.loads(raw) == HISTORY_USAGE

    assert _query(env, "SELECT sample_id, kind, model, percent, resets_at, is_active FROM limits ORDER BY kind") == [
        (sample_id, "session", None, 15.1, 1797291599, 1),
        (sample_id, "weekly_scoped", "Fable", 4.1, 1797667199, 0),
    ]
    assert _query(env, "PRAGMA user_version") == [(1,)]


def test_the_fixture_resets_match_their_epochs() -> None:
    """The epochs above are written out by hand. This ties them to the fixture's timestamps."""
    assert _epoch("2026-12-14T23:39:59.979473+00:00") == 1797291599
    assert _epoch("2026-12-19T07:59:59.979661+00:00") == 1797667199


def test_an_untrusted_account_records_null(env: dict) -> None:
    """A row credited to the wrong account would corrupt its history. An untrusted account records none."""
    _sign_in(env, ACCOUNT_A)
    _first_fetch(env, HISTORY_USAGE)
    assert _query(env, "SELECT account_uuid, org_uuid FROM samples") == [(None, None)]


def test_an_error_body_records_nothing(env: dict) -> None:
    _first_fetch(env, {"error": {"type": "rate_limit_error"}})
    assert not _history_db(env).exists()


def test_concurrent_fetches_all_record(env: dict, tmp_path: Path) -> None:
    """Sessions fetch independently and share one database. A lost insert under contention is a silent gap. Each
    process gets its own cache directory, so every one fetches at once."""
    Path(env["FAKE_USAGE_FILE"]).write_text(json.dumps(HISTORY_USAGE))
    payload = json.dumps({"model": {"id": "claude-opus-5-5"}, "workspace": {"current_dir": env["HOME"]}})
    procs = []
    for i in range(8):
        own_tmp = tmp_path / f"tmp{i}"
        own_tmp.mkdir()
        procs.append(
            subprocess.Popen(
                ["bash", str(SCRIPT)],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                env={**env, "TMPDIR": str(own_tmp)},
                text=True,
            )
        )
    for proc in procs:
        proc.communicate(payload, timeout=30)
        assert proc.returncode == 0

    assert _query(env, "SELECT count(*), count(DISTINCT id) FROM samples") == [(8, 8)]
    assert _query(env, "SELECT count(*) FROM limits") == [(16,)]


def _seed_history(env: dict, raw_age_days: float, last_prune_age_hours: float | None) -> None:
    import sqlite3

    _first_fetch(env, HISTORY_USAGE)
    cache_dir = Path(env["TMPDIR"]) / "claude"
    for path in cache_dir.iterdir():
        path.unlink()

    with sqlite3.connect(_history_db(env)) as db:
        db.execute("UPDATE samples SET fetched_at = ?", (int(time.time() - raw_age_days * 86400),))
        db.execute("DELETE FROM meta")
        if last_prune_age_hours is not None:
            db.execute(
                "INSERT INTO meta (key, value) VALUES ('last_prune', ?)",
                (str(int(time.time() - last_prune_age_hours * 3600)),),
            )


@pytest.mark.parametrize(
    "raw_age_days, last_prune_age_hours, kept",
    [(91, None, False), (91, 25, False), (89, None, True), (91, 1, True)],
)
def test_raw_responses_are_pruned_after_90_days_once_a_day(
    env: dict, raw_age_days: float, last_prune_age_hours: float | None, kept: bool
) -> None:
    """Raw responses are kept for 90 days and their fields forever. A prune that cleared the wrong rows would lose
    recent evidence, and one that never ran would grow the database without bound. The second fetch prunes."""
    _seed_history(env, raw_age_days, last_prune_age_hours)
    _first_fetch(env, HISTORY_USAGE)

    old = _query(env, "SELECT raw IS NOT NULL, five_hour_pct FROM samples ORDER BY id LIMIT 1")
    assert old == [(int(kept), 15.1)]
    assert _query(env, "SELECT count(*) FROM samples WHERE raw IS NOT NULL AND id > 1") == [(1,)]


def test_a_newer_schema_is_left_alone(env: dict) -> None:
    """A database a newer writer migrated may not match this writer's columns. Writing to it could corrupt rows that
    writer owns."""
    import sqlite3

    _history_db(env).parent.mkdir(parents=True)
    with sqlite3.connect(_history_db(env)) as db:
        db.execute("PRAGMA user_version = 2")

    _first_fetch(env, HISTORY_USAGE)
    assert _query(env, "SELECT name FROM sqlite_master") == []
    assert _query(env, "PRAGMA user_version") == [(2,)]


def test_a_machine_without_sqlite3_draws_and_records_nothing(env: dict, tmp_path: Path) -> None:
    """A minimal Linux box may lack the sqlite3 CLI. The line must draw as before. PATH is rebuilt from every tool on
    it except sqlite3."""
    bare = tmp_path / "bare-bin"
    bare.mkdir()
    for directory in env["PATH"].split(":"):
        if not os.path.isdir(directory):
            continue
        for entry in os.listdir(directory):
            source = Path(directory) / entry
            target = bare / entry
            if entry != "sqlite3" and not target.exists() and os.access(source, os.X_OK) and source.is_file():
                target.symlink_to(source)

    Path(env["FAKE_USAGE_FILE"]).write_text(json.dumps(HISTORY_USAGE))
    assert _percents(_usage_tail({**env, "PATH": str(bare)})) == ["16", "4"]
    assert not _history_db(env).exists()


def test_a_background_refresh_records_too(env: dict) -> None:
    """Once a cache exists, every fetch runs in the background job, which gets no stdout or stderr. A recording step
    that only worked in the foreground would leave history empty after the first sample. The row is the job's only
    completion signal, so the test waits for it, up to 10s."""
    import sqlite3

    _write_cache(env, TWO_WINDOW_USAGE)
    cache_dir = Path(env["TMPDIR"]) / "claude"
    old = time.time() - 600
    for name in ("statusline-usage-cache.json", "statusline-usage-attempt"):
        os.utime(cache_dir / name, (old, old))
    Path(env["FAKE_USAGE_FILE"]).write_text(json.dumps(HISTORY_USAGE))

    assert _percents(_usage_tail(env)) == ["17", "33"]

    deadline = time.monotonic() + 10
    rows: list[tuple] = []
    while time.monotonic() < deadline:
        if _history_db(env).exists():
            try:
                rows = _query(env, "SELECT five_hour_pct FROM samples")
            except sqlite3.OperationalError:
                rows = []
            if rows:
                break
        time.sleep(0.05)
    assert rows == [(15.1,)]


# --- Bedrock history ---

BEDROCK_ACCOUNT = "123456789012"
BEDROCK_HOUR = 3600
BACKFILL_SECONDS = 455 * 86400


def _bedrock_history_db(env: dict) -> Path:
    return Path(env["HOME"]) / ".local/state/coding_agent_standards/statusline/bedrock-history.db"


def _bedrock_query(env: dict, sql: str, params: tuple = ()) -> list[tuple]:
    import sqlite3

    with sqlite3.connect(_bedrock_history_db(env)) as db:
        return db.execute(sql, params).fetchall()


def _bedrock_env(env: dict, tmp_path: Path, account: str | None = BEDROCK_ACCOUNT) -> dict:
    """Stub the AWS CLI. The caller's account comes from FAKE_AWS_ACCOUNT, and CloudWatch answers with
    FAKE_CW_FILE. Each get-metric-data call appends its arguments to FAKE_CW_LOG, one call per line."""
    _stub(
        Path(env["PATH"].split(":")[0]),
        "aws",
        'case "$*" in\n'
        '    *get-caller-identity*) [ -n "$FAKE_AWS_ACCOUNT" ] || exit 255; echo "$FAKE_AWS_ACCOUNT" ;;\n'
        '    *inferenceProfileName*) echo "Opus Profile" ;;\n'
        '    *modelArn*) echo "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-opus-5-5" ;;\n'
        '    *get-metric-data*) echo "$*" >> "$FAKE_CW_LOG"; cat "$FAKE_CW_FILE" ;;\n'
        "    *) exit 1 ;;\n"
        "esac\n",
    )
    return {
        **env,
        "AWS_REGION": "us-east-1",
        "FAKE_AWS_ACCOUNT": account or "",
        "FAKE_CW_FILE": str(tmp_path / "cloudwatch.json"),
        "FAKE_CW_LOG": str(tmp_path / "cloudwatch.log"),
    }


def _cloudwatch(path: str, series: dict[str, list[tuple[int, float]]]) -> None:
    """Write a get-metric-data response. A key may repeat as `m0_in#2`, which sends that Id a second time, the way
    the CLI joins pages of one long series."""
    results = []
    for key, points in series.items():
        results.append(
            {
                "Id": key.split("#")[0],
                "Timestamps": [datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
                               for t, _ in points],
                "Values": [v for _, v in points],
                "StatusCode": "Complete",
            }
        )
    Path(path).write_text(json.dumps({"MetricDataResults": results, "Messages": []}))


def _run_bedrock(env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPT)],
        input=json.dumps({"model": {"id": BEDROCK_ARN}, "workspace": {"current_dir": env["HOME"]}}),
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=True,
    )


def _start_times(env: dict) -> list[int]:
    """The --start-time of each CloudWatch call, as epoch seconds."""
    starts = []
    for line in Path(env["FAKE_CW_LOG"]).read_text().splitlines():
        value = line.split("--start-time ", 1)[1].split(" ", 1)[0]
        starts.append(int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()))
    return starts


def _composite_cache(env: dict) -> Path:
    import hashlib

    return Path(env["TMPDIR"]) / "claude" / f"bedrock-usage-{hashlib.md5(BEDROCK_ARN.encode()).hexdigest()}.json"


def _stale_composite_cache(env: dict) -> None:
    """A Bedrock cache old enough that the next run refreshes it in the background."""
    cache = _composite_cache(env)
    cache.parent.mkdir(exist_ok=True)
    window = {"input_tokens": 1, "output_tokens": 1, "cost": None, "cost_partial": False}
    cache.write_text(json.dumps({"today": window, "two_day": window, "seven_day": window}))
    old = time.time() - 600
    os.utime(cache, (old, old))


def _wait_for(env: dict, sql: str, expected: list[tuple]) -> list[tuple]:
    """The background refresh's rows are its only completion signal, so poll for them, up to 10s."""
    import sqlite3

    deadline = time.monotonic() + 10
    rows: list[tuple] = []
    while time.monotonic() < deadline:
        if _bedrock_history_db(env).exists():
            try:
                rows = _bedrock_query(env, sql)
            except sqlite3.OperationalError:
                rows = []
            if rows == expected:
                break
        time.sleep(0.05)
    return rows


def _this_hour() -> int:
    return int(time.time()) // BEDROCK_HOUR * BEDROCK_HOUR


def test_a_bedrock_fetch_records_each_hour_with_its_prices(env: dict, tmp_path: Path) -> None:
    """The history is the only lasting record of Bedrock usage once CloudWatch ages it out. A metric filed under the
    wrong column, or a price not kept with its hour, is lost or misread for good. The expected rows are copied from
    the fixture and the price table by hand. This cannot prove what live CloudWatch sends."""
    session = _bedrock_env(env, tmp_path)
    h1, h2 = _this_hour() - 3 * BEDROCK_HOUR, _this_hour() - 2 * BEDROCK_HOUR
    _cloudwatch(
        session["FAKE_CW_FILE"],
        {"m0_in": [(h1, 1000.0), (h2, 2000.0)], "m0_out": [(h1, 100.0)], "m0_cr": [(h2, 50000.0)], "m0_cw": []},
    )

    _run_bedrock(session)

    assert _bedrock_query(
        env,
        "SELECT aws_account, region, model_id, hour_start, foundation_model, input_tokens, output_tokens, "
        "cache_read_tokens, cache_write_tokens, input_price, output_price, cache_read_price, cache_write_price, "
        "price_is_floor FROM hours ORDER BY hour_start",
    ) == [
        (BEDROCK_ACCOUNT, "us-east-1", "abc123def456", h1, "anthropic.claude-opus-5-5", 1000, 100, 0, 0,
         4.0, 20.0, 0.2, 5.0, 0),
        (BEDROCK_ACCOUNT, "us-east-1", "abc123def456", h2, "anthropic.claude-opus-5-5", 2000, 0, 50000, 0,
         4.0, 20.0, 0.2, 5.0, 0),
    ]
    assert _bedrock_query(env, "SELECT aws_account, region, model_id, fetched_through, backfilled FROM series") == [
        (BEDROCK_ACCOUNT, "us-east-1", "abc123def456", _this_hour(), 0)
    ]
    assert _bedrock_query(env, "PRAGMA user_version") == [(1,)]


def test_a_series_split_across_pages_is_counted_whole(env: dict, tmp_path: Path) -> None:
    """The AWS CLI joins the pages of a long range into one list, so a backfill sees one query's Id more than once.
    Reading only the first entry drops every later page, from both the history and the line's totals."""
    session = _bedrock_env(env, tmp_path)
    h1, h2 = _this_hour() - 3 * BEDROCK_HOUR, _this_hour() - 2 * BEDROCK_HOUR
    _cloudwatch(session["FAKE_CW_FILE"], {"m0_in": [(h1, 1000.0)], "m0_in#2": [(h2, 2000.0)]})

    _run_bedrock(session)

    assert _bedrock_query(env, "SELECT hour_start, input_tokens FROM hours ORDER BY hour_start") == [
        (h1, 1000),
        (h2, 2000),
    ]
    assert json.loads(_composite_cache(env).read_text())["seven_day"]["input_tokens"] == 3000


def test_a_refetched_hour_replaces_its_row(env: dict, tmp_path: Path) -> None:
    """CloudWatch is still filling in the current hour when it is first fetched. A second row for the hour would
    double-count it, and keeping the first would undercount it."""
    session = _bedrock_env(env, tmp_path)
    hour = _this_hour()
    _cloudwatch(session["FAKE_CW_FILE"], {"m0_in": [(hour, 10.0)]})
    _run_bedrock(session)

    _composite_cache(env).unlink()
    _cloudwatch(session["FAKE_CW_FILE"], {"m0_in": [(hour, 25.0)]})
    _run_bedrock(session)

    assert _bedrock_query(env, "SELECT hour_start, input_tokens FROM hours") == [(hour, 25)]


def test_a_background_refresh_backfills_to_the_retention_limit(env: dict, tmp_path: Path) -> None:
    """A model the history has never fetched in full is read back as far as CloudWatch keeps hourly data. The
    foreground first fetch skips this so the line never waits on it, so the next background refresh must do it."""
    session = _bedrock_env(env, tmp_path)
    _cloudwatch(session["FAKE_CW_FILE"], {"m0_in": [(_this_hour(), 10.0)]})
    _stale_composite_cache(env)
    before = int(time.time())

    _run_bedrock(session)

    rows = _wait_for(env, "SELECT backfilled FROM series", [(1,)])
    assert rows == [(1,)]
    [start] = _start_times(session)
    floor = (before - BACKFILL_SECONDS) // BEDROCK_HOUR * BEDROCK_HOUR
    assert floor <= start <= floor + BEDROCK_HOUR


def _seed_series(env: dict, fetched_through: int) -> None:
    """A history that was backfilled once, and fetched through the given hour."""
    import sqlite3

    _run_bedrock(env)
    _composite_cache(env).unlink()
    Path(env["FAKE_CW_LOG"]).unlink()
    with sqlite3.connect(_bedrock_history_db(env)) as db:
        db.execute("UPDATE series SET backfilled = 1, fetched_through = ?", (fetched_through,))


def test_a_backfill_resumes_from_the_hour_fetched_through(env: dict, tmp_path: Path) -> None:
    """After a month away, the 7-day range the line needs would leave three weeks of hours unrecorded."""
    session = _bedrock_env(env, tmp_path)
    _cloudwatch(session["FAKE_CW_FILE"], {"m0_in": [(_this_hour(), 10.0)]})
    month_ago = _this_hour() - 30 * 86400
    _seed_series(session, month_ago)
    _stale_composite_cache(env)

    _run_bedrock(session)

    assert _wait_for(env, "SELECT fetched_through FROM series", [(_this_hour(),)]) == [(_this_hour(),)]
    assert _start_times(session) == [month_ago]


def test_a_short_fetch_after_a_gap_keeps_the_mark(env: dict, tmp_path: Path) -> None:
    """The foreground fetch reads only 7 days. Moving the mark past a longer gap would make the next backfill start
    after the gap, and its hours would never be recorded."""
    session = _bedrock_env(env, tmp_path)
    _cloudwatch(session["FAKE_CW_FILE"], {"m0_in": [(_this_hour(), 10.0)]})
    month_ago = _this_hour() - 30 * 86400
    _seed_series(session, month_ago)

    _run_bedrock(session)

    assert _start_times(session)[0] > month_ago
    assert _bedrock_query(env, "SELECT fetched_through FROM series") == [(month_ago,)]


def test_an_unknown_aws_account_records_nothing(env: dict, tmp_path: Path) -> None:
    """CloudWatch counts the whole AWS account's usage. Rows with no account would merge two accounts' history."""
    session = _bedrock_env(env, tmp_path, account=None)
    _cloudwatch(session["FAKE_CW_FILE"], {"m0_in": [(_this_hour(), 10.0)]})

    _run_bedrock(session)

    assert _composite_cache(env).exists()
    assert not _bedrock_history_db(env).exists()


def test_a_newer_bedrock_schema_is_left_alone(env: dict, tmp_path: Path) -> None:
    import sqlite3

    session = _bedrock_env(env, tmp_path)
    _cloudwatch(session["FAKE_CW_FILE"], {"m0_in": [(_this_hour(), 10.0)]})
    _bedrock_history_db(env).parent.mkdir(parents=True)
    with sqlite3.connect(_bedrock_history_db(env)) as db:
        db.execute("PRAGMA user_version = 2")

    _run_bedrock(session)

    assert _bedrock_query(env, "SELECT name FROM sqlite_master") == []
    assert _bedrock_query(env, "PRAGMA user_version") == [(2,)]


@pytest.mark.parametrize("caller", [BEDROCK_ACCOUNT, "210987654321"])
def test_a_row_keeps_the_account_its_arn_names(env: dict, tmp_path: Path, caller: str) -> None:
    """CloudWatch is read with the caller's credentials, so the row is the caller's. When the ARN names another
    account, the numbers may not be the session's usage. Dropping the ARN's account would leave no way to tell."""
    session = _bedrock_env(env, tmp_path, account=caller)
    _cloudwatch(session["FAKE_CW_FILE"], {"m0_in": [(_this_hour(), 10.0)]})

    _run_bedrock(session)

    assert _bedrock_query(env, "SELECT aws_account, arn_account FROM hours") == [(caller, BEDROCK_ACCOUNT)]


def test_a_foundation_model_arn_names_no_account(env: dict, tmp_path: Path) -> None:
    session = _bedrock_env(env, tmp_path)
    arn = "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-opus-5-5"
    _cloudwatch(session["FAKE_CW_FILE"], {"m0_in": [(_this_hour(), 10.0)]})

    subprocess.run(
        ["bash", str(SCRIPT)],
        input=json.dumps({"model": {"id": arn}, "workspace": {"current_dir": env["HOME"]}}),
        capture_output=True, text=True, env=session, timeout=30, check=True,
    )

    assert _bedrock_query(env, "SELECT aws_account, model_id, arn_account FROM hours") == [
        (BEDROCK_ACCOUNT, "anthropic.claude-opus-5-5", None)
    ]
