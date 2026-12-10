#!/usr/bin/env python3
"""Import notes from an Obsidian vault into a wiki repo's notes/ source layer.

The vault is only read. Each import is driven by a JSON manifest that names
every note to import, its date, slug and title, and any change to make on the
way in. One manifest covers one destination repo. A vault split across repos
gets one manifest per repo, and `check` takes them all together.

  obsidian2md inventory VAULT [-o MANIFEST]   draft a manifest from the vault
  obsidian2md check MANIFEST...               coverage and filename collisions
  obsidian2md import MANIFEST [--group G]     write notes, images and the index
  obsidian2md verify MANIFEST                 re-render and compare with disk

The manifest format is in knowledge/wiki.md, under "Importing Notes".
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import sys
import unicodedata

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".avif"}
NOTE_EXTS = {".md", ".txt"}
# Never content: Obsidian settings, macOS litter, and Bases (saved table views).
IGNORE_DIRS = {".obsidian", ".trash", ".git"}
IGNORE_NAMES = {".DS_Store"}
IGNORE_EXTS = {".base"}

DATE_FROM = {
    "title": "the note's title",
    "content": "the note's content",
    "mtime": "the file's last-modified time (the note has no date in its title)",
    "month": "the file's last-modified time; the note's title gives only the month",
}
DEFAULT_EXTRACT_NOTE = (
    "Work-only extract of a note. The full note is kept elsewhere; lines that were "
    "not plainly work content are left out here."
)
DEFAULT_REDACT_NOTE = "A passage was omitted on import and is marked inline."
DEFAULT_INTRO = """# Notes

