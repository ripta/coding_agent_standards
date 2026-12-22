"""Tests for mediawiki2md.py. Run: uv run --with pytest pytest claude/scripts/test_mediawiki2md.py

The end-to-end test needs pandoc and fails when it is missing, as `make test-plugin` does for the
claude CLI. A skip would let a machine without pandoc report a green run that never exercised the
stage postprocess() exists to clean up.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import mediawiki2md as m  # noqa: E402

SCRIPT = Path(__file__).parent / "mediawiki2md.py"

PAGE = """'''Cache admission''' decides which items enter a cache.{{citation needed}}

{{Short description|An example page}}
{{Hatnote|This banner is page chrome.}}

== Policies ==

Admission differs from [[Cache replacement policies|eviction]]. {{highlight|Admit rarely}} and
{{em|evict cheaply}}. See [[Bloom filter]].

{{collapse top|Worked example}}
A sketch keeps counts.
{{collapse bottom}}

Keep <nowiki>{{literal}}</nowiki> as typed, and {{=}} stays an equals sign.

[[File:Diagram.png|thumb|A [bracketed] caption]]

Studies agree.<ref>{{cite journal |last1=Doe |first1=Jane |date=2020 |title=Admission Policies |journal=Example Journal |doi=10.1000/xyz}}</ref>

== References ==
<references />
"""


def test_preprocess_expands_content_templates_and_drops_chrome():
    text, dropped, leftover = m.preprocess(PAGE)
    assert "'''Admit rarely'''" in text
    assert "''evict cheaply''" in text
    assert "<blockquote>'''Worked example'''" in text
    assert "[https://en.wikipedia.org/wiki/Cache_replacement_policies eviction]" in text
    assert "[https://en.wikipedia.org/wiki/Bloom_filter Bloom filter]" in text
    assert "Doe, Jane. (2020)" in text
    assert "[https://doi.org/10.1000/xyz doi:10.1000/xyz]" in text
    assert "<nowiki>{{literal}}</nowiki>" in text
    assert "&#61;" in text
    assert "Diagram.png" not in text
    assert dropped == {"short description": 1, "hatnote": 1}
    assert leftover == []


def test_preprocess_repairs_malformed_self_closing_ref():
    text, _, _ = m.preprocess('a<ref name="x /> b')
    assert '<ref name="x" />' in text


def test_postprocess_fixes_pandoc_artifacts():
    md = m.postprocess("[<doi:10.1/x>](https://doi.org/10.1/x) &#61; &#123;\n<references />\n[^1]:\n\n\n\n\nend\n")
    assert md == "[doi:10.1/x](https://doi.org/10.1/x) = {\n[^1]: *(citation did not survive conversion)*\n\n\nend\n"


def test_postprocess_empty_footnote_keeps_the_next_paragraph_apart():
    """A greedy match across newlines would fold the next paragraph into the footnote."""
    assert m.postprocess("[^1]:\n\nNext paragraph.\n") == (
        "[^1]: *(citation did not survive conversion)*\n\nNext paragraph.\n")


def test_end_to_end_through_pandoc(tmp_path):
    assert shutil.which("pandoc"), "pandoc not found on PATH; install it, such as with `brew install pandoc`"
    src, out = tmp_path / "page.mediawiki", tmp_path / "page.md"
    src.write_text(PAGE, encoding="utf-8")
    run = subprocess.run([sys.executable, str(SCRIPT), str(src), str(out)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    md = out.read_text(encoding="utf-8")
    assert "**Admit rarely**" in md
    assert "[eviction](https://en.wikipedia.org/wiki/Cache_replacement_policies)" in md
    assert "[doi:10.1000/xyz](https://doi.org/10.1000/xyz)" in md
    assert "{{literal}}" in md
    assert "&#" not in md
    assert "<references" not in md
    assert "hatnote" in run.stderr


def test_usage_error_exits_2():
    run = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)
    assert run.returncode == 2
    assert "mediawiki2md.py INPUT.mediawiki OUTPUT.md" in run.stderr


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_help_prints_the_usage_and_succeeds(flag):
    run = subprocess.run([sys.executable, str(SCRIPT), flag], capture_output=True, text=True)
    assert run.returncode == 0
    assert "mediawiki2md.py INPUT.mediawiki OUTPUT.md" in run.stdout
    assert run.stderr == ""


def test_missing_pandoc_says_how_to_fix(tmp_path, monkeypatch):
    monkeypatch.setattr(m.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit) as e:
        m.main([str(tmp_path / "in"), str(tmp_path / "out")])
    assert "pandoc not found" in str(e.value)
