#!/usr/bin/env python3
"""Build, check, and theme HTML decks for the presentation skill.

An HTML deck has a source, `slides.html`, which holds only `<section>` slides in the vocabulary `html.md` defines. The
build wraps those slides in `html/template.html`, inlines the engine, the theme's tokens, and every local image, and
writes one self-contained `deck.html`.

Usage:
  html_deck.py themes
  html_deck.py theme-check <theme>
  html_deck.py check <slides.html> [--notes checklist|script]
  html_deck.py build <slides.html> --theme <theme> --title TITLE [--lang en] [--out deck.html] [--force]

A theme is a saved name, a built-in name, or a path to a theme JSON file. `themes` lists every theme it can find, as
JSON. `check` and `build` exit 1 when the deck has an error, and `theme-check` exits 1 when the theme has one.
"""

from __future__ import annotations

import argparse
import base64
import html
import importlib.util
import json
import math
import mimetypes
import re
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE_DIR = HERE / "html"
BUILTIN_THEMES = ENGINE_DIR / "themes"
SAVED_THEMES = Path.home() / ".config" / "coding_agent_standards" / "presentation-themes"


# The presenterm checker owns the density limits both formats share. Other skills ship a check.py too, so it loads
# under its own module name instead of through sys.path.
_md_spec = importlib.util.spec_from_file_location("presentation_md_check", HERE / "check.py")
md_check = importlib.util.module_from_spec(_md_spec)
sys.modules[_md_spec.name] = md_check
_md_spec.loader.exec_module(md_check)

GENERATOR = "coding-standards presentation, html_deck.py"

COLOR_KEYS = ("ink", "bg", "bg_glow", "deep", "text", "muted", "accent", "accent_2", "danger", "alt_bg", "alt_text",
              "alt_accent")
FONT_KEYS = ("display", "body", "mono")

# Each pair is a foreground, a background, and the contrast WCAG 2.2 AA asks of it. Body text needs 4.5:1. Accents
# mark large text or a single word, so they need 3:1.
CONTRAST_PAIRS = (
    ("text", "bg", 4.5),
    ("muted", "bg", 4.5),
    ("text", "deep", 4.5),
    ("accent", "bg", 3.0),
    ("accent_2", "bg", 3.0),
    ("danger", "bg", 3.0),
    ("alt_text", "alt_bg", 4.5),
    ("alt_accent", "alt_bg", 3.0),
)

# A theme value lands inside a <style> block, so only plain color and font syntax may pass. Anything else could close
# the rule or the block.
HEX_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
FUNC_COLOR = re.compile(r"^(?:rgb|rgba|hsl|hsla|oklch|oklab|lab|lch)\([0-9.%\s,/a-z+-]*\)$")
FONT_STACK = re.compile(r"""^[A-Za-z0-9 ,"'_-]+$""")
FONT_STYLESHEET = re.compile(r"^https://fonts\.googleapis\.com/css2\?[A-Za-z0-9_.,:;@&=+%-]+$")
LANG = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*$")

# The only inline style a slide may set: the custom properties the engine reads for stagger, columns, and splits.
STYLE_PROPS = {"--d", "--cols", "--split"}