Notes imported verbatim from an Obsidian vault, one file per note, filed by
note date. Each file starts with a provenance block.
"""
FOLD = {"ø": "o", "Ø": "o", "æ": "ae", "Æ": "ae", "œ": "oe", "ß": "ss", "ł": "l", "đ": "d", "þ": "th"}


def nfc(s):
    return unicodedata.normalize("NFC", s)


def slugify(s):
    s = nfc(s).replace("&", " and ")
    s = "".join(FOLD.get(c, c) for c in s)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def warn(msg):
    print(f"warning: {msg}", file=sys.stderr)


# ---------------------------------------------------------------- vault


class Vault:
    """A read-only view of a vault, addressed by NFC-normalized relative paths.

    macOS stores some names decomposed (NFD), so a path typed in a manifest
    may not match the bytes on disk; every lookup goes through NFC.
    """

    def __init__(self, root):
        self.root = os.path.abspath(root)
        if not os.path.isdir(self.root):
            sys.exit(f"vault not found: {root}")
        self.files = {}  # nfc relpath -> real path
        self.ignored = []
        for dp, dns, fns in os.walk(self.root):
            dns[:] = sorted(d for d in dns if d not in IGNORE_DIRS)
            for n in sorted(fns):
                real = os.path.join(dp, n)
                rel = nfc(os.path.relpath(real, self.root))
                if n in IGNORE_NAMES or os.path.splitext(n)[1].lower() in IGNORE_EXTS:
                    self.ignored.append(rel)
                    continue
                self.files[rel] = real

    def path(self, rel):
        try:
            return self.files[nfc(rel)]
        except KeyError:
            sys.exit(f"not in vault: {rel}")

    def read(self, rel):
        with open(self.path(rel), encoding="utf-8") as f:
            return f.read()

    def mtime(self, rel):
        return datetime.date.fromtimestamp(os.stat(self.path(rel)).st_mtime)

    def find_attachment(self, name, near):
        """Resolve an embed target the way Obsidian does: an exact relative
        path first, then the file with that basename closest to the note."""
        name = nfc(name)
        if name in self.files:
            return name
        hits = [r for r in self.files if os.path.basename(r) == os.path.basename(name)]
        if not hits:
            return None
        here = os.path.dirname(near)
        hits.sort(key=lambda r: (os.path.dirname(r) != here, r.count("/"), r))
        return hits[0]


# ---------------------------------------------------------------- manifest


# Keys a manifest may carry. `inventory` writes the informational ones, `triage`, `drop_why`,
# `shared_attachments`, `chars` and `embeds`, in place of the comments JSON cannot hold. A key
# outside these sets is a typo, such as `drop_line`, that would otherwise be ignored silently.
MANIFEST_KEYS = {"vault", "vault_name", "repo", "notes_dir", "imported", "extract_note", "drop", "note",
                 "triage", "drop_why", "shared_attachments"}
NOTE_KEYS = {"src", "date", "date_from", "slug", "title", "group", "extract", "extract_note", "drop_lines",
             "redact", "chars", "embeds"}
REDACT_KEYS = {"match", "replace", "note", "count"}


def load_manifest(path, vault_override=None, repo_override=None):
    try:
        with open(path, encoding="utf-8") as f:
            m = json.load(f)
    except json.JSONDecodeError as e:
        sys.exit(f"{path}: not valid JSON: {e}")
    if not isinstance(m, dict):
        sys.exit(f"{path}: the manifest must be a JSON object")
    unknown = sorted(set(m) - MANIFEST_KEYS)
    if unknown:
        sys.exit(f"{path}: unknown key(s) {', '.join(unknown)}")
    if not isinstance(m.get("note", []), list) or not isinstance(m.get("drop", []), list):
        sys.exit(f"{path}: `note` and `drop` must be lists")
    for n in m.get("note", []):
        if not isinstance(n, dict):
            sys.exit(f"{path}: each `note` entry must be an object")
        unknown = sorted(set(n) - NOTE_KEYS)
        if unknown:
            sys.exit(f"{path}: note {n.get('src', '?')!r} has unknown key(s) {', '.join(unknown)}")
        for r in n.get("redact", []):
            if not isinstance(r, dict) or "match" not in r or "replace" not in r:
                sys.exit(f"{path}: note {n.get('src', '?')!r}: each redact needs `match` and `replace`")
            unknown = sorted(set(r) - REDACT_KEYS)
            if unknown:
                sys.exit(f"{path}: note {n.get('src', '?')!r}: redact has unknown key(s) {', '.join(unknown)}")
    base = os.path.dirname(os.path.abspath(path))

    def resolve(p):
        return p if p is None or os.path.isabs(p) else os.path.normpath(os.path.join(base, p))

    m["_path"] = path
    m["vault"] = vault_override or resolve(m.get("vault"))
    m["repo"] = repo_override or resolve(m.get("repo"))
    if not m["vault"]:
        sys.exit(f"{path}: no vault (set `vault` or pass --vault)")
    m.setdefault("vault_name", os.path.basename(m["vault"].rstrip("/")))
    m.setdefault("notes_dir", "notes")
    m.setdefault("imported", datetime.date.today().isoformat())
    m.setdefault("extract_note", DEFAULT_EXTRACT_NOTE)
    m.setdefault("drop", [])
    notes = m.setdefault("note", [])
    for n in notes:
        for k in ("src", "date", "slug", "title"):
            if k not in n:
                sys.exit(f"{path}: note {n.get('src', '?')!r} lacks `{k}`")
            if not isinstance(n[k], str):
                sys.exit(f"{path}: note {n.get('src', '?')!r}: `{k}` must be a string")
        if not re.fullmatch(r"\d{8}", n["date"]):
            sys.exit(f"{path}: {n['src']}: date must be YYYYMMDD")
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", n["slug"]):
            sys.exit(f"{path}: {n['src']}: slug must be lowercase kebab-case")
        n.setdefault("date_from", "title")
        if n["date_from"] not in DATE_FROM:
            sys.exit(f"{path}: {n['src']}: date_from must be one of {', '.join(DATE_FROM)}")
        n.setdefault("group", "")
        n.setdefault("extract", False)
        n.setdefault("drop_lines", [])
        n.setdefault("redact", [])
    return m


def stem(n):
    return f"{n['date']}-{n['slug']}"


def dest_path(m, n):
    d = n["date"]
    return os.path.join(m["repo"], m["notes_dir"], d[:4], d[4:6], stem(n) + ".md")


def need_repo(m):
    if not m["repo"]:
        sys.exit(f"{m['_path']}: no repo (set `repo` or pass --repo)")


# ---------------------------------------------------------------- rendering

FENCE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE = re.compile(r"(`+)[^`\n]*?\1")
EMBED = re.compile(r"!\[\[([^\]\n]+?)\]\]")
WIKILINK = re.compile(r"(?<!!)\[\[([^\]\n]+?)\]\]")


def outside_code(text, fn):
    """Apply fn to the parts of text that are neither fenced nor inline code."""
    out, in_fence = [], False
    for line in text.split("\n"):
        if FENCE.match(line):
            in_fence = not in_fence
            out.append(line)
        elif in_fence:
            out.append(line)
        else:
            parts, pos = [], 0
            for c in INLINE_CODE.finditer(line):
                parts.append(fn(line[pos:c.start()]))
                parts.append(c.group(0))
                pos = c.end()
            parts.append(fn(line[pos:]))
            out.append("".join(parts))
    return "\n".join(out)


def heading_anchor(h):
    h = re.sub(r"[^\w\- ]", "", h.strip().lower())
    return h.replace(" ", "-")


class Rendered:
    def __init__(self, text, images, warnings):
        self.text, self.images, self.warnings = text, images, warnings


def render(m, n, vault, by_name):
    """Return the destination text, the images to copy, and any warnings."""
    body = vault.read(n["src"])
    notes, images, warnings = [], [], []

    if n["extract"]:
        drops = {nfc(d).rstrip() for d in n["drop_lines"]}
        lines = [l for l in body.split("\n") if nfc(l).rstrip() not in drops]
        missing = drops - {nfc(l).rstrip() for l in body.split("\n")}
        for d in sorted(missing):
            warnings.append(f"drop_lines entry not found: {d!r}")
        while lines and lines[-1].strip() in ("", "-"):
            lines.pop()
        body = "\n".join(lines) + "\n"
        notes.append(n.get("extract_note", m["extract_note"]))
    elif n["drop_lines"]:
        sys.exit(f"{n['src']}: drop_lines is only for extract = true; use redact to mark an omission")

    for r in n["redact"]:
        pat = re.compile(r["match"], re.M)
        hits = len(pat.findall(body))
        if hits != r.get("count", 1):
            sys.exit(f"{n['src']}: redact {r['match']!r} matched {hits} times, expected {r.get('count', 1)}")
        body = pat.sub(lambda _: r["replace"], body)
        notes.append(r.get("note", DEFAULT_REDACT_NOTE))

    img_dir = stem(n) + "-images"
    embeds = []

    def fix_embeds(seg):
        def one(mo):
            target = mo.group(1).split("|")[0].strip()
            ext = os.path.splitext(target)[1].lower()
            if ext not in IMAGE_EXTS:
                warnings.append(f"embedded note left as is (unsupported): ![[{mo.group(1)}]]")
                return mo.group(0)
            found = vault.find_attachment(target, n["src"])
            if not found:
                warnings.append(f"embed target not in vault: {target}")
                return mo.group(0)
            name = slugify(os.path.splitext(os.path.basename(target))[0]) + ext
            images.append((found, name))
            embeds.append(mo.group(0))
            return f"![{os.path.basename(target)}]({img_dir}/{name})"
        return EMBED.sub(one, seg)

    links = []

    def fix_links(seg):
        def one(mo):
            inner = mo.group(1)
            target, _, alias = inner.partition("|")
            target, _, heading = target.partition("#")
            key = nfc(target.strip()).lower()
            hit = by_name.get(key)
            if not hit:
                warnings.append(f"wikilink target not imported here, left as is: [[{inner}]]")
                return mo.group(0)
            rel = os.path.relpath(dest_path(m, hit), os.path.dirname(dest_path(m, n)))
            if heading:
                rel += "#" + heading_anchor(heading)
            links.append(mo.group(0))
            return f"[{(alias or target + ('#' + heading if heading else '')).strip()}]({rel})"
        return WIKILINK.sub(one, seg)

    body = outside_code(body, lambda s: fix_links(fix_embeds(s)))

    if len(embeds) == 1:
        notes.append(f"The Obsidian embed `{embeds[0]}` was rewritten to a markdown image link; "
                     f"the image is in the sibling `{img_dir}/` folder.")
    elif embeds:
        listed = ", ".join(f"`{e}`" for e in embeds)
        notes.append(f"The Obsidian embeds {listed} were rewritten to markdown image links; "
                     f"the images are in the sibling `{img_dir}/` folder.")
    if links:
        notes.append(f"{len(links)} Obsidian wikilink(s) were rewritten to relative markdown links.")

    how = "content unedited below this block" if not notes else "content otherwise unedited below this block"
    d = n["date"]
    prov = [
        "<!--",
        f"Source: Obsidian vault \"{m['vault_name']}\", file \"{nfc(n['src'])}\"",
        f"Note date: {d[:4]}-{d[4:6]}-{d[6:]}, from {DATE_FROM[n['date_from']]}",
        f"Imported: {m['imported']} by copying the file; {how}.",
    ] + notes + ["-->", ""]
    return Rendered("\n".join(prov) + "\n" + body, images, warnings)


def name_index(m):
    """Map a note's vault basename (no extension), lowercased, to its entry."""
    out = {}
    for n in m["note"]:
        k = nfc(os.path.splitext(os.path.basename(n["src"]))[0]).lower()
        out.setdefault(k, n)
    return out


