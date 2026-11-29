"""Tests for guardian_rules.py. Run: uv run --with pytest pytest claude/scripts

Each test runs the script as a subprocess against real temporary git repos, since its callers use
it that way. The repos are real because the contracts are discovery across tracked, untracked,
submodule, and symlinked layouts, and no cheaper layer proves them. That cost is justified under the
value gate in practices/testing.md. Each test builds its own repos, which keeps tests isolated.
Expected hashes come from hashlib and a regex in this file, not from the script.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).parent / "guardian_rules.py"
TODAY = "2026-11-29"
BEFORE_REVISIT = "2026-05-31"

RULE = """\
## Rule: typo-fixes

- Paths: `docs/**`, `README.md`
- Topic: typo and wording fixes
- Verdict: choose: take the requestor's wording as given
- Rationale: these fixes never change what a document means
- Precedents: P4, P7
"""

PIN = """\
## Rule: new-dependencies

- Paths: `**`
- Topic: adding a dependency
- Verdict: always ask the user
- Rationale: the user owns every dependency choice
"""

EXPEDIENT = """\
## Rule: quick-docs

- Paths: `docs/**`
- Topic: doc typos
- Verdict: choose: take the cheaper wording
- Rationale: the user prefers the cheaper wording for typos
- Precedents: P1
- Expedient: the user accepts the cheaper wording over a rewrite
- Revisit: when the docs move to a generated site; on or after 2026-06-01 (the site migration)
"""


def expected_hash(text: str) -> str:
    collapsed = re.sub(r"\s+", " ", text).strip()
    return "sha256:" + hashlib.sha256(collapsed.encode("utf-8")).hexdigest()


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.com",
         "-c", "commit.gpgsign=false", "-c", "protocol.file.allow=always", *args],
        check=True, capture_output=True,
    )


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q")
    return path


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def track(repo: Path, *paths: str) -> None:
    git(repo, "add", "--", *paths)


def commit(repo: Path) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "x")


class Env:
    """A fake home, so the script never reads or writes the real one."""

    def __init__(self, tmp_path: Path) -> None:
        self.home = tmp_path / "home"
        self.state = tmp_path / "state"

    def run(self, *args: str, stdin: str = "", state: bool = True) -> subprocess.CompletedProcess:
        extra = ["--state-dir", str(self.state)] if state else []
        env = dict(os.environ, HOME=str(self.home))
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args, *extra], input=stdin, capture_output=True, text=True, env=env
        )

    def json(self, *args: str, stdin: str = "") -> Any:
        result = self.run(*args, stdin=stdin)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    def scan(self, checkouts: Any, *extra: str) -> Any:
        return self.json("scan", "cas", *named(extra), stdin=domain(checkouts))

    def status(self, checkouts: Any, *extra: str, today: str = TODAY) -> Any:
        return self.json("status", "cas", "--today", today, *named(extra), stdin=domain(checkouts))

    def change(self, command: str, checkout: Path, file: str, rule: str, *extra: str) -> subprocess.CompletedProcess:
        return self.run(command, "cas", "--checkout", str(checkout), "--file", file, "--rule", rule,
                        "--today", TODAY, *extra, stdin=domain(checkout))

    def record(self) -> Any:
        return json.loads((self.state / "acceptance.json").read_text())


def named(paths: Any) -> list[str]:
    return [arg for path in paths for arg in ("--extra", path)]


def domain(checkouts: Any) -> str:
    """Take a path, or a list of paths or (path, scopes) pairs, and return the domain JSON."""
    if isinstance(checkouts, (str, Path)):
        checkouts = [checkouts]
    pairs = [c if isinstance(c, tuple) else (c, []) for c in checkouts]
    return json.dumps({"entries": [{"checkout": str(c), "scopes": s} for c, s in pairs]})


def found(scanned: Any) -> set[tuple[str, str]]:
    return {(f["file"], f["found_by"]) for f in scanned["files"]}


def only_rule(status: Any) -> Any:
    [rule] = status["rules"]
    return rule


def test_scopes_bound_the_files_and_git_ignores_are_honored(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "mono")
    write(repo / "claude" / "guidance.md", RULE)
    write(repo / "other" / "guidance.md", RULE)
    write(repo / "claude" / "deep" / "guidance.md", RULE)
    write(repo / "claude" / "hidden" / "guidance.md", RULE)
    write(repo / "claude" / "notes.md", RULE)
    write(repo / "claude" / "proposals" / "GUIDANCE-1-guidance-thing.md", RULE)
    write(repo / ".gitignore", "claude/hidden/\n")
    track(repo, "claude/guidance.md", "other/guidance.md", ".gitignore")
    env = Env(tmp_path)

    scoped = env.scan([(repo, ["claude/"])])
    assert found(scoped) == {("claude/guidance.md", "tracked"), ("claude/deep/guidance.md", "untracked")}

    whole = env.scan(repo)
    assert ("other/guidance.md", "tracked") in found(whole)
    assert len(whole["files"]) == 3


def test_a_present_submodule_is_read_and_anchored_to_the_checkout_it_was_found_through(tmp_path: Path) -> None:
    library = make_repo(tmp_path / "library")
    write(library / "guidance.md", RULE)
    commit(library)

    repo = make_repo(tmp_path / "super")
    write(repo / "README.md", "x\n")
    git(repo, "submodule", "add", "-q", str(library), "vendor/lib")
    commit(repo)
    env = Env(tmp_path)

    [info] = env.scan(repo)["files"]

    assert info["checkout"] == str(repo)
    assert info["file"] == "vendor/lib/guidance.md"
    assert info["found_by"] == "submodule"
    assert info["holder"] == os.path.realpath(repo / "vendor" / "lib")
    assert info["tracked"] is True


def test_a_symlinked_specs_repo_is_read_even_when_ignored_and_deduplicated_by_real_path(tmp_path: Path) -> None:
    specs = make_repo(tmp_path / "specs")
    write(specs / "proposals" / "guidance.md", RULE)
    commit(specs)

    repo = make_repo(tmp_path / "code")
    write(repo / ".gitignore", "spec\n")
    track(repo, ".gitignore")
    (repo / "spec").symlink_to(specs)
    env = Env(tmp_path)

    scanned = env.scan(repo, "spec/proposals/guidance.md", str(specs / "proposals" / "guidance.md"))

    [info] = scanned["files"]
    assert info["checkout"] == str(repo)
    assert info["file"] == "spec/proposals/guidance.md"
    assert info["found_by"] == "specs-dir"
    assert info["symlinked"] is True
    assert info["holder"] == os.path.realpath(specs)
    assert info["tracked"] is True
    assert info["real_path"] == os.path.realpath(specs / "proposals" / "guidance.md")


def test_an_ignored_directory_that_is_not_a_symlink_is_read_but_does_not_travel(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / ".gitignore", "docs/\n")
    write(repo / "docs" / "guidance.md", RULE)
    track(repo, ".gitignore")
    env = Env(tmp_path)

    [info] = env.scan(repo)["files"]

    assert info["file"] == "docs/guidance.md"
    assert info["found_by"] == "specs-dir"
    assert (info["symlinked"], info["tracked"], info["ignored"]) == (False, False, True)

    assert env.scan([(repo, ["claude/"])])["files"] == []


def test_a_user_named_path_is_read_and_one_outside_the_domain_is_reported(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "notes" / "house-rules.md", PIN)
    elsewhere = write(tmp_path / "elsewhere" / "rules.md", PIN)
    env = Env(tmp_path)

    scanned = env.scan([(repo, ["claude/"])], "notes/house-rules.md", str(elsewhere))

    assert found(scanned) == {("notes/house-rules.md", "user-named")}
    assert any("outside every domain checkout" in p for p in scanned["problems"])


def test_a_new_rule_hashes_the_heading_through_the_last_field_and_ignores_fences_and_trailing_prose(
    tmp_path: Path,
) -> None:
    repo = make_repo(tmp_path / "code")
    document = (
        "# Guidance\n\nHow a rule looks:\n\n```markdown\n## Rule: example\n\n- Paths: `x`\n```\n\n"
        + RULE
        + "\n## Notes\n\nFree prose that is not part of the rule.\n"
    )
    write(repo / "guidance.md", document)
    track(repo, "guidance.md")
    env = Env(tmp_path)

    status = env.status(repo)

    rule = only_rule(status)
    assert rule["id"] == "typo-fixes"
    assert rule["state"] == "new"
    assert rule["hash"] == expected_hash(RULE)
    assert rule["paths"] == ["docs/**", "README.md"]
    assert rule["verdict"] == "choose"
    assert rule["binds"] is False


def test_accept_writes_the_record_and_a_rewrap_stays_accepted_while_a_reword_goes_stale(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    guidance = write(repo / "guidance.md", RULE)
    env = Env(tmp_path)

    result = env.change("accept", repo, "guidance.md", "typo-fixes", "--precedent", "P4", "--precedent", "P7",
                        "--offer", "O2")
    assert result.returncode == 0, result.stderr

    record = env.record()
    assert record["version"] == 1
    [entry] = record["entries"]
    assert entry["checkout"] == str(repo)
    assert entry["file"] == "guidance.md"
    assert entry["rule"] == "typo-fixes"
    assert entry["normalization"] == "ws1"
    assert entry["hash"] == expected_hash(RULE)
    assert entry["text"].startswith("## Rule: typo-fixes") and entry["text"].endswith("Precedents: P4, P7")
    assert entry["state"] == "accepted"
    assert entry["history"] == [{"date": TODAY, "change": "accepted"}]
    assert (entry["precedents"], entry["offer"]) == (["P4", "P7"], "O2")
    assert sorted(os.listdir(env.state)) == ["acceptance.json"]

    assert only_rule(env.status(repo))["state"] == "accepted"

    guidance.write_text(RULE.replace("these fixes never change", "these fixes   never\n  change"))
    assert only_rule(env.status(repo))["state"] == "accepted"

    reworded = RULE.replace("wording fixes", "phrasing fixes")
    guidance.write_text(reworded)
    stale = only_rule(env.status(repo))
    assert stale["state"] == "stale"
    assert "-- Topic: typo and wording fixes" in stale["diff"]
    assert "+- Topic: typo and phrasing fixes" in stale["diff"]

    assert env.change("update", repo, "guidance.md", "typo-fixes").returncode == 0
    assert env.record()["entries"][0]["hash"] == expected_hash(reworded)
    assert env.record()["entries"][0]["history"][-1] == {"date": TODAY, "change": "updated"}
    assert only_rule(env.status(repo))["state"] == "accepted"


def test_accept_refuses_a_second_accept_and_update_needs_an_accepted_entry(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE)
    env = Env(tmp_path)

    assert env.change("update", repo, "guidance.md", "typo-fixes").returncode == 1
    assert env.change("accept", repo, "guidance.md", "typo-fixes").returncode == 0

    again = env.change("accept", repo, "guidance.md", "typo-fixes")
    assert again.returncode == 1
    assert "already accepted" in again.stderr

    assert env.change("accept", repo, "guidance.md", "missing").returncode == 1


def test_a_revoked_rule_leaves_a_tombstone_and_a_restored_copy_reads_previously_revoked(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    guidance = write(repo / "guidance.md", RULE)
    env = Env(tmp_path)
    env.change("accept", repo, "guidance.md", "typo-fixes")

    assert env.change("revoke", repo, "guidance.md", "typo-fixes").returncode == 0

    [entry] = env.record()["entries"]
    assert entry["state"] == "revoked"
    assert entry["hash"] == expected_hash(RULE)
    assert entry["text"].startswith("## Rule: typo-fixes")
    assert [h["change"] for h in entry["history"]] == ["accepted", "revoked"]

    same = only_rule(env.status(repo))
    assert (same["state"], same["matches_revoked_text"]) == ("previously_revoked", True)
    assert same["active"] is False

    guidance.write_text(RULE.replace("`docs/**`, `README.md`", "`**`"))
    wider = only_rule(env.status(repo))
    assert (wider["state"], wider["matches_revoked_text"]) == ("previously_revoked", False)

    assert env.change("revoke", repo, "guidance.md", "typo-fixes").returncode == 1


def test_revoking_a_rule_that_was_never_accepted_stops_a_pin_from_binding(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", PIN)
    env = Env(tmp_path)

    before = only_rule(env.status(repo))
    assert (before["state"], before["binds"]) == ("new", True)

    assert env.change("revoke", repo, "guidance.md", "new-dependencies").returncode == 0

    after = only_rule(env.status(repo))
    assert (after["state"], after["binds"]) == ("previously_revoked", False)


def test_a_rule_with_an_unknown_field_or_verdict_only_informs_and_cannot_be_accepted(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE + "- Severity: high\n\n" + RULE.replace("typo-fixes", "other").replace(
        "choose: take", "decide however: take"))
    env = Env(tmp_path)

    first, second = env.status(repo)["rules"]

    assert (first["state"], first["unknown"]) == ("unknown", ["- Severity: high"])
    assert (second["state"], second["verdict"]) == ("unknown", None)
    assert env.change("accept", repo, "guidance.md", "typo-fixes").returncode == 1


def test_two_rules_sharing_an_id_are_malformed_and_cannot_be_accepted(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE + "\n" + RULE.replace("wording", "phrasing"))
    env = Env(tmp_path)

    first, second = env.status(repo)["rules"]

    for rule in (first, second):
        assert rule["state"] == "malformed"
        assert any("duplicate rule ID" in p for p in rule["problems"])
    assert env.change("accept", repo, "guidance.md", "typo-fixes").returncode == 1


def test_a_malformed_pin_still_binds_and_a_malformed_choice_does_not(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    lacks_rationale = PIN.replace("- Rationale: the user owns every dependency choice\n", "")
    carries_revisit = PIN.replace("new-dependencies", "dated-pin") + "- Revisit: on or after 2027-01-01\n"
    choice = RULE.replace("typo-fixes", "choice").replace("- Rationale: these fixes never change what a document means\n", "")
    write(repo / "guidance.md", "\n".join([lacks_rationale + "- Severity: high\n", carries_revisit, choice]))
    env = Env(tmp_path)

    status = env.status(repo)

    by_id = {r["id"]: r for r in status["rules"]}
    assert by_id["new-dependencies"]["state"] == "malformed"
    assert by_id["new-dependencies"]["binds"] is True
    assert by_id["dated-pin"]["state"] == "malformed"
    assert by_id["dated-pin"]["binds"] is True
    assert by_id["choice"]["state"] == "malformed"
    assert by_id["choice"]["binds"] is False
    assert {b["id"] for b in status["binding"]} == {"new-dependencies", "dated-pin"}
    assert all(b["malformed"] for b in status["binding"])


def test_a_rule_is_past_its_revisit_date_on_the_date_itself(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", EXPEDIENT)
    env = Env(tmp_path)
    assert env.change("accept", repo, "guidance.md", "quick-docs").returncode == 0

    day_before = only_rule(env.status(repo, today="2026-05-31"))
    assert (day_before["state"], day_before["past_revisit"], day_before["active"]) == ("accepted", False, True)

    due = only_rule(env.status(repo, today="2026-06-01"))
    assert (due["state"], due["past_revisit"], due["active"]) == ("past_revisit", True, False)
    assert due["revisit_date"] == "2026-06-01"


def test_an_expedient_rule_without_a_dated_revisit_is_malformed(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", EXPEDIENT.replace("; on or after 2026-06-01 (the site migration)", ""))
    env = Env(tmp_path)

    rule = only_rule(env.status(repo))

    assert rule["state"] == "malformed"
    assert any("Revisit" in p for p in rule["problems"])


def test_declines_are_listed_and_a_bad_one_reports_what_it_lacks(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE + """
## Do not propose: renaming commands

