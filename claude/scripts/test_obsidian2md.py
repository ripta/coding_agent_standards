"""Tests for obsidian2md.py. Run: uv run --with pytest pytest claude/scripts/test_obsidian2md.py"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unicodedata
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obsidian2md as o  # noqa: E402


def write(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        f.write(text)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.vault, self.repo = os.path.join(t, "Vault"), os.path.join(t, "repo")
        os.makedirs(self.repo)
        v = self.vault
        write(f"{v}/Work/20240101 Alpha.md",
              "See [[Beta]] and [[Beta|the beta note]] and [[Beta#Some Heading]].\n"
              "Missing: [[Nowhere]].\n![[shot.png]]\n"
              "```bash\nif [[ -f x ]]; then echo; fi\n```\nInline `[[not a link]]` stays.\n")
        write(f"{v}/Beta.md", "# Some Heading\n\nbody\n")
        write(f"{v}/Images/shot.png", b"\x89PNG fake", "wb")
        # A decomposed (NFD) filename, as macOS may store it.
        write(os.path.join(v, unicodedata.normalize("NFD", "Café.md")), "- keep\n- secret line\n-\n")
        write(f"{v}/empty.md", "")
        write(f"{v}/.obsidian/app.json", "{}")
        write(f"{v}/Untitled.base", "views: []\n")

    def tearDown(self):
        self.tmp.cleanup()

    def manifest(self, body):
        p = os.path.join(self.tmp.name, "m.json")
        m = {"vault": self.vault, "repo": self.repo, "imported": "2026-01-01", **body}
        write(p, json.dumps(m, ensure_ascii=False))
        return p

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()) as err:
            code = o.main(list(args))
        return code, out.getvalue(), err.getvalue()

    NOTES = {
        "drop": ["empty.md"],
        "note": [
            {"src": "Work/20240101 Alpha.md", "date": "20240101", "slug": "alpha", "title": "Alpha"},
            {"src": "Beta.md", "date": "20240202", "date_from": "mtime", "slug": "beta", "title": "Beta"},
            {"src": "Café.md", "date": "20240303", "date_from": "mtime", "slug": "cafe", "title": "Café",
             "extract": True, "drop_lines": ["- secret line"]},
        ],
    }

    def notes(self, **beta):
        """NOTES with extra keys on the Beta note."""
        m = json.loads(json.dumps(self.NOTES))
        m["note"][1].update(beta)
        return m

    def read(self, rel):
        with open(os.path.join(self.repo, "notes", rel), encoding="utf-8") as f:
            return f.read()


class TestImport(Fixture):
    def test_links_embeds_and_code(self):
        code, _, err = self.run_cli("import", self.manifest(self.NOTES))
        self.assertEqual(code, 0)
        a = self.read("2024/01/20240101-alpha.md")
        self.assertIn("[Beta](../02/20240202-beta.md)", a)
        self.assertIn("[the beta note](../02/20240202-beta.md)", a)
        self.assertIn("[Beta#Some Heading](../02/20240202-beta.md#some-heading)", a)
        self.assertIn("[[Nowhere]]", a)
        self.assertIn("wikilink target not imported here", err)
        self.assertIn("![shot.png](20240101-alpha-images/shot.png)", a)
        self.assertIn("if [[ -f x ]]; then", a)
        self.assertIn("`[[not a link]]`", a)
        self.assertIn("3 Obsidian wikilink(s) were rewritten", a)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "notes/2024/01/20240101-alpha-images/shot.png")))

    def test_provenance_and_unedited_body(self):
        self.run_cli("import", self.manifest(self.NOTES))
        b = self.read("2024/02/20240202-beta.md")
        self.assertTrue(b.startswith('<!--\nSource: Obsidian vault "Vault", file "Beta.md"\n'))
        self.assertIn("from the file's last-modified time (the note has no date in its title)", b)
        self.assertIn("content unedited below this block.", b)
        self.assertTrue(b.endswith("-->\n\n# Some Heading\n\nbody\n"))

    def test_extract_with_nfd_source(self):
        self.run_cli("import", self.manifest(self.NOTES))
        c = self.read("2024/03/20240303-cafe.md")
        self.assertIn('file "Café.md"', c)
        self.assertTrue(c.endswith("-->\n\n- keep\n"))
        self.assertIn("Work-only extract", c)

    def test_index_keeps_intro_and_other_entries(self):
        write(os.path.join(self.repo, "notes/README.md"),
              "# My notes\n\nCustom intro.\n\n## 2023-05\n\n- 2023-05-01 [Old](2023/05/20230501-old.md)\n"
              "- 2023-05-02 [Gone](2023/05/20230502-gone.md)\n")
        write(os.path.join(self.repo, "notes/2023/05/20230501-old.md"), "x\n")
        self.run_cli("import", self.manifest(self.NOTES))
        idx = self.read("README.md")
        self.assertTrue(idx.startswith("# My notes\n\nCustom intro.\n\n## 2023-05\n\n- 2023-05-01 [Old]"))
        self.assertNotIn("Gone", idx)
        self.assertIn("- 2024-03-03 [Café](2024/03/20240303-cafe.md) (work extract)", idx)

    def test_verify_clean_then_stale(self):
        m = self.manifest(self.NOTES)
        self.run_cli("import", m)
        code, out, _ = self.run_cli("verify", m)
        self.assertEqual(code, 0, out)
        write(os.path.join(self.repo, "notes/2024/02/20240202-beta.md"), "edited\n")
        code, out, _ = self.run_cli("verify", m)
        self.assertEqual(code, 1)
        self.assertIn("stale", out)

    def test_redact_count_enforced(self):
        body = self.notes(redact=[{"match": "^body$", "replace": "[omitted]", "note": "One line omitted."}])
        self.run_cli("import", self.manifest(body))
        b = self.read("2024/02/20240202-beta.md")
        self.assertTrue(b.endswith("[omitted]\n"))
        self.assertIn("One line omitted.", b)
        bad = self.notes(redact=[{"match": "^nomatch$", "replace": "[omitted]"}])
        with self.assertRaises(SystemExit):
            self.run_cli("import", self.manifest(bad))


class TestManifest(Fixture):
    """JSON cannot carry comments, so a mistyped key would be silently ignored without these checks."""

    def test_unknown_keys_rejected(self):
        for body in ({**self.NOTES, "dorp": []}, self.notes(drop_line=["x"]),
                     self.notes(redact=[{"match": "^body$", "replace": "", "cout": 2}])):
            with self.assertRaises(SystemExit) as cm:
                self.run_cli("check", self.manifest(body))
            self.assertIn("unknown key", str(cm.exception))

    def test_date_must_be_a_string(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_cli("check", self.manifest(self.notes(date=20240202)))
        self.assertIn("must be a string", str(cm.exception))


class TestCheck(Fixture):
    def test_coverage(self):
        code, out, _ = self.run_cli("check", self.manifest(self.NOTES))
        self.assertEqual(code, 0, out)
        self.assertIn("uncovered: 0", out)
        code, out, _ = self.run_cli("check", self.manifest({**self.NOTES, "drop": []}))
        self.assertEqual(code, 1)
        self.assertIn("not imported or dropped: empty.md", out)

    def test_collision_with_existing_file(self):
        write(os.path.join(self.repo, "reports/2024/02/20240202-beta.md"), "x\n")
        code, out, _ = self.run_cli("check", self.manifest(self.NOTES))
        self.assertEqual(code, 1)
        self.assertIn("same filename as reports/2024/02/20240202-beta.md", out)


class TestInventory(Fixture):
    def test_draft_loads_as_a_manifest(self):
        out = os.path.join(self.tmp.name, "draft.json")
        self.run_cli("inventory", self.vault, "-o", out, "--min-chars", "1")
        with open(out, encoding="utf-8") as f:
            m = json.load(f)
        self.assertIn("empty.md", m["drop"])
        self.assertEqual(m["drop_why"]["empty.md"], "0 chars")
        srcs = {n["src"]: n for n in m["note"]}
        self.assertEqual(srcs["Work/20240101 Alpha.md"]["date"], "20240101")
        self.assertEqual(srcs["Work/20240101 Alpha.md"]["slug"], "alpha")
        self.assertEqual(srcs["Work/20240101 Alpha.md"]["embeds"], 1)
        self.assertIn("Café.md", srcs)
        self.assertNotIn("Images/shot.png", m["drop"])
        code, out, _ = self.run_cli("check", out, "--repo", self.repo)
        self.assertEqual(code, 0, out)

    def test_slugify(self):
        self.assertEqual(o.slugify("Søren's Bœuf"), "soren-s-boeuf")
        self.assertEqual(o.slugify("cats & dogs (2024 edition)"), "cats-and-dogs-2024-edition")
        self.assertEqual(o.slugify("Le Café Été"), "le-cafe-ete")


if __name__ == "__main__":
    unittest.main()
