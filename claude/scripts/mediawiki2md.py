#!/usr/bin/env python3
"""Convert a MediaWiki (wikitext) page export to GitHub-flavored markdown.

  mediawiki2md.py INPUT.mediawiki OUTPUT.md

Pandoc's mediawiki reader drops template content, which can gut a template-heavy page. So
preprocess() first expands the content-bearing templates into plain wikitext, pandoc converts the
result to gfm, and postprocess() cleans up pandoc's artifacts. The template map follows English
Wikipedia: internal wikilinks become en.wikipedia.org links.

Every template the map does not know is page chrome, such as a hatnote or a maintenance banner. It
is dropped and logged to stderr. Check that log after each run, and extend expand() when content
went missing.

Requires pandoc on PATH.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import urllib.parse

WIKI = "https://en.wikipedia.org/wiki/"


def wiki_url(title):
    title = title.strip().replace(" ", "_")
    return WIKI + urllib.parse.quote(title, safe="/:()#&,'_-")


def split_params(body):
    """Split innermost-template body on top-level pipes; returns (positional, named)."""
    parts = body.split("|")
    pos, named = [], {}
    for p in parts:
        m = re.match(r"\s*([a-zA-Z0-9_ -]+?)\s*=(.*)", p, re.S)
        if m and not p.strip().startswith("http"):
            named[m.group(1).strip().lower()] = m.group(2).strip()
        else:
            pos.append(p.strip())
    return pos, named


def fmt_cite(pos, named):
    authors = []
    for i in range(1, 15):
        last = named.get(f"last{i}") or (named.get("last") if i == 1 else None)
        first = named.get(f"first{i}") or (named.get("first") if i == 1 else None)
        if not last:
            break
        authors.append(f"{last}, {first}" if first else last)
    bits = []
    if authors:
        bits.append("; ".join(authors))
    if named.get("date") or named.get("year"):
        bits.append(f"({named.get('date') or named.get('year')})")
    if named.get("title"):
        t = named["title"]
        bits.append(f"[{named['url']} \"{t}\"]" if named.get("url") else f'"{t}"')
    for k in ("journal", "website", "work", "publisher", "conference"):
        if named.get(k):
            bits.append(f"''{named[k]}''")
            break
    if named.get("arxiv"):
        bits.append(f"[https://arxiv.org/abs/{named['arxiv']} arXiv:{named['arxiv']}]")
    if named.get("doi"):
        bits.append(f"[https://doi.org/{named['doi']} doi:{named['doi']}]")
    return ". ".join(bits) if bits else ""


def expand(name, body, dropped):
    """Return replacement text for one innermost template, and count a dropped one in dropped."""
    n = re.sub(r"[_\s]+", " ", name).strip().lower()
    pos, named = split_params(body)
    p1 = pos[0] if pos else ""
    magic = {"=": "&#61;", "!": "&#124;", "((": "&#123;&#123;", "))": "&#125;&#125;",
             "(": "&#123;", ")": "&#125;"}
    if n in magic:
        return magic[n]
    if n == "as of":
        return f"as of {p1}"
    if n == "looks ai-generated":
        return "<code>&#123;&#123;Looks AI-generated&#125;&#125;</code>"
    if n == "highlight":
        return f"'''{p1}'''"
    if n in ("em", "xt", "tqi"):
        return f"''{p1}''"
    if n == "strong":
        return f"'''{p1}'''"
    if n == "bi":
        return f"'''''{p1}'''''"
    if n == "font":
        return p1
    if n in ("--", "em dash", "emdash"):
        return "—"
    if n == "snd":
        return " – "
    if n in ("collapse top", "ctop"):
        cap = pos[-1] if pos else ""
        return f"<blockquote>'''{cap}'''\n\n" if cap else "<blockquote>"
    if n in ("collapse bottom", "cbot"):
        return "</blockquote>"
    if n in ("blockquote", "quote frame", "block indent"):
        text = named.get("text") or named.get("1") or p1
        srcattr = named.get("source") or named.get("author") or (pos[1] if len(pos) > 1 else "")
        out = f"<blockquote>{text}"
        if srcattr:
            out += f"\n— {srcattr}"
        return out + "</blockquote>"
    if n in ("tmbox", "ombox", "sidebox", "fmbox"):
        return f"\n{named.get('text', p1)}\n" if (named.get("text") or p1) else ""
    if n in ("fake heading", "fake section"):
        return f"\n'''{pos[-1] if pos else ''}'''\n"
    if n == "efn":
        return f"<ref>{named.get('1', p1)}</ref>"
    if n.startswith("cite ") or n == "citation":
        return fmt_cite(pos, named)
    if n in ("plain link", "plainlink"):
        url = named.get("url") or named.get("1") or p1
        label = named.get("name") or named.get("2") or (pos[1] if len(pos) > 1 else url)
        return f"[{url} {label}]"
    if n == "diff":
        page = named.get("page") or named.get("1") or p1
        diff = named.get("diff") or named.get("2") or (pos[1] if len(pos) > 1 else "")
        oldid = named.get("oldid") or named.get("3") or (pos[2] if len(pos) > 2 else "")
        label = named.get("label") or named.get("4") or (pos[3] if len(pos) > 3 else "diff")
        q = urllib.parse.urlencode({"title": page, "diff": diff, "oldid": oldid})
        return f"[https://en.wikipedia.org/w/index.php?{q} {label}]"
    if n in ("code", "mono"):
        return f"<code>{named.get('1', p1)}</code>"
    if n == "pre":
        return f"<pre>{named.get('1', p1)}</pre>"
    if n in ("tl", "tlx", "t"):
        return f"<code>{{{{{p1}}}}}</code>"
    if n == "error":
        return f"<code>{named.get('1', p1)}</code>"
    if n == "doi":
        return f"[https://doi.org/{p1} doi:{p1}]"
    if n == "isbn":
        return f"ISBN {p1}"
    if n in ("phab", "phabricator"):
        return f"[https://phabricator.wikimedia.org/{p1} {p1}]"
    if n == "search link":
        label = pos[1] if len(pos) > 1 else p1
        return label
    if n == "legend":
        return pos[1] if len(pos) > 1 else p1
    if n == "railgauge":
        return p1
    if n == "slink":
        tgt = f"{p1}#{pos[1]}" if len(pos) > 1 else p1
        return f"[{wiki_url(tgt)} {tgt}]"
    if n in ("see also", "further", "main", "for"):
        if n in ("for", "redirect"):
            return ""
        links = ", ".join(f"[{wiki_url(t)} {t}]" for t in pos if t)
        return f"''{n.capitalize()}: {links}''\n" if links else ""
    if n == "citation needed":
        return "<sup>[citation needed]</sup>"
    if n == "textdiff":
        a = named.get("1", "")
        b = named.get("2", "")
        return f"<blockquote>Before: {a}\n\nAfter: {b}</blockquote>" if (a or b) else ""
    # everything else: page chrome — drop
    dropped[n] = dropped.get(n, 0) + 1
    return ""


TEMPLATE = re.compile(r"\{\{([^{}|]+)(?:\|((?:[^{}])*?))?\}\}", re.S)


def preprocess(src):
    """Return the wikitext with its templates expanded, the dropped templates by count, and any
    template braces left after expansion."""
    dropped = {}

    # <nowiki> spans are protected from all rewriting and restored at the end.
    nowikis = []

    def stash(m):
        nowikis.append(m.group(0))
        return f"\x01NOWIKI{len(nowikis)-1}\x01"

    src = re.sub(r"<nowiki>.*?</nowiki>", stash, src, flags=re.S)

    # 1. Drop File:/Image: links. Alt text may contain single brackets, so match
    #    line-wide first, then a conservative inline pattern.
    src = re.sub(r"^\[\[(?:File|Image):.*\]\]\s*$\n?", "", src, flags=re.M)
    src = re.sub(r"\[\[(?:File|Image):[^\[\]]*\]\]", "", src)

    # 1b. Repair a malformed self-closing ref in the source: <ref name="X /> .
    src = re.sub(r'<ref name="([^"/>]*?)\s*/>', r'<ref name="\1" />', src)

    # 2. Convert wikilinks to external-link syntax BEFORE template expansion,
    #    so pipes inside links don't confuse template param splitting.
    def wikilink(m):
        target = m.group(1).strip()
        label = m.group(2) if m.lastindex and m.lastindex >= 2 and m.group(2) is not None else target
        return f"[{wiki_url(target)} {label.strip()}]"

    src = re.sub(r"\[\[([^\[\]|{}]+)\|([^\[\]|]*)\]\]", wikilink, src)
    src = re.sub(r"\[\[([^\[\]|{}]+)\]\]", wikilink, src)

    # 3. Iteratively expand innermost templates.
    for _ in range(50):
        src, count = TEMPLATE.subn(lambda m: expand(m.group(1), m.group(2) or "", dropped), src)
        if count == 0:
            break

    # Count leftovers before restoring <nowiki>, whose braces are meant to stay.
    leftover = re.findall(r"\{\{[^{}]*\}\}", src)
    src = re.sub(r"\x01NOWIKI(\d+)\x01", lambda m: nowikis[int(m.group(1))], src)
    return src, dropped, leftover


def postprocess(src):
    """Clean up pandoc's gfm output."""

    # doi labels that pandoc autolinked inside link text: [<doi:X>](url) -> [doi:X](url)
    src = re.sub(r"\[<doi:([^>]+)>\]", r"[doi:\1]", src)

    # Decode the magic-word entities preprocess() introduced. Literal characters are fine in gfm prose.
    src = src.replace("&#61;", "=").replace("&#124;", "|")
    src = src.replace("&#123;", "{").replace("&#125;", "}")

    # Leftover <references> container tag. The footnote definitions already follow it.
    src = re.sub(r"^</?references\s*/?>[ \t]*\n?", "", src, flags=re.M)

    # Mark an empty footnote definition rather than render it blank.
    src = re.sub(r"^(\[\^\d+\]:)[ \t]*$", r"\1 *(citation did not survive conversion)*", src, flags=re.M)

    return re.sub(r"\n{4,}", "\n\n\n", src)


def convert(src, pandoc="pandoc"):
    """Return the markdown for one wikitext page, the dropped templates, and the leftover braces."""
    text, dropped, leftover = preprocess(src)
    out = subprocess.run([pandoc, "-f", "mediawiki", "-t", "gfm", "--wrap=none"], input=text,
                         capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        sys.exit(f"pandoc failed:\n{out.stderr}")
    return postprocess(out.stdout), dropped, leftover


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if len(args) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    pandoc = shutil.which("pandoc")
    if not pandoc:
        sys.exit("mediawiki2md: pandoc not found on PATH. Install it, such as with `brew install pandoc`.")

    with open(args[0], encoding="utf-8") as f:
        md, dropped, leftover = convert(f.read(), pandoc)
    with open(args[1], "w", encoding="utf-8") as f:
        f.write(md)

    print("dropped templates:", sorted(dropped.items(), key=lambda kv: -kv[1]), file=sys.stderr)
    print(f"leftover braces: {len(leftover)}", file=sys.stderr)
    for brace in leftover[:10]:
        print("  ", brace[:100], file=sys.stderr)
    print(f"wrote {args[1]}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