# ---------------------------------------------------------------- index

ENTRY = re.compile(r"^- (\d{4}-\d{2}-\d{2}) \[(.*)\]\(([^)]+)\)(.*)$")
MONTH = re.compile(r"^## \d{4}-\d{2}\s*$")


def write_index(m):
    """Rebuild notes/README.md: keep its intro and the entries of other imports
    whose files still exist, and replace this manifest's entries."""
    root = os.path.join(m["repo"], m["notes_dir"])
    readme = os.path.join(root, "README.md")
    intro, entries = DEFAULT_INTRO, {}
    if os.path.exists(readme):
        lines = open(readme, encoding="utf-8").read().split("\n")
        cut = next((i for i, l in enumerate(lines) if MONTH.match(l)), len(lines))
        intro = "\n".join(lines[:cut])
        for l in lines[cut:]:
            mo = ENTRY.match(l)
            if mo:
                entries[mo.group(3)] = (mo.group(1), mo.group(2), mo.group(4))
    for n in m["note"]:
        p = dest_path(m, n)
        if os.path.exists(p):
            d = n["date"]
            entries[os.path.relpath(p, root)] = (f"{d[:4]}-{d[4:6]}-{d[6:]}", n["title"],
                                                 " (work extract)" if n["extract"] else "")
    entries = {k: v for k, v in entries.items() if os.path.exists(os.path.join(root, k))}
    out, month = [intro.rstrip("\n")], None
    for rel, (date, title, suffix) in sorted(entries.items(),
                                             key=lambda kv: (kv[1][0], os.path.basename(kv[0])[:-3])):
        if date[:7] != month:
            month = date[:7]
            out.append(f"\n## {month}\n")
        out.append(f"- {date} [{title}]({rel}){suffix}")
    os.makedirs(root, exist_ok=True)
    with open(readme, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    return readme


# ---------------------------------------------------------------- commands


def guess(rel, vault):
    """Suggest a date, date_from, slug and title from a vault filename."""
    name = os.path.splitext(os.path.basename(rel))[0]
    title, date, date_from = name, None, "mtime"
    mo = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})\b[\s_-]*(.*)$", name)
    if mo:
        date, title, date_from = mo.group(1) + mo.group(2) + mo.group(3), mo.group(4) or name, "title"
    else:
        if re.search(r"\(\d{4}-\d{2}\)", name):
            date_from = "month"
        date = vault.mtime(rel).strftime("%Y%m%d")
    slug_src = re.sub(r"\s*\(\d{4}-\d{2}\)\s*$", "", title).strip(" -")
    return date, date_from, slugify(slug_src) or "untitled", title.strip(" -") or name


