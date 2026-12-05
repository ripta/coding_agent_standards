"""Tests for html_deck.py: theme validation, the slide checks, and the build.

Run: uv run --with pytest pytest claude/skills/presentation
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent

_spec = importlib.util.spec_from_file_location("presentation_html_deck", HERE / "html_deck.py")
deck = importlib.util.module_from_spec(_spec)

# Dataclasses resolve their string annotations through sys.modules, so the module must be registered before it runs.
sys.modules[_spec.name] = deck
_spec.loader.exec_module(deck)

GOOD_THEME = json.loads((HERE / "html" / "themes" / "default.json").read_text())

NOTE = '<aside class="notes">- a point</aside>'


@pytest.fixture(autouse=True)
def no_saved_themes(tmp_path_factory, monkeypatch):
    # A theme the user saved on this machine must not change what these tests resolve.
    monkeypatch.setattr(deck, "SAVED_THEMES", tmp_path_factory.mktemp("no-saved-themes"))


def slide(frame: str, notes: str = NOTE, attrs: str = "") -> str:
    return f"<section{attrs}>\n  <div class=\"frame\">{frame}</div>\n  {notes}\n</section>\n"


def check(text: str, tmp_path: Path, notes: str | None = None):
    report, _, _ = deck.check_deck(text, tmp_path, notes)
    return report


def messages(report) -> str:
    return "\n".join(report.lines)


# -- themes ---------------------------------------------------------------------------------------------------------


def test_every_bundled_theme_is_valid() -> None:
    for path in (HERE / "html" / "themes").glob("*.json"):
        problems = deck.validate_theme(json.loads(path.read_text()))
        assert problems.errors == [], f"{path.name}: {problems.errors}"


def test_a_color_that_could_break_out_of_the_style_block_is_rejected() -> None:
    # Theme values land inside <style>. A value that closes the rule could inject markup into every deck built with it.
    theme = json.loads(json.dumps(GOOD_THEME))
    theme["colors"]["accent"] = "red;}</style><script>alert(1)</script>"

    problems = deck.validate_theme(theme)

    assert any("colors.accent" in e for e in problems.errors)


def test_a_font_stack_with_css_syntax_is_rejected() -> None:
    theme = json.loads(json.dumps(GOOD_THEME))
    theme["fonts"]["body"] = "Inter; } body { display: none"

    assert any("fonts.body" in e for e in deck.validate_theme(theme).errors)


def test_only_google_fonts_stylesheets_are_accepted() -> None:
    theme = json.loads(json.dumps(GOOD_THEME))
    theme["fonts"]["stylesheets"] = ["https://example.com/fonts.css"]

    assert any("stylesheets" in e for e in deck.validate_theme(theme).errors)


def test_low_contrast_text_is_an_error() -> None:
    theme = json.loads(json.dumps(GOOD_THEME))
    theme["colors"]["text"] = theme["colors"]["bg"]

    assert any("text on bg" in e for e in deck.validate_theme(theme).errors)


def test_contrast_reads_hex_rgb_and_oklch_alike() -> None:
    # Black on white is 21:1 by WCAG's definition, whichever syntax names the two colors.
    assert deck.contrast("#000", "#ffffff") == pytest.approx(21, abs=0.01)
    assert deck.contrast("rgb(0 0 0)", "rgb(255, 255, 255)") == pytest.approx(21, abs=0.01)
    assert deck.contrast("oklch(0 0 0)", "oklch(100% 0 0)") == pytest.approx(21, abs=0.05)
    assert deck.contrast("hsl(0 0% 0%)", "#fff") is None


def test_a_saved_theme_shadows_a_builtin_with_the_same_name(tmp_path, monkeypatch) -> None:
    saved = tmp_path / "saved"
    saved.mkdir()
    (saved / "default.json").write_text(json.dumps(GOOD_THEME))
    monkeypatch.setattr(deck, "SAVED_THEMES", saved)

    assert deck.resolve_theme("default") == saved / "default.json"


# -- the slide checks ---------------------------------------------------------------------------------------------


def test_a_clean_deck_has_no_findings(tmp_path) -> None:
    text = slide('<h2 class="h1 anim">A claim</h2><p class="body step">Then this.</p>')

    report = check(text, tmp_path)

    assert (report.errors, report.warnings) == (0, 0), messages(report)


@pytest.mark.parametrize("frame, expected", [
    ('<script>alert(1)</script>', "<script> is not allowed"),
    ('<p class="body" onclick="x()">Hi</p>', "onclick handler"),
    ('<img src="https://example.com/a.png" alt="">', "is remote"),
    ('<img src="../elsewhere.png" alt="">', "must point inside assets/"),
    ('<img src="assets/missing.png" alt="">', "does not exist"),
    ('<div class="huge" data-count="101">100</div>', "shows '100'"),
    ('<div class="huge" data-count="lots">lots</div>', "is not a number"),
])
def test_errors_that_break_the_deck(tmp_path, frame, expected) -> None:
    report = check(slide(frame), tmp_path)

    assert report.errors >= 1
    assert expected in messages(report)


def test_markup_outside_a_slide_is_an_error(tmp_path) -> None:
    report = check("<p>loose</p>\n" + slide('<h2 class="h1">A</h2>'), tmp_path)

    assert "outside a slide" in messages(report)


def test_a_slide_needs_exactly_one_frame(tmp_path) -> None:
    report = check('<section><div class="frame"></div><div class="frame"></div></section>', tmp_path)

    assert "exactly one .frame" in messages(report)


def test_an_unknown_class_warns(tmp_path) -> None:
    report = check(slide('<p class="body sparkle">Hi</p>'), tmp_path)

    assert "class 'sparkle'" in messages(report)


def test_a_layout_style_warns_but_stagger_properties_pass(tmp_path) -> None:
    report = check(slide('<p class="body anim" style="--d:2">Hi</p><p class="body" style="color:red">Red</p>'),
                   tmp_path)

    assert report.warnings == 1
    assert "inline style 'color'" in messages(report)


def test_density_limits_apply_to_main_slides_only(tmp_path) -> None:
    long = " ".join(["word"] * 60)
    main = slide(f'<p class="body">{long}</p>')
    appendix = slide('<h2 class="h1">Appendix</h2>', notes="", attrs=" data-appendix data-divider")
    detail = slide(f'<p class="body">{long}</p>', notes="")

    report = check(main + appendix + detail, tmp_path)

    assert report.warnings == 1
    assert "slide 1: 60 words" in messages(report)


def test_steps_inside_the_appendix_warn(tmp_path) -> None:
    text = slide('<h2 class="h1">Appendix</h2>', notes="", attrs=" data-appendix") + \
        slide('<p class="body step">Late</p>', notes="")

    assert "never pause inside the appendix" in messages(check(text, tmp_path))


def test_a_main_slide_without_notes_warns_unless_it_is_a_divider(tmp_path) -> None:
    text = slide('<h2 class="h1">Part one</h2>', notes="", attrs=" data-divider") + \
        slide('<h2 class="h1">A claim</h2>', notes="")

    report = check(text, tmp_path)

    assert report.warnings == 1
    assert "slide 2 has no speaker note" in messages(report)


def test_checklist_notes_follow_the_checklist_limits(tmp_path) -> None:
    notes = '<aside class="notes">' + "\n".join(f"- point {n}" for n in range(7)) + "</aside>"

    report = check(slide('<h2 class="h1">A</h2>', notes=notes), tmp_path, notes="checklist")

    assert "checklist note has 7 items" in messages(report)


def test_every_class_html_md_documents_exists_in_the_engine() -> None:
    # html.md is the authoring contract. A class it teaches that engine.css does not style renders as plain text.
    doc = (HERE / "html.md").read_text()
    documented = set()
    for attr in re.findall(r'class="([^"]+)"', doc):
        documented |= set(attr.split())

    assert documented, "html.md should show its vocabulary in class= examples"
    assert documented - deck.engine_classes() == set()


# -- the build ----------------------------------------------------------------------------------------------------


def write_deck(tmp_path: Path, body: str) -> Path:
    (tmp_path / "assets").mkdir(exist_ok=True)
    path = tmp_path / "slides.html"
    path.write_text(body)
    return path


def test_the_build_is_one_self_contained_file(tmp_path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "dot.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    slides = write_deck(tmp_path, slide('<figure class="figure"><img src="assets/dot.svg" alt="A dot"></figure>'))

    assert deck.main(["build", str(slides), "--theme", "default", "--title", "T"]) == 0

    out = (tmp_path / "deck.html").read_text()
    assert 'src="data:image/svg+xml;base64,' in out
    assert "assets/dot.svg" not in out
    assert "function createPosition" in out
    assert "--deck-accent:" in out
    assert "@@" not in out


def test_a_placeholder_inside_a_slide_is_left_alone(tmp_path) -> None:
    # The template is filled in one pass. Text in a slide that looks like a placeholder must not pull in the engine.
    slides = write_deck(tmp_path, slide('<p class="body">Literally @@engine_js@@</p>'))

    html = deck.build(slides, GOOD_THEME, "T", "en")

    assert "Literally @@engine_js@@" in html


def test_the_title_is_escaped(tmp_path) -> None:
    slides = write_deck(tmp_path, slide('<h2 class="h1">A</h2>'))

    html = deck.build(slides, GOOD_THEME, "<b>Q&A</b>", "en")

    assert "<title>&lt;b&gt;Q&amp;A&lt;/b&gt;</title>" in html


def test_a_deck_with_errors_is_not_built(tmp_path) -> None:
    slides = write_deck(tmp_path, slide("<script></script>"))

    assert deck.main(["build", str(slides), "--theme", "default", "--title", "T"]) == 1
    assert not (tmp_path / "deck.html").exists()


def test_a_rebuild_replaces_its_own_output_but_not_another_file(tmp_path) -> None:
    slides = write_deck(tmp_path, slide('<h2 class="h1">A</h2>'))
    out = tmp_path / "deck.html"

    assert deck.main(["build", str(slides), "--theme", "default", "--title", "T"]) == 0
    assert deck.main(["build", str(slides), "--theme", "default", "--title", "T2"]) == 0
    assert "<title>T2</title>" in out.read_text()

    out.write_text("<p>someone's own page</p>")
    assert deck.main(["build", str(slides), "--theme", "default", "--title", "T"]) == 1
    assert out.read_text() == "<p>someone's own page</p>"