- Topic: renaming a slash command
- Reason: names are part of the user's muscle memory
- Date: 2026-11-20

## Do not propose: bad entry

- Topic: something
""")
    env = Env(tmp_path)

    status = env.status(repo)

    good, bad = status["declines"]
    assert (good["topic"], good["date"], good["problems"]) == ("renaming a slash command", "2026-11-20", [])
    assert good["file"] == "guidance.md"
    assert sorted(bad["problems"]) == ["missing field: Date", "missing field: Reason"]
    assert status["counts"] == {"new": 1}


def test_the_same_rule_in_two_checkouts_is_accepted_separately(tmp_path: Path) -> None:
    first = make_repo(tmp_path / "first")
    second = make_repo(tmp_path / "second")
    write(first / "guidance.md", RULE)
    write(second / "guidance.md", RULE)
    env = Env(tmp_path)
    env.change("accept", first, "guidance.md", "typo-fixes")

    states = {r["checkout"]: r["state"] for r in env.status([first, second])["rules"]}

    assert states == {str(first): "accepted", str(second): "new"}


def test_an_entry_with_an_unknown_normalization_is_stale(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE)
    env = Env(tmp_path)
    env.change("accept", repo, "guidance.md", "typo-fixes")
    record = env.record()
    record["entries"][0]["normalization"] = "ws9"
    (env.state / "acceptance.json").write_text(json.dumps(record))

    rule = only_rule(env.status(repo))

    assert rule["state"] == "stale"
    assert rule["unknown_normalization"] == "ws9"


def test_a_record_in_a_newer_format_grants_nothing_and_is_never_overwritten(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE)
    env = Env(tmp_path)
    env.change("accept", repo, "guidance.md", "typo-fixes")
    record = env.record()
    record["version"] = 99
    newer = json.dumps(record)
    (env.state / "acceptance.json").write_text(newer)

    status = env.status(repo)

    assert only_rule(status)["state"] == "new"
    assert "format version 99" in status["record"]["error"]

    assert env.change("revoke", repo, "guidance.md", "typo-fixes").returncode == 1
    assert (env.state / "acceptance.json").read_text() == newer


def test_the_record_defaults_to_the_domain_directory_beside_the_ledger(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE)
    env = Env(tmp_path)

    result = env.run("accept", "cas", "--checkout", str(repo), "--file", "guidance.md", "--rule", "typo-fixes",
                     stdin=domain(repo), state=False)

    assert result.returncode == 0, result.stderr
    assert (env.home / ".local/state/coding_agent_standards/guardians/cas/acceptance.json").is_file()


def test_hash_matches_a_known_digest_and_ignores_whitespace_runs(tmp_path: Path) -> None:
    env = Env(tmp_path)

    known = env.run("hash", stdin="abc", state=False)
    assert json.loads(known.stdout) == {
        "normalization": "ws1",
        "hash": "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    }

    wrapped = env.run("hash", stdin="  a \n\n  b\tc \n", state=False)
    flat = env.run("hash", stdin="a b c", state=False)
    assert wrapped.stdout == flat.stdout

    unknown = env.run("hash", "--normalization", "ws9", stdin="abc", state=False)
    assert unknown.returncode == 1


def write_record(env: Env, record: Any) -> None:
    env.state.mkdir(parents=True, exist_ok=True)
    (env.state / "acceptance.json").write_text(json.dumps(record))


def test_a_tracked_symlink_to_a_repo_outside_the_checkout_is_not_a_submodule(tmp_path: Path) -> None:
    outside = make_repo(tmp_path / "outside")
    write(outside / "guidance.md", RULE)
    commit(outside)
    repo = make_repo(tmp_path / "code")
    (repo / "evil").symlink_to(outside)
    write(repo / "README.md", "x\n")
    track(repo, "evil", "README.md")
    env = Env(tmp_path)

    assert env.scan(repo)["files"] == []


def test_an_entry_in_any_state_but_accepted_grants_nothing(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE)
    env = Env(tmp_path)
    env.change("accept", repo, "guidance.md", "typo-fixes")
    record = env.record()
    record["entries"][0]["state"] = "pending"
    write_record(env, record)

    rule = only_rule(env.status(repo))

    assert rule["state"] != "accepted"
    assert rule["active"] is False


def test_a_malformed_record_entry_is_a_record_error_and_never_a_crash(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE)
    env = Env(tmp_path)
    env.change("accept", repo, "guidance.md", "typo-fixes")

    for bad in ("not an entry", {"checkout": str(repo), "file": "guidance.md", "rule": "typo-fixes"}):
        record = env.record()
        record["entries"] = [bad]
        write_record(env, record)

        status = env.status(repo)

        assert only_rule(status)["state"] == "new"
        assert status["record"]["error"]
        assert env.change("update", repo, "guidance.md", "typo-fixes").returncode == 1


def test_old_revoked_text_restored_after_a_re_accept_reads_previously_revoked(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    guidance = write(repo / "guidance.md", RULE)
    env = Env(tmp_path)
    env.change("accept", repo, "guidance.md", "typo-fixes")
    env.change("revoke", repo, "guidance.md", "typo-fixes")

    narrower = RULE.replace("`docs/**`, `README.md`", "`README.md`")
    guidance.write_text(narrower)
    assert env.change("accept", repo, "guidance.md", "typo-fixes").returncode == 0
    assert only_rule(env.status(repo))["state"] == "accepted"

    guidance.write_text(RULE)
    restored = only_rule(env.status(repo))

    assert restored["state"] == "previously_revoked"
    assert restored["active"] is False


def test_a_whitespace_only_edit_that_changes_how_the_rule_parses_is_stale(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    nested = RULE.replace(
        "- Rationale: these fixes never change what a document means\n",
        "- Rationale: these fixes never change what a document means\n"
        "  - Expedient: the user accepts the cheaper wording\n"
        "  - Revisit: on or after 2027-01-01\n",
    )
    guidance = write(repo / "guidance.md", nested)
    env = Env(tmp_path)
    env.change("accept", repo, "guidance.md", "typo-fixes")

    flattened = nested.replace("  - Expedient", "- Expedient").replace("  - Revisit", "- Revisit")
    assert expected_hash(flattened) == expected_hash(nested)
    guidance.write_text(flattened)

    rule = only_rule(env.status(repo))

    assert rule["state"] == "stale"
    assert "+- Expedient" in rule["diff"]


def test_a_longer_fence_is_not_closed_by_a_shorter_one_or_by_an_info_string(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    document = (
        "# Guidance\n\n````markdown\n```markdown\n## Rule: inner\n```\n## Rule: still-inside\n````\n\n" + RULE
    )
    write(repo / "guidance.md", document)
    env = Env(tmp_path)

    assert [r["id"] for r in env.status(repo)["rules"]] == ["typo-fixes"]


def test_the_specs_walk_skips_dependency_trees_and_survives_symlink_loops(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "spec" / "guidance.md", RULE)
    write(repo / "spec" / "node_modules" / "pkg" / "guidance.md", RULE)
    write(repo / "spec" / ".venv" / "lib" / "guidance.md", RULE)
    (repo / "spec" / "loop").symlink_to(repo / "spec")
    write(repo / ".gitignore", "node_modules/\n.venv/\n")
    track(repo, ".gitignore")
    env = Env(tmp_path)

    assert found(env.scan(repo)) == {("spec/guidance.md", "untracked")}


def test_a_write_refuses_a_file_outside_the_checkout_and_a_checkout_outside_the_domain(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE)
    elsewhere = write(tmp_path / "elsewhere" / "guidance.md", RULE)
    other = make_repo(tmp_path / "other")
    write(other / "guidance.md", RULE)
    env = Env(tmp_path)

    absolute = env.change("accept", repo, str(elsewhere), "typo-fixes")
    assert absolute.returncode == 1
    escaped = env.change("accept", repo, "../elsewhere/guidance.md", "typo-fixes")
    assert escaped.returncode == 1

    outside = env.run("accept", "cas", "--checkout", str(other), "--file", "guidance.md", "--rule", "typo-fixes",
                      "--today", TODAY, stdin=domain(repo))
    assert outside.returncode == 1
    assert not (env.state / "acceptance.json").exists()


def test_the_revisit_date_is_the_one_after_on_or_after(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", EXPEDIENT.replace(
        "when the docs move to a generated site; on or after 2026-06-01",
        "when the docs move, planned for 2026-03-01; on or after 2026-09-01"))
    env = Env(tmp_path)

    assert only_rule(env.status(repo))["revisit_date"] == "2026-09-01"


def covers(env: Env, checkouts: Any, *paths: tuple[Path, str], today: str = TODAY, flags: tuple[str, ...] = ()) -> Any:
    args = [arg for checkout, rel in paths for arg in ("--path", str(checkout), rel)]
    return env.json("covers", "cas", "--today", today, *args, *flags, stdin=domain(checkouts))


def accept_all(env: Env, repo: Path, *rule_ids: str, file: str = "guidance.md", extra: tuple[str, ...] = ()) -> None:
    for rule_id in rule_ids:
        assert env.change("accept", repo, file, rule_id, *extra).returncode == 0


def test_covers_reports_decidable_only_when_every_path_is_inside_an_accepted_rules_globs(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE)
    env = Env(tmp_path)
    accept_all(env, repo, "typo-fixes")

    inside = covers(env, repo, (repo, "docs/guide/intro.md"), (repo, "README.md"))
    assert inside["decidable"] is True
    assert [rule["id"] for rule in inside["via"]] == ["typo-fixes"]
    assert inside["expedient"] is False

    straddling = covers(env, repo, (repo, "docs/intro.md"), (repo, "src/main.py"))
    assert straddling["decidable"] is False
    [rule] = straddling["rules"]
    assert (rule["covers_all"], rule["uncovered"]) == (False, ["src/main.py"])


def test_covers_ignores_a_rule_that_is_new_stale_unknown_or_revoked(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE)
    env = Env(tmp_path)
    candidate = (repo, "docs/a.md")

    assert covers(env, repo, candidate)["decidable"] is False

    accept_all(env, repo, "typo-fixes")
    assert covers(env, repo, candidate)["decidable"] is True

    write(repo / "guidance.md", RULE.replace("typo and wording fixes", "all wording fixes"))
    assert covers(env, repo, candidate)["decidable"] is False

    write(repo / "guidance.md", RULE)
    assert env.change("revoke", repo, "guidance.md", "typo-fixes").returncode == 0
    assert covers(env, repo, candidate)["decidable"] is False


def test_covers_never_lets_a_rule_decide_a_guidance_file_or_a_file_that_defines_the_guardians_authority(
    tmp_path: Path,
) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE.replace("`docs/**`, `README.md`", "`**`"))
    write(repo / "notes" / "rules-of-thumb.md", "# notes\n")
    env = Env(tmp_path)
    accept_all(env, repo, "typo-fixes")

    assert covers(env, repo, (repo, "src/a.py"))["decidable"] is True

    excluded = [
        "guidance.md",
        "docs/guidance.md",
        "rules/decision-making.md",
        "claude/rules/decision-making.md",
        "project-management/guardian.md",
        "x/project-management/guardian.md",
        "commands/guardian.md",
        "claude/rules/disclosure.md",
        "claude/rules/guardian-requests.md",
        "notes/rules-of-thumb.md",
    ]
    for rel in excluded:
        result = covers(env, repo, (repo, "src/a.py"), (repo, rel), flags=("--extra", "notes/rules-of-thumb.md"))
        assert result["decidable"] is False, rel
        assert [c["path"] for c in result["candidates"] if c["excluded"]] == [rel], rel

    near_miss = covers(env, repo, (repo, "src/decision-making.md"), (repo, "myrules/disclosure.md"))
    assert near_miss["decidable"] is True


def test_covers_stops_when_only_a_rule_past_its_revisit_date_covers_the_fix_and_says_so(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", EXPEDIENT)
    env = Env(tmp_path)
    accept_all(env, repo, "quick-docs")

    before = covers(env, repo, (repo, "docs/a.md"), today="2026-05-31")
    assert (before["decidable"], before["expedient"]) == (True, True)

    due = covers(env, repo, (repo, "docs/a.md"), today="2026-06-01")
    assert due["decidable"] is False
    [rule] = due["rules"]
    assert (rule["state"], rule["active"], rule["covers_all"]) == ("past_revisit", False, True)
    assert any("no active accepted rule" in reason for reason in due["reasons"])
    assert any("revisit" in note for note in due["notes"])


def test_covers_reports_a_matching_binding_pin_and_it_blocks_the_decision(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE + "\n" + PIN.replace("`**`", "`pkg/**`"))
    env = Env(tmp_path)
    accept_all(env, repo, "typo-fixes")

    clear = covers(env, repo, (repo, "docs/a.md"))
    assert (clear["decidable"], clear["pins"]) == (True, [])

    pinned = covers(env, repo, (repo, "docs/a.md"), (repo, "pkg/go.mod"))
    assert pinned["decidable"] is False
    [pin] = pinned["pins"]
    assert (pin["id"], pin["topic"], pin["matched"]) == ("new-dependencies", "adding a dependency", ["pkg/go.mod"])

    only_pin = covers(env, repo, (repo, "pkg/go.mod"))
    assert [p["id"] for p in only_pin["pins"]] == ["new-dependencies"]


def test_a_malformed_pin_without_readable_paths_matches_every_path_in_its_checkout(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    other = make_repo(tmp_path / "other")
    write(repo / "guidance.md", "## Rule: ask\n\n- Topic: licensing\n- Verdict: always ask the user\n")
    env = Env(tmp_path)

    result = covers(env, [repo, other], (repo, "anything/at/all.md"), (other, "x.md"))

    assert [p["checkout"] for p in result["pins"]] == [str(repo)]


def test_covers_asks_when_the_ledger_sits_in_the_scratchpad_fallback_but_still_reports_pins(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE + "\n" + PIN)
    env = Env(tmp_path)
    accept_all(env, repo, "typo-fixes")

    result = covers(env, repo, (repo, "docs/a.md"), flags=("--fallback",))

    assert result["decidable"] is False
    assert any("scratchpad" in reason for reason in result["reasons"])
    assert [p["id"] for p in result["pins"]] == ["new-dependencies"]


def test_covers_marks_a_decision_expedient_only_when_every_covering_rule_is_expedient(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", EXPEDIENT + "\n" + RULE)
    env = Env(tmp_path)
    accept_all(env, repo, "quick-docs", "typo-fixes")

    both = covers(env, repo, (repo, "docs/a.md"), today=BEFORE_REVISIT)
    assert both["decidable"] is True
    assert sorted(rule["id"] for rule in both["via"]) == ["quick-docs", "typo-fixes"]
    assert (both["expedient"], both["mixed_expedient"]) == (False, True)

    only_expedient = covers(
        env, repo, (repo, "docs/a.md"), today=BEFORE_REVISIT, flags=("--rule", str(repo), "guidance.md", "quick-docs")
    )
    assert (only_expedient["expedient"], only_expedient["mixed_expedient"]) == (True, False)


def test_a_fix_across_checkouts_needs_a_rule_per_part_from_one_offer_and_one_precedent(tmp_path: Path) -> None:
    first = make_repo(tmp_path / "first")
    second = make_repo(tmp_path / "second")
    write(first / "guidance.md", RULE)
    write(second / "guidance.md", RULE)
    env = Env(tmp_path)
    candidates = ((first, "docs/a.md"), (second, "docs/b.md"))
    both = [first, second]

    assert env.change("accept", first, "guidance.md", "typo-fixes", "--offer", "O1", "--precedent", "P4").returncode == 0
    alone = covers(env, both, *candidates)
    assert alone["decidable"] is False
    assert any(str(second) in reason for reason in alone["reasons"])

    assert env.change("accept", second, "guidance.md", "typo-fixes", "--offer", "O2", "--precedent", "P4").returncode == 0
    unrelated = covers(env, both, *candidates)
    assert unrelated["decidable"] is False
    assert any("offer" in reason for reason in unrelated["reasons"])

    assert env.change("update", second, "guidance.md", "typo-fixes", "--offer", "O1").returncode == 0
    paired = covers(env, both, *candidates)
    assert paired["decidable"] is True
    assert {rule["checkout"] for rule in paired["via"]} == {str(first), str(second)}

    assert env.change("update", second, "guidance.md", "typo-fixes", "--precedent", "P9").returncode == 0
    other_precedent = covers(env, both, *candidates)
    assert other_precedent["decidable"] is False
    assert any("precedent" in reason for reason in other_precedent["reasons"])


def test_a_joint_decision_uses_the_unmarked_bar_when_only_some_of_its_rules_are_expedient(tmp_path: Path) -> None:
    first = make_repo(tmp_path / "first")
    second = make_repo(tmp_path / "second")
    write(first / "guidance.md", EXPEDIENT)
    write(second / "guidance.md", RULE)
    env = Env(tmp_path)
    for repo, rule in ((first, "quick-docs"), (second, "typo-fixes")):
        assert env.change("accept", repo, "guidance.md", rule, "--offer", "O1", "--precedent", "P1").returncode == 0

    result = covers(env, [first, second], (first, "docs/a.md"), (second, "docs/b.md"), today=BEFORE_REVISIT)

    assert (result["decidable"], result["expedient"]) == (True, False)


def test_covers_refuses_a_bad_candidate_a_foreign_checkout_and_an_unknown_rule_key(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    other = make_repo(tmp_path / "other")
    write(repo / "guidance.md", RULE)
    env = Env(tmp_path)

    for path in (("--path", str(repo), "/etc/passwd"), ("--path", str(repo), "../x.md"),
                 ("--path", str(other), "docs/a.md")):
        assert env.run("covers", "cas", *path, stdin=domain(repo)).returncode == 1, path

    assert env.run("covers", "cas", "--path", str(repo), "docs/a.md", "--rule", str(repo), "guidance.md", "nope",
                   stdin=domain(repo)).returncode == 1
    assert env.run("covers", "cas", stdin=domain(repo)).returncode == 1


def test_globs_follow_one_syntax_a_star_stays_in_a_directory_and_a_double_star_crosses_them(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    glob_rule = RULE.replace("`docs/**`, `README.md`", "`*.md`, `src/**/gen/*.py`, `lib/`, `a?.txt`")
    write(repo / "guidance.md", glob_rule)
    env = Env(tmp_path)
    accept_all(env, repo, "typo-fixes")

    cases = {
        "top.md": True,
        "docs/nested.md": False,
        "src/gen/a.py": True,
        "src/x/y/gen/a.py": True,
        "src/gen/deep/a.py": False,
        "lib/a/b/c.txt": True,
        "library/x.txt": False,
        "ab.txt": True,
        "abc.txt": False,
    }
    for rel, expected in cases.items():
        assert covers(env, repo, (repo, rel))["decidable"] is expected, rel


def test_pins_lists_each_binding_rule_with_the_fields_a_work_queue_run_takes(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    other = make_repo(tmp_path / "other")
    write(repo / "guidance.md", RULE + "\n" + PIN.replace("`**`", "`pkg/**`, `go.mod`"))
    write(other / "guidance.md", PIN.replace("new-dependencies", "licensing").replace("adding a dependency", "licenses"))
    env = Env(tmp_path)
    accept_all(env, repo, "typo-fixes")
    out = tmp_path / "scratch" / "pins.json"

    result = env.json("pins", "cas", "--out", str(out), stdin=domain([repo, other]))

    pins = json.loads(out.read_text())
    assert result == {"path": str(out), "count": 2}
    assert sorted(pins, key=lambda p: p["rule_id"]) == [
        {"rule_id": "licensing", "file": "guidance.md", "checkout": str(other), "topic": "licenses", "paths": ["**"]},
        {"rule_id": "new-dependencies", "file": "guidance.md", "checkout": str(repo), "topic": "adding a dependency",
         "paths": ["pkg/**", "go.mod"]},
    ]

    printed = env.json("pins", "cas", stdin=domain([repo]))
    assert [pin["rule_id"] for pin in printed] == ["new-dependencies"]


def test_pins_leaves_out_a_revoked_pin_and_covers_a_malformed_one_with_its_whole_checkout(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", PIN + "\n## Rule: ask\n\n- Topic: licensing\n- Verdict: always ask the user\n")
    env = Env(tmp_path)

    pins = {pin["rule_id"]: pin for pin in env.json("pins", "cas", stdin=domain(repo))}
    assert pins["ask"]["paths"] == ["**"]
    assert set(pins) == {"ask", "new-dependencies"}

    assert env.change("revoke", repo, "guidance.md", "new-dependencies").returncode == 0
    assert [pin["rule_id"] for pin in env.json("pins", "cas", stdin=domain(repo))] == ["ask"]


def test_a_rule_past_its_revisit_date_only_informs_and_never_blocks_another_rule_that_covers_the_fix(
    tmp_path: Path,
) -> None:
    repo = make_repo(tmp_path / "code")
    src_rule = RULE.replace("typo-fixes", "src-fixes").replace("`docs/**`, `README.md`", "`src/**`")
    write(repo / "guidance.md", EXPEDIENT + "\n" + src_rule)
    env = Env(tmp_path)
    accept_all(env, repo, "quick-docs", "src-fixes")
    after = "2026-06-01"

    elsewhere = covers(env, repo, (repo, "src/a.py"), today=after)
    assert elsewhere["decidable"] is True
    assert [rule["id"] for rule in elsewhere["via"]] == ["src-fixes"]
    assert elsewhere["notes"] == []

    docs_only = covers(env, repo, (repo, "docs/a.md"), today=after)
    assert docs_only["decidable"] is False
    assert any("no active accepted rule" in reason for reason in docs_only["reasons"])
    assert any("quick-docs" in note and "revisit" in note for note in docs_only["notes"])

    both = RULE.replace("`docs/**`, `README.md`", "`docs/**`")
    write(repo / "guidance.md", EXPEDIENT + "\n" + both)
    accept_all(env, repo, "typo-fixes")
    covered = covers(env, repo, (repo, "docs/a.md"), today=after)
    assert covered["decidable"] is True
    assert [rule["id"] for rule in covered["via"]] == ["typo-fixes"]
    assert any("quick-docs" in note for note in covered["notes"])


def test_excluded_files_match_whatever_the_case_and_through_a_symlink(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "code")
    write(repo / "guidance.md", RULE.replace("`docs/**`, `README.md`", "`**`"))
    write(repo / "rules" / "decision-making.md", "# authority\n")
    (repo / "src").mkdir()
    (repo / "src" / "alias.md").symlink_to(repo / "rules" / "decision-making.md")
    (repo / "docs").mkdir()
    (repo / "docs" / "loop.md").symlink_to(repo / "guidance.md")
    env = Env(tmp_path)
    accept_all(env, repo, "typo-fixes")

    for rel in ("Guidance.md", "docs/GUIDANCE.MD", "Rules/Decision-Making.md", "x/PROJECT-MANAGEMENT/Guardian.md",
                "src/alias.md", "docs/loop.md"):
        result = covers(env, repo, (repo, rel))
        assert result["decidable"] is False, rel
        assert [c["path"] for c in result["candidates"] if c["excluded"]] == [rel], rel

    assert covers(env, repo, (repo, "src/plain.py"))["decidable"] is True


def test_every_option_a_subcommand_takes_appears_in_its_usage_line() -> None:
    doc_lines = (ast.get_docstring(ast.parse(SCRIPT.read_text()), clean=False) or "").splitlines()

    usage: dict[str, str] = {}
    current = ""
    for line in doc_lines:
        match = re.match(r"    python3 guardian_rules\.py (\w+)", line)
        if match:
            current = match.group(1)
            usage[current] = line
        elif current and line.startswith("        "):
            usage[current] += " " + line.strip()
        else:
            current = ""

    for command in ("scan", "status", "covers", "pins", "hash", "accept", "update", "revoke"):
        help_text = subprocess.run(
            [sys.executable, str(SCRIPT), command, "--help"], capture_output=True, text=True, check=True,
        ).stdout
        flags = set(re.findall(r"--[a-z][a-z-]*", help_text)) - {"--help"}
        missing = {flag for flag in flags if flag not in usage[command]}

        assert not missing, f"{command} takes {sorted(missing)}, which its usage line omits"