def cmd_inventory(a):
    v = Vault(a.vault)
    embedded = {}
    rows = []
    for rel, real in v.files.items():
        ext = os.path.splitext(rel)[1].lower()
        if ext not in NOTE_EXTS:
            continue
        text = open(real, encoding="utf-8", errors="replace").read()
        found = []
        outside_code(text, lambda s: found.extend(EMBED.findall(s)) or s)
        for e in found:
            t = v.find_attachment(e.split("|")[0].strip(), rel)
            if t:
                embedded.setdefault(t, []).append(rel)
        rows.append((rel, len(text.strip()), found))

    drop, drop_why = [], {}
    for rel, size, _ in rows:
        if size < a.min_chars:
            drop.append(rel)
            drop_why[rel] = f"{size} chars"
    for rel in v.files:
        ext = os.path.splitext(rel)[1].lower()
        if ext not in NOTE_EXTS and rel not in embedded:
            drop.append(rel)
            drop_why[rel] = "attachment no note embeds"

    notes = []
    for rel, size, found in rows:
        if size < a.min_chars:
            continue
        date, date_from, slug, title = guess(rel, v)
        notes.append({"src": rel, "date": date, "date_from": date_from, "slug": slug, "title": title,
                      "group": "", "chars": size, "embeds": len(found)})

    draft = {
        "triage": ("Draft manifest from `obsidian2md inventory`. Split it into one manifest per "
                   "destination repo, set `repo`, fix dates, slugs and titles, and move every note "
                   "you won't import into `drop`."),
        "vault": v.root,
        "vault_name": os.path.basename(v.root),
        "repo": None,
        "imported": datetime.date.today().isoformat(),
        "drop": drop,
        "drop_why": drop_why,
        "note": notes,
        "shared_attachments": sorted(t for t, users in embedded.items() if len(users) > 1),
    }
    text = json.dumps(draft, ensure_ascii=False, indent=2) + "\n"
    if a.output:
        with open(a.output, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {a.output}: {len(rows)} notes, {len(v.ignored)} ignored files", file=sys.stderr)
    else:
        sys.stdout.write(text)


def cmd_check(a):
    ms = [load_manifest(p, a.vault, a.repo if len(a.manifest) == 1 else None) for p in a.manifest]
    roots = {m["vault"] for m in ms}
    if len(roots) != 1:
        sys.exit("manifests name different vaults")
    v = Vault(roots.pop())
    ok = True
    covered = set()
    for m in ms:
        by_name = name_index(m)
        seen = {}
        for n in m["note"]:
            p = dest_path(m, n) if m["repo"] else stem(n)
            if p in seen:
                ok = False
                print(f"{m['_path']}: {n['src']} and {seen[p]} both write {p}")
            seen[p] = n["src"]
            v.path(n["src"])
            covered.add(nfc(n["src"]))
            r = render(m, n, v, by_name)
            covered.update(src for src, _ in r.images)
            for w in r.warnings:
                print(f"{m['_path']}: {n['src']}: {w}")
        covered.update(nfc(d) for d in m["drop"])
        if m["repo"]:
            ok &= check_collisions(m)
    missing = sorted(set(v.files) - covered)
    extra = sorted(covered - set(v.files))
    for r in missing:
        ok = False
        print(f"not imported or dropped: {r}")
    for r in extra:
        ok = False
        print(f"listed but not in vault: {r}")
    total = sum(len(m["note"]) for m in ms)
    print(f"vault files: {len(v.files)} (plus {len(v.ignored)} ignored); notes: {total} "
          f"across {len(ms)} manifest(s); uncovered: {len(missing)}")
    return 0 if ok else 1


def check_collisions(m):
    """A bare filename must stay unique in the repo so it can be cited alone."""
    mine = {os.path.basename(dest_path(m, n)): n for n in m["note"]}
    ours = {os.path.abspath(dest_path(m, n)) for n in m["note"]}
    ok = True
    for dp, dns, fns in os.walk(m["repo"]):
        dns[:] = [d for d in dns if not d.startswith(".")]
        for f in fns:
            full = os.path.abspath(os.path.join(dp, f))
            if f in mine and full not in ours:
                ok = False
                print(f"{m['_path']}: {mine[f]['src']} -> {f} has the same filename as "
                      f"{os.path.relpath(full, m['repo'])}")
    return ok


def selected(m, groups):
    return [n for n in m["note"] if not groups or n["group"] in groups]


def cmd_import(a):
    m = load_manifest(a.manifest, a.vault, a.repo)
    need_repo(m)
    v = Vault(m["vault"])
    by_name = name_index(m)
    notes = selected(m, a.group)
    if not notes:
        sys.exit("no notes selected")
    for n in notes:
        r = render(m, n, v, by_name)
        for w in r.warnings:
            warn(f"{n['src']}: {w}")
        p = dest_path(m, n)
        if a.dry_run:
            print(p)
            continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(r.text)
        print(p)
        for src, name in r.images:
            ip = os.path.join(os.path.dirname(p), stem(n) + "-images", name)
            os.makedirs(os.path.dirname(ip), exist_ok=True)
            shutil.copyfile(v.path(src), ip)
            print(ip)
    if not a.dry_run:
        print(write_index(m))


def cmd_verify(a):
    m = load_manifest(a.manifest, a.vault, a.repo)
    need_repo(m)
    v = Vault(m["vault"])
    by_name = name_index(m)
    bad = changed = 0
    for n in selected(m, a.group):
        p = dest_path(m, n)
        r = render(m, n, v, by_name)
        if not os.path.exists(p):
            bad += 1
            print(f"missing: {p}")
            continue
        if open(p, encoding="utf-8").read() != r.text:
            bad += 1
            print(f"stale (differs from a fresh render): {p}")
        for src, name in r.images:
            ip = os.path.join(os.path.dirname(p), stem(n) + "-images", name)
            if not os.path.exists(ip) or open(ip, "rb").read() != open(v.path(src), "rb").read():
                bad += 1
                print(f"image missing or changed: {ip}")
        if r.text.split("-->\n\n", 1)[1] != v.read(n["src"]):
            changed += 1
            print(f"body differs from the vault file, as the provenance block says: {os.path.basename(p)}")
    print(f"verified {len(selected(m, a.group))} notes: {bad} problems, {changed} with recorded changes")
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("inventory", help="draft a manifest from a vault")
    s.add_argument("vault")
    s.add_argument("-o", "--output")
    s.add_argument("--min-chars", type=int, default=40,
                   help="notes shorter than this go to the draft's drop list (default 40)")
    s.set_defaults(fn=cmd_inventory)

    for name, fn, multi in (("check", cmd_check, True), ("import", cmd_import, False),
                            ("verify", cmd_verify, False)):
        s = sub.add_parser(name)
        s.add_argument("manifest", nargs="+" if multi else None)
        s.add_argument("--vault", help="override the manifest's vault path")
        s.add_argument("--repo", help="override the manifest's repo path")
        if not multi:
            s.add_argument("--group", action="append", help="only notes in this group (repeatable)")
        if name == "import":
            s.add_argument("--dry-run", action="store_true")
        s.set_defaults(fn=fn)

    a = ap.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
