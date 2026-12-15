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
    ["environment token", "no account in the file", "malformed account", "custom config dir"],
)
def test_an_untrusted_account_uses_the_unkeyed_cache(env: dict, case: str) -> None:
    """A token from CLAUDE_CODE_OAUTH_TOKEN may belong to a different account than ~/.claude.json names, and a custom
    CLAUDE_CONFIG_DIR may hold a different account file. Borrowing the file's account would draw, and later record,
    the wrong account's quota. A malformed ID must not reach a file name."""
    session = env
    if case == "environment token":
        _sign_in(env, ACCOUNT_A)
    elif case == "no account in the file":
        session = _keychain_session(env)
        (Path(env["HOME"]) / ".claude.json").write_text("{}")
    elif case == "malformed account":
        session = _keychain_session(env)
        _sign_in(env, "../../escape")
    else:
        session = {**_keychain_session(env), "CLAUDE_CONFIG_DIR": str(Path(env["HOME"]) / "other-config")}
        _sign_in(env, ACCOUNT_A)

    _write_cache(env, _five_hour(91))
    _write_account_cache(env, ACCOUNT_A, _five_hour(11))
    assert _percents(_usage_tail(session)) == ["91"]