FORBIDDEN_TAGS = {"script", "style", "link", "iframe", "object", "embed", "base", "meta", "form"}
VOID_TAGS = {"area", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

# Classes the skill's markup uses that engine.css styles only through a parent or the engine, not by name.
ENGINE_CLASSES = {"notes"}


# -- themes ---------------------------------------------------------------------------------------------------------


@dataclass
class Problems:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def theme_paths() -> list[tuple[str, Path]]:
    """Every theme file, saved ones first. A saved theme shadows a built-in one with the same name."""
    found = []
    seen = set()

    for source, directory in (("saved", SAVED_THEMES), ("builtin", BUILTIN_THEMES)):
        if not directory.is_dir():
            continue

        for path in sorted(directory.glob("*.json")):
            if path.stem in seen:
                continue

            seen.add(path.stem)
            found.append((source, path))

    return found


def resolve_theme(ref: str) -> Path | None:
    path = Path(ref).expanduser()
    if path.suffix == ".json" and path.is_file():
        return path

    for _, candidate in theme_paths():
        if candidate.stem == ref:
            return candidate

    return None


def srgb_channel_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def parse_number(text: str, percent_scale: float) -> float:
    text = text.strip()
    if text.endswith("%"):
        return float(text[:-1]) / 100 * percent_scale
    return float(text)


def linear_rgb(value: str) -> tuple[float, float, float] | None:
    """Linear sRGB for a hex, rgb(), or oklch() color. None for a syntax this checker cannot convert."""
    value = value.strip()

    if HEX_COLOR.match(value):
        digits = value[1:]
        if len(digits) in (3, 4):
            digits = "".join(ch * 2 for ch in digits)
        rgb = [int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        return tuple(srgb_channel_to_linear(c) for c in rgb)

    m = re.match(r"^rgba?\(([^)]*)\)$", value)
    if m:
        parts = re.split(r"[\s,/]+", m.group(1).strip())
        if len(parts) < 3:
            return None
        rgb = [min(1.0, max(0.0, parse_number(p, 255) / 255)) for p in parts[:3]]
        return tuple(srgb_channel_to_linear(c) for c in rgb)

    m = re.match(r"^oklch\(([^)]*)\)$", value)
    if m:
        parts = re.split(r"[\s/]+", m.group(1).strip())
        if len(parts) < 3:
            return None

        lightness = parse_number(parts[0], 1.0)
        chroma = parse_number(parts[1], 0.4)
        hue = math.radians(float(parts[2].replace("deg", "")))
        a = chroma * math.cos(hue)
        b = chroma * math.sin(hue)

        # OKLab to linear sRGB, from Björn Ottosson's reference: https://bottosson.github.io/posts/oklab/
        l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
        m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
        s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3

        rgb = (
            4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
            -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
            -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
        )
        return tuple(min(1.0, max(0.0, c)) for c in rgb)

    return None


def contrast(fg: str, bg: str) -> float | None:
    a = linear_rgb(fg)
    b = linear_rgb(bg)
    if a is None or b is None:
        return None

    def luminance(c):
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def validate_theme(theme: object) -> Problems:
    p = Problems()

    if not isinstance(theme, dict):
        p.errors.append("a theme is a JSON object")
        return p

    for key in ("name", "description"):
        if not isinstance(theme.get(key), str) or not theme.get(key, "").strip():
            p.errors.append(f"'{key}' must be a non-empty string")

    colors = theme.get("colors")
    if not isinstance(colors, dict):
        p.errors.append("'colors' must be an object")
        colors = {}

    for key in COLOR_KEYS:
        value = colors.get(key)
        if not isinstance(value, str) or not (HEX_COLOR.match(value.strip()) or FUNC_COLOR.match(value.strip())):
            p.errors.append(f"colors.{key} must be a hex color or a CSS color function, got {value!r}")

    for key in sorted(set(colors) - set(COLOR_KEYS)):
        p.warnings.append(f"colors.{key} is not a theme color; the engine ignores it")

    fonts = theme.get("fonts")
    if not isinstance(fonts, dict):
        p.errors.append("'fonts' must be an object")
        fonts = {}

    for key in FONT_KEYS:
        value = fonts.get(key)
        if not isinstance(value, str) or not FONT_STACK.match(value):
            p.errors.append(f"fonts.{key} must be a font stack of names, commas, and quotes, got {value!r}")

    sheets = fonts.get("stylesheets", [])
    if not isinstance(sheets, list):
        p.errors.append("fonts.stylesheets must be a list of URLs")
        sheets = []

    for url in sheets:
        if not isinstance(url, str) or not FONT_STYLESHEET.match(url):
            p.errors.append(f"fonts.stylesheets entry {url!r} must be a https://fonts.googleapis.com/css2? URL")

    if sheets:
        p.warnings.append("the theme loads fonts from Google Fonts, so the deck falls back to its font stack offline")

    if not p.errors:
        for fg, bg, floor in CONTRAST_PAIRS:
            ratio = contrast(colors[fg], colors[bg])
            if ratio is None:
                p.warnings.append(f"contrast of {fg} on {bg} is unchecked; write them as hex, rgb(), or oklch()")
            elif ratio < floor:
                p.errors.append(f"{fg} on {bg} has contrast {ratio:.2f}:1, below {floor}:1")

    return p


def load_theme(ref: str) -> tuple[dict | None, Path | None, Problems]:
    path = resolve_theme(ref)
    if path is None:
        p = Problems()
        p.errors.append(f"no theme named {ref!r}; run `html_deck.py themes` to list them")
        return None, None, p

    try:
        theme = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        p = Problems()
        p.errors.append(f"{path}: {exc}")
        return None, path, p

    return theme, path, validate_theme(theme)


def theme_css(theme: dict) -> str:
    lines = [":root {"]
    for key in COLOR_KEYS:
        lines.append(f"  --deck-{key.replace('_', '-')}: {theme['colors'][key].strip()};")
    for key in FONT_KEYS:
        lines.append(f"  --deck-font-{key}: {theme['fonts'][key]};")
    lines.append("}")
    return "\n".join(lines)


def font_links(theme: dict) -> str:
    sheets = theme["fonts"].get("stylesheets", [])
    if not sheets:
        return ""

    links = ['<link rel="preconnect" href="https://fonts.googleapis.com">',
             '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>']
    links += [f'<link rel="stylesheet" href="{html.escape(url)}">' for url in sheets]
    return "\n".join(links)


# -- the slide source ---------------------------------------------------------------------------------------------


@dataclass
class Node:
    tag: str
    attrs: dict
    line: int
    children: list = field(default_factory=list)
    parent: "Node | None" = None

    @property
    def classes(self) -> set[str]:
        return set((self.attrs.get("class") or "").split())

    def walk(self):
        for child in self.children:
            if isinstance(child, Node):
                yield child
                yield from child.walk()

    def text(self, skip=lambda node: False) -> str:
        parts = []
        for child in self.children:
            if isinstance(child, Node):
                if not skip(child):
                    parts.append(child.text(skip))
            else:
                parts.append(child)
        return " ".join(parts)


class TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, 0)
        self.stack = [self.root]
        self.problems = []

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.getpos()[0], parent=self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.getpos()[0], parent=self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        if tag in VOID_TAGS:
            return

        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                for unclosed in self.stack[i + 1:]:
                    self.problems.append((unclosed.line, f"<{unclosed.tag}> is never closed"))
                del self.stack[i:]
                return

        self.problems.append((self.getpos()[0], f"</{tag}> closes nothing"))

    def handle_data(self, data):
        if data.strip():
            self.stack[-1].children.append(data.strip())


def parse_slides(text: str) -> tuple[Node, list]:
    builder = TreeBuilder()
    builder.feed(text)
    builder.close()

    problems = list(builder.problems)
    for unclosed in builder.stack[1:]:
        problems.append((unclosed.line, f"<{unclosed.tag}> is never closed"))

    return builder.root, problems


def engine_classes() -> set[str]:
    css = (ENGINE_DIR / "engine.css").read_text()
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return set(re.findall(r"\.([a-zA-Z][a-zA-Z0-9_-]*)", css)) | ENGINE_CLASSES


@dataclass
class Report:
    errors: int = 0
    warnings: int = 0
    lines: list = field(default_factory=list)

    def error(self, line, msg):
        self.errors += 1
        self.lines.append(f"error: line {line}: {msg}")

    def warn(self, line, msg):
        self.warnings += 1
        self.lines.append(f"warning: line {line}: {msg}")


def is_notes(node: Node) -> bool:
    return node.tag == "aside" and "notes" in node.classes


def check_style_attr(node: Node, label: str, report: Report) -> None:
    style = node.attrs.get("style")
    if style is None:
        return

    for decl in filter(None, (d.strip() for d in style.split(";"))):
        prop = decl.split(":", 1)[0].strip()
        if prop not in STYLE_PROPS:
            report.warn(node.line, f"{label}: inline style '{prop}' bypasses the theme; use a class from html.md, "
                                   f"or only {', '.join(sorted(STYLE_PROPS))}")


def check_media(node: Node, label: str, deck_dir: Path, report: Report) -> None:
    """Media must be local so the build can inline it. A link may point anywhere, since it loads nothing."""
    if "srcset" in node.attrs:
        report.error(node.line, f"{label}: srcset cannot be inlined; use one src")

    for attr in ("src", "poster"):
        value = node.attrs.get(attr)
        if not value:
            continue

        if re.match(r"^[a-z][a-z0-9+.-]*:", value, re.I) or value.startswith("//"):
            report.error(node.line, f"{label}: {attr}={value!r} is remote; copy the file into assets/ so the deck "
                                    f"stays one file")
            continue

        target = (deck_dir / value).resolve()
        assets = (deck_dir / "assets").resolve()
        if assets not in target.parents:
            report.error(node.line, f"{label}: {attr}={value!r} must point inside assets/")
        elif not target.is_file():
            report.error(node.line, f"{label}: {attr}={value!r} does not exist")


def check_density(frame: Node, label: str, report: Report) -> None:
    def skip(node):
        return node.tag in ("table", "pre", "svg") or "code" in node.classes or is_notes(node)

    words = len(frame.text(skip).split())
    if words > md_check.MAX_BODY_WORDS:
        report.warn(frame.line, f"{label}: {words} words of body text (limit {md_check.MAX_BODY_WORDS})")

    for lst in (n for n in frame.walk() if n.tag in ("ul", "ol")):
        items = [n for n in lst.children if isinstance(n, Node) and n.tag == "li"]
        if len(items) > md_check.MAX_BULLETS:
            report.warn(lst.line, f"{label}: {len(items)} bullets (limit {md_check.MAX_BULLETS})")
        for item in items:
            text = " ".join(item.text().split())
            if len(text) > md_check.MAX_BULLET_CHARS:
                report.warn(item.line, f"{label}: bullet is {len(text)} characters "
                                       f"(limit {md_check.MAX_BULLET_CHARS})")

    for table in (n for n in frame.walk() if n.tag == "table"):
        rows = [n for n in table.walk() if n.tag == "tr"]
        body_rows = [r for r in rows if not any(isinstance(c, Node) and c.tag == "th" for c in r.children)]
        cols = max((len([c for c in r.children if isinstance(c, Node) and c.tag in ("td", "th")]) for r in rows),
                   default=0)
        if len(body_rows) > md_check.MAX_TABLE_ROWS:
            report.warn(table.line, f"{label}: table has {len(body_rows)} rows (limit {md_check.MAX_TABLE_ROWS})")
        if cols > md_check.MAX_TABLE_COLS:
            report.warn(table.line, f"{label}: table has {cols} columns (limit {md_check.MAX_TABLE_COLS})")

    for code in (n for n in frame.walk() if "code" in n.classes):
        count = len([ln for ln in raw_text(code).splitlines() if ln.strip()])
        if count > md_check.MAX_CODE_LINES:
            report.warn(code.line, f"{label}: code block has {count} lines (limit {md_check.MAX_CODE_LINES})")


def raw_text(node: Node) -> str:
    parts = []
    for child in node.children:
        parts.append(raw_text(child) if isinstance(child, Node) else child)
    return "\n".join(parts)


def check_notes(notes: Node, label: str, style: str | None, report: Report) -> None:
    if style != "checklist":
        return

    items = [ln.strip().lstrip("-*").strip() for ln in raw_text(notes).splitlines() if ln.strip()]
    if len(items) > md_check.MAX_CHECKLIST_BULLETS:
        report.warn(notes.line, f"{label}: checklist note has {len(items)} items "
                                f"(limit {md_check.MAX_CHECKLIST_BULLETS})")
    for item in items:
        n = len(item.split())
        if n > md_check.MAX_CHECKLIST_WORDS:
            report.warn(notes.line, f"{label}: checklist item has {n} words (limit {md_check.MAX_CHECKLIST_WORDS})")


def check_deck(text: str, deck_dir: Path, notes_style: str | None = None) -> tuple[Report, int, int]:
    """Returns the report, the number of slides, and the number of main slides before the appendix."""
    report = Report()
    root, problems = parse_slides(text)
    known = engine_classes()

    for line, msg in problems:
        report.error(line, msg)

    sections = []
    for child in root.children:
        if isinstance(child, Node) and child.tag == "section":
            sections.append(child)
        elif isinstance(child, Node):
            report.error(child.line, f"<{child.tag}> sits outside a slide; the source holds only <section> slides")
        else:
            report.error(0, f"text outside a slide: {child[:40]!r}")

    if not sections:
        report.error(1, "no <section> slides")

    appendix_at = None

    for number, section in enumerate(sections, 1):
        label = f"slide {number}"

        if appendix_at is None and "data-appendix" in section.attrs:
            appendix_at = number
        in_appendix = appendix_at is not None

        frames = [c for c in section.children if isinstance(c, Node) and "frame" in c.classes]
        notes = [c for c in section.children if isinstance(c, Node) and is_notes(c)]
        others = [c for c in section.children if c not in frames and c not in notes]

        if len(frames) != 1:
            report.error(section.line, f"{label}: a slide holds exactly one .frame, found {len(frames)}")
        for other in others:
            what = f"<{other.tag}>" if isinstance(other, Node) else "text"
            report.error(getattr(other, "line", section.line), f"{label}: {what} beside the .frame; put it inside")
        if len(notes) > 1:
            report.error(section.line, f"{label}: more than one speaker note")

        for node in section.walk():
            if node.tag in FORBIDDEN_TAGS:
                report.error(node.line, f"{label}: <{node.tag}> is not allowed; the engine and the theme own "
                                        f"behavior and style")

            for attr in node.attrs:
                if attr.lower().startswith("on"):
                    report.error(node.line, f"{label}: {attr} handler is not allowed")

            for cls in node.classes - known:
                report.warn(node.line, f"{label}: class '{cls}' is not in the engine; html.md lists the vocabulary")

            check_style_attr(node, label, report)
            check_media(node, label, deck_dir, report)

            if "data-count" in node.attrs:
                value = node.attrs["data-count"] or ""
                shown = " ".join(node.text().split())
                if not re.match(r"^-?\d+(?:\.\d+)?$", value):
                    report.error(node.line, f"{label}: data-count={value!r} is not a number")
                elif shown != value:
                    report.error(node.line, f"{label}: data-count={value!r} but the element shows {shown!r}; "
                                            f"write the final number as its text, so the overview and print match")

        if in_appendix:
            if any("step" in n.classes for n in section.walk()):
                report.warn(section.line, f"{label}: steps in the appendix; never pause inside the appendix")
        else:
            for frame in frames:
                check_density(frame, label, report)

            if not notes and "data-divider" not in section.attrs:
                report.warn(section.line, f"{label} has no speaker note")

        for note in notes:
            if not in_appendix:
                check_notes(note, label, notes_style, report)

    main = (appendix_at - 1) if appendix_at else len(sections)
    return report, len(sections), main


# -- the build ----------------------------------------------------------------------------------------------------


def inline_assets(text: str, deck_dir: Path) -> str:
    def data_uri(match):
        attr, quote, value = match.group(1), match.group(2), match.group(3)
        path = (deck_dir / value).resolve()
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix == ".svg":
            mime = "image/svg+xml"
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"{attr}={quote}data:{mime};base64,{encoded}{quote}"

    return re.sub(r"""\b(src|poster)=(["'])(assets/[^"']+)\2""", data_uri, text)


def build(slides_path: Path, theme: dict, title: str, lang: str) -> str:
    deck_dir = slides_path.parent
    slides = inline_assets(slides_path.read_text(), deck_dir)
    template = (ENGINE_DIR / "template.html").read_text()

    values = {
        "lang": html.escape(lang),
        "title": html.escape(title),
        "font_links": font_links(theme),
        "theme_css": theme_css(theme),
        "engine_css": (ENGINE_DIR / "engine.css").read_text(),
        "engine_js": (ENGINE_DIR / "engine.js").read_text(),
        "slides": slides,
    }

    # One pass over the template, so a placeholder inside the inserted text is never expanded.
    return re.sub(r"@@([a-z_]+)@@", lambda m: values[m.group(1)], template)


def print_report(report: Report, slides: int, main: int) -> None:
    for line in report.lines:
        print(line)
    print(f"{slides} slides ({main} main, {slides - main} appendix): {report.errors} errors, "
          f"{report.warnings} warnings")


def cmd_themes(_args) -> int:
    rows = []
    for source, path in theme_paths():
        try:
            theme = json.loads(path.read_text())
            problems = validate_theme(theme)
        except (OSError, ValueError) as exc:
            theme, problems = {}, Problems(errors=[str(exc)])

        rows.append({
            "ref": path.stem,
            "name": theme.get("name") if isinstance(theme, dict) else None,
            "description": theme.get("description") if isinstance(theme, dict) else None,
            "source": source,
            "path": str(path),
            "valid": not problems.errors,
            "errors": problems.errors,
        })

    print(json.dumps({"saved_dir": str(SAVED_THEMES), "themes": rows}, indent=2))
    return 0


def cmd_theme_check(args) -> int:
    _, path, problems = load_theme(args.theme)
    for msg in problems.errors:
        print(f"error: {msg}")
    for msg in problems.warnings:
        print(f"warning: {msg}")
    print(f"{path or args.theme}: {len(problems.errors)} errors, {len(problems.warnings)} warnings")
    return 1 if problems.errors else 0


def cmd_check(args) -> int:
    path = Path(args.slides)
    report, slides, main = check_deck(path.read_text(), path.parent, args.notes)
    print_report(report, slides, main)
    return 1 if report.errors else 0


def cmd_build(args) -> int:
    slides_path = Path(args.slides)
    out = Path(args.out) if args.out else slides_path.with_name("deck.html")

    if not LANG.match(args.lang):
        print(f"error: --lang {args.lang!r} is not a language tag such as en or en-US")
        return 1

    theme, _, problems = load_theme(args.theme)
    for msg in problems.errors:
        print(f"error: theme: {msg}")
    for msg in problems.warnings:
        print(f"warning: theme: {msg}")
    if problems.errors:
        return 1

    report, slides, main = check_deck(slides_path.read_text(), slides_path.parent, args.notes)
    print_report(report, slides, main)
    if report.errors:
        print("not built: fix the errors above first")
        return 1

    # A rebuild replaces its own earlier output. Any other file at that path is someone's work, so it stays.
    if out.exists() and not args.force and GENERATOR not in out.read_text(errors="replace"):
        print(f"error: {out} exists and was not built by html_deck.py; pass --out with another path")
        return 1

    out.write_text(build(slides_path, theme, args.title, args.lang))
    print(f"built {out.resolve()}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("themes", help="list every theme as JSON").set_defaults(func=cmd_themes)

    p = sub.add_parser("theme-check", help="validate one theme")
    p.add_argument("theme")
    p.set_defaults(func=cmd_theme_check)

    p = sub.add_parser("check", help="check a deck's slides.html")
    p.add_argument("slides")
    p.add_argument("--notes", choices=["checklist", "script"], default=None)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("build", help="build deck.html from slides.html")
    p.add_argument("slides")
    p.add_argument("--theme", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--lang", default="en")
    p.add_argument("--out")
    p.add_argument("--notes", choices=["checklist", "script"], default=None)
    p.add_argument("--force", action="store_true", help="replace an --out file that html_deck.py did not build")
    p.set_defaults(func=cmd_build)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
