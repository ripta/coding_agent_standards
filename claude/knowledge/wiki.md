# LLM Wiki

A wiki is a git repository, or a directory in one, of written knowledge that people and agents both read and write.
Several agent sessions often work in one checkout at once. This standard sets its layout, its file formats, and the
rules that keep those sessions from colliding.

Each wiki's own `README.md` holds the rules specific to that repository. This standard covers what every wiki shares.

## Layers

A wiki has three layers:

- **Reports** are dated, immutable evidence. Each one is the write-up of one investigation, review, or session.
- **Topics** are living pages. Each states the current position on a subject and links the reports behind it.
- **References** are external material imported verbatim, such as articles, papers, and vendor documentation.

A wiki may also keep **notes**, an optional source layer of personal notes imported verbatim. See "Notes".

The organizing rule is that paths encode only what never changes. A report's date never changes, so the date decides
its folder. Topics can be renamed, split, or added, so they live in frontmatter. Re-tagging a report never moves it.

`index.md` is the entry point, so its size is a cost on every lookup. It lists topics and projects, which grow slowly.
The list of every report grows with each one, so it lives in `reports/index.md` instead. A reader reaches a report
through its topic page, or through that list when browsing by date.

```text
index.md              generated catalog: topics and projects
topics/<slug>.md      living topic pages
reports/index.md      generated list of every report, newest first
reports/YYYY/MM/      dated reports, filed by the date in their name
references/           imported external material, kept verbatim
notes/YYYY/MM/        optional: personal notes imported verbatim, filed by note date
projects/<name>/      optional project folders
wiki.json             index title and intro line
bin/wiki              the wiki tool
.gitattributes        routes the generated files to the wiki's merge driver
```

Every path above is relative to the wiki root, the directory that holds `wiki.json`. The wiki root is the repository's
top by default. A wiki may instead live in a directory of a larger repository, such as `docs/wiki/`. Then `bin/wiki`,
`.githooks/`, `wiki.json`, and the rest of the layout sit in that directory, not at the repository's top.

A wiki has no `guides/` layer. A how-to that stays true belongs on a topic page. A how-to tied to one investigation is
a report.

## Reports

A report is the durable write-up of one investigation, review, or session. Standalone research is a report too. There
is no separate research folder.

- **Name.** `YYYYMMDD-short-slug.md`. The slug names the subject, not the activity.
- **Location.** `reports/YYYY/MM/`, taken from the name, as in `reports/2026/03/20260312-cache-eviction-study.md`. The
  filename keeps the date prefix, so a bare filename cited elsewhere stays unique and greppable.
- **Multi-file reports.** A report with figures or data is a directory with the same name, such as
  `reports/2026/03/20260312-cache-eviction-study/`. Exactly one top-level `.md` in it carries the frontmatter. Prefer
  `README.md` for that file.
- **HTML renderings.** Every report has a Markdown entry. An HTML version, such as a page with charts, is a second
  rendering of it. Put it in a directory report beside the entry, as in
  `reports/2026/03/20260312-cache-eviction-study/report.html`. The tool reads only the entry. A rendering can fall
  behind its entry, including the generated block described under "Later Reports".

### Frontmatter

Every Markdown report starts with frontmatter:

```yaml
---
topics: [caching, storage-engine]
summary: "One sentence stating the finding, for the index."
---
```

- `topics` lists one or more slugs from `topics/`, most relevant first.
- `summary` is one sentence of at most about 25 words. It states the conclusion.
- `title` is optional. Use it only for a report with no `# H1`. Otherwise the H1 is the title.
- `follows` and `corrects` are optional. See "Later Reports".

The date comes from the filename, so the frontmatter does not repeat it.

Older wikis may hold standalone `.html` reports. The tool still indexes them. They carry their data in
`<meta name="topics" content="caching, storage-engine">` and `<meta name="description" content="...">`, and their
`<title>` is their title. `check` warns about each one. Do not add new ones.

### Later Reports

A report names the earlier reports it builds on or overturns:

```yaml
---
topics: [caching]
summary: "LRU's lead holds, but the hit ratios in the first study were overcounted."
follows: [20260320-eviction-follow-up]
corrects: [20260312-cache-eviction-study]
---
```

- `follows` names reports this one builds on.
- `corrects` names reports this one shows were wrong, in whole or in part.
- Each value is a list of report names. A name is the dated basename without its extension, or the directory name of a
  multi-file report.
- A report never names itself, a report dated after it, or one report in both lists.

The body still links back in prose, as before.

`build` writes the forward links into each earlier report. The block sits under the H1, or right after the
frontmatter when the report has no H1. Corrections come first, so a reader meets them before the stale findings:

```markdown
# Cache eviction study

<!-- BEGIN GENERATED: later-reports (wiki build) -->
Later reports:

- Corrected by **2026-04-01** [Hit-ratio recount](../04/20260401-hit-ratio-recount.md)
- Followed by **2026-03-20** [Eviction follow-up](20260320-eviction-follow-up.md)
<!-- END GENERATED -->
```

A report that no later report names has no block. When the last one goes, `build` removes the block and the report is
byte-identical to what its author committed. A multi-file report takes the block in its entry. A standalone HTML
report gets no block.

`reports/index.md` and the topic report lists flag a corrected report with "(corrected by ...)" after its summary. That
holds for standalone HTML reports too.

### Immutability

A report is immutable once committed, except to the session that owns it. Fixing a typo or a broken link is allowed. A
new finding goes in a new report, and the topic page is updated to match. Never rewrite another session's report.
Write a new one and link back to it.

The owning session may keep amending its report after each commit, so a long-running session can keep one running
report. The `session-report` skill's section 2 says how a session proves it owns a report, and how a later session
continues one.

The generated later-reports block is the one other change an earlier report takes. `build` writes it. Never hand-write
a forward link, such as a "Follow-up:" line, into an earlier report. Declare `follows` or `corrects` on the new report
instead.

Committing another session's report is allowed only to carry that regenerated block. Commit it with the new report
that changed it. Change nothing else in it.

## Topics

A topic page answers "what do we currently know about X?" The reader should not have to replay every report to learn
it. Pages sit flat in `topics/` with no nesting. The `area` field groups them in the index.

```markdown
---
area: Infrastructure
summary: "One line for the index."
reviewed: 2026-03-12
---

# Caching

What the topic covers and where its edges are.

## Current position

- A claim that is true as of the latest report ([report](../reports/2026/03/20260312-cache-eviction-study.md)).

## Open questions

## Related

## Reports

<!-- BEGIN GENERATED: reports (wiki build) -->
<!-- END GENERATED -->
```

- `area` names the index group. A page without one lands under "Other".
- `summary` is the page's line in the index.
- `reviewed` is the date someone last brought "Current position" up to date with the reports.

When a report changes the current position, update that topic's "Current position" in the same commit as the report.
Bump `reviewed` to the report's date at the same time. When a report only adds evidence, tagging it is enough.

### Claims

A reader acts on "Current position" without rereading the reports, so each claim must say what it rests on:

- State each claim so that evidence could prove it wrong. Use names, numbers, and absolute dates. "The nightly job
  finishes in 40 minutes as of 2026-03-12" can be checked. "The nightly job is slow" cannot.
- Link the report behind each claim. A claim with no report behind it needs one written first.
- Say plainly when a claim is not confirmed, at the end of its bullet, as in "the cause is suspected, not confirmed".
  An unmarked claim reads as confirmed.

### Open Questions

An open question is work not yet done, not a place to park doubt. Settle it before recording it whenever you can. When
a measurement, a test, or a read of the source would answer it, do that now. Write the result up as a report, and put
the answer in "Current position".

Record a question only when it cannot be settled now, such as when it needs access you lack or a decision someone else
owns. Each one names what would settle it: the measurement or test to run, or who decides.

Create a topic page when the first report needs it. The check fails on a tag with no page, which also catches typos.

### Splitting and Renaming

To split or rename a topic, re-tag the affected reports. That is a frontmatter edit, and no report moves. Leave the old
page as a short stub that points at the new pages.

### Concurrent Edits

Several sessions often write reports at the same time, all in the same checkout. The layout keeps them from colliding:

- Reports are new files, so they never conflict.
- `index.md`, `reports/index.md`, the topic report lists, and the later-reports blocks are generated
  deterministically from tracked files. Any session that regenerates them produces the same output.
- The only hand-edited shared text is a topic's "Current position". It changes only when a finding changes it.

Clones of one wiki collide on pull instead. Each side's new report changes the same lines of both indexes and of the
topic pages it tags, so a plain `git pull` stops on generated text. An index that merges cleanly is often stale, with
counts that miss the other side's reports. A rebase also skips the `pre-commit` hook, so nothing flags a replayed
commit that carries stale indexes.

`bin/wiki sync` pulls instead. It rebases the local commits onto the upstream branch, and the wiki's merge driver
merges only the hand-written text in each generated file. After each replayed commit, it runs `build`, stages only the
files `build` rewrote, and amends the commit, so every commit passes `check`. A conflict in hand-written text, such as
two edits to one "Current position" line, still stops it. Resolve the conflict, `git add` the file, and run
`bin/wiki sync --continue`.

- Sync refuses a checkout with uncommitted changes. It never stashes or stages another session's edits.
- The driver resolves generated text only under sync, the one place that rebuilds it. Under a plain `git pull` or
  `git merge`, the driver is git's ordinary text merge, so a pull stops as it always did. A clean merge there still
  needs `bin/wiki build` before the next commit.
- Git takes a driver's command only from config, never from a repo. A clone where `bin/wiki setup` never ran merges
  these files as plain text.

Sessions edit "Current position" directly, so topics do not go stale between review passes. The alternative is for
sessions only to tag reports. A periodic review pass then becomes the single writer of topic text. That removes the
conflicts, but topics lag until the next pass.

A collision is the signal to revisit this design. It looks like this: a session about to update a topic page finds
uncommitted edits in it that the session did not make. That session stops before committing the page, since a
commit by path would carry the other session's edits too. It tells its user which page collided. The user decides when
collisions are frequent enough to move to the alternative.

## References

`references/` holds external writings imported verbatim, such as articles, papers, and blog posts. They are sources,
not the wiki's own analysis. They carry a provenance block instead of report frontmatter, and they are never rewritten.

Convert an import to Markdown text rather than committing the original PDF or HTML. Text diffs, greps, and reads
better. Start each converted file with a provenance block that names the source, the URL, the capture date, and how it
was converted:

```markdown
> Source: Example Systems Journal, "Admission Policies for Small Caches"
> URL: https://example.com/papers/admission-policies
> Captured: 2026-03-12
> Converted: PDF to Markdown with pdftotext, tables fixed by hand
```

A figure that does not survive text extraction, such as a chart or a diagram, may be committed as a small image.
Crop it to the figure alone, never a full-page scan, and reference it from the Markdown.

### Importing a Reference

1. Fetch the source. Read a private source, such as a shared document, a wiki page, or a workspace page, through the
   authenticated connector for its service. Use a web fetch only for a public URL. Never paste a private document into
   a public tool to convert it.
2. Convert it to Markdown. Use a helper when one fits the format. `scripts/mediawiki2md.py` converts a MediaWiki page
   export. See "Import Tools".
3. Start the file with the provenance block above. Add a `License:` line when the source states one, as Wikipedia
   pages do.
4. Crop each figure that did not survive conversion, and commit it beside the file.
5. File it under `references/<slug>/`, or `references/<slug>.md` for a single file. Material that belongs to one
   project goes in that project's `external-research/` instead. See "Projects".
6. Commit it by path, on its own.

A reference holds the source and nothing else. Any analysis of it goes in a report that cites it.

## Notes

The `notes/` layer is optional. It holds personal notes, such as an Obsidian vault's, imported verbatim, one file per
note. Like a reference, a note is a source, not the wiki's own analysis. It carries a provenance block instead of
report frontmatter, and it is never rewritten. When a note holds a finding worth keeping, write a report that cites it
and update the topic page. Leave the note as it is.

- **Name.** `notes/YYYY/MM/YYYYMMDD-short-slug.md`, by note date. The date prefix keeps a bare filename unique, as it
  does for reports.
- **Provenance.** Each file starts with an HTML comment. It names the source file, the note date and where that date
  came from, the import date, and every change made on the way in. A change is an embed rewritten to a Markdown image
  link, a wikilink rewritten to a relative link, or a passage omitted and marked inline.
- **Images.** A note's embedded images go in a sibling `YYYYMMDD-short-slug-images/` folder.
- **Index.** `notes/README.md` lists every note by month. The import tool writes it, so do not edit its entries by
  hand. Its intro, the text above the first month heading, is yours to edit.
- **Extracts.** A note whose full text belongs in a more private repo, such as a 1-on-1, may be filed here as a
  work-only extract. The full note stays in the private repo. The extract leaves out the lines that are not plainly
  work content, and its provenance block says so. The index marks it "(work extract)".

Before importing notes into a wiki that others can read, screen each note for that audience by `rules/disclosure.md`.

## Projects

The `projects/` layer is optional. A wiki turns it on by tracking files under `projects/`. Git does not track an empty
directory, so the layer appears once the first project file is added.

Each project is a folder, `projects/<name>/`, with a `README.md` at its root. That README's `# H1` is the project's
entry in the index. The README stays short: one paragraph on what the project is, plus pointers to its spec. Each wiki
defines the layout inside a project folder in its own README.

External material that belongs to one project goes in its `external-research/` folder, not in `references/`. It
follows the rules for references: imported verbatim, with a provenance block, and never rewritten.

A topic that grows into a project gets a project folder. Earlier reports stay where they are. The project README links
back to the topic, and the topic's "Related" section links to the project.

## File Naming

- Filenames are lowercase kebab-case, such as `cache-eviction.md`.
- Reports are `YYYYMMDD-short-slug.md` under `reports/YYYY/MM/`.
- Notes are `YYYYMMDD-short-slug.md` under `notes/YYYY/MM/`.
- `README.md` is the one exception. It keeps the conventional uppercase.

## The Wiki Tool

`bin/wiki` runs the tool. It finds the wiki root by walking up from the working directory to the nearest `wiki.json`.
The walk stops at the repository's top. It never searches downward, so run it from inside the wiki. Every path it reads
or prints is relative to the wiki root.

```text
bin/wiki build    regenerate index.md, reports/index.md, the topic report lists, and the later-reports blocks
bin/wiki check    lint; fails on anything invalid or stale
bin/wiki stale    list topics with reports newer than their `reviewed` date
bin/wiki sync     rebase onto the upstream branch, rebuilding each replayed commit; see "Concurrent Edits"
bin/wiki setup    write this clone's merge driver and hooks config; see "Setup"
```

Git also runs `bin/wiki merge-driver` during a merge, through the config that `setup` writes. Sync runs
`bin/wiki sync-step` after each replayed commit. Neither is for running by hand.

`check` verifies these:

- Every report is named `YYYYMMDD-slug` and filed under the month in its name.
- No dated report sits at the wiki root.
- Every report has frontmatter with topics and a summary.
- A directory report has exactly one top-level `.md` carrying frontmatter.
- Every tagged topic has a page.
- Every `follows` and `corrects` value is a list naming an existing, earlier report other than this one, and no
  report names one target in both.
- Links inside the wiki, in reports, topics, and both indexes, resolve. A link that leaves the wiki root is not
  checked.
- `index.md`, `reports/index.md`, every topic's generated block, and every report's later-reports block are
  current.

`check` also warns about a topic page that no report tags, and about a standalone HTML report. A warning does not fail
the check.

Only git-tracked files under the wiki root count, and that includes staged files. A tracked file elsewhere in the
repository never appears in the wiki's index. A report another session has not added yet never appears in your index.
The flip side is that you must `git add` your own new report and any new topic page before running `build`. Otherwise
`build` leaves them out, and `check` does not lint them.

`index.md`, `reports/index.md`, and the blocks between the generated markers, on topic pages and reports, are output.
Never edit them by hand.

`stale` drives the periodic topic review. That is a model pass that reads each listed topic page and the reports newer
than its `reviewed` date. It then updates the current position or flags contradictions. It reads only new material, so
its cost tracks how much was written since the last pass, not the size of the wiki.

### Configuration

`wiki.json` at the wiki root sets the index heading and the line under it:

```json
{
  "title": "Engineering wiki",
  "intro": "Start here. Topics hold the current position on a subject; reports are the dated evidence behind them."
}
```

Both keys are required. `build` and `check` fail with an error naming the file when either is missing. The file is
also how the tool finds the wiki root.

## Import Tools

The plugin ships two import helpers beside the wiki tool. Run them from the plugin root, such as
`python3 ~/.claude/coding-standards-current/scripts/mediawiki2md.py`. A wiki that wants a shorter name can add a shim
like `bin/wiki`'s, which also honors `$CODING_STANDARDS_ROOT`. Both run on Python 3.9 with only the standard library.

### mediawiki2md

`scripts/mediawiki2md.py` converts a MediaWiki page export to GitHub-flavored Markdown. It needs `pandoc` on `PATH`.

```text
mediawiki2md.py page.mediawiki page.md
```

Pandoc's MediaWiki reader drops template content, which can gut a template-heavy page. The tool first expands the
templates that carry content: emphasis, collapsed sections, block quotes, message boxes, citations with their arXiv and
DOI links, and magic words. Then pandoc converts the page, and a cleanup pass fixes pandoc's leftovers. The template map
follows English Wikipedia, and internal wikilinks become `en.wikipedia.org` links. `File:` links are dropped, and
`<nowiki>` spans are kept as written.

Every other template, such as a hatnote, an infobox, or a maintenance banner, is dropped and logged to stderr. Read
that log after each run. When it names a template that carried content, extend the map in the script.

### obsidian2md

`scripts/obsidian2md.py` imports notes from an Obsidian vault into the `notes/` layer. It copies each note verbatim and
writes its provenance block. It rewrites only what Obsidian syntax needs, and it records each change in that block. The
vault is only read.

```text
obsidian2md.py inventory VAULT -o draft.json   draft a manifest
obsidian2md.py check work.json private.json    coverage and filename collisions
obsidian2md.py import work.json --group G      write notes, images, and the index
obsidian2md.py verify work.json                re-render, and compare with what is on disk
```

1. `obsidian2md.py inventory` drafts a manifest. It lists every note with a date, slug, and title guessed from the
   filename. Notes shorter than `--min-chars`, 40 by default, and attachments that no note embeds go to the `drop`
   list. `drop_why` says why each one is there.
2. Triage the draft. Decide which repo each note belongs in, and split the draft into one manifest per destination
   repo. Fix the dates, slugs, and titles. Set `group` so each import can be committed by topic.
3. `obsidian2md.py check` takes all the manifests together. It fails when a vault file is neither imported nor
   dropped. It also fails when a destination filename would match a file already in the repo, since a bare filename
   must stay unique to be cited.
4. `obsidian2md.py import` writes one manifest's notes. Use `--group` to write one group at a time, and commit each
   group as it lands.
5. `obsidian2md.py verify` re-renders every note and compares it with what is on disk. It also lists the notes whose
   body differs from the vault file. Those should be exactly the notes whose provenance block records a change.

Keep each manifest in the repo its notes go to, or in a scratchpad. A manifest names every note it imports, so a
manifest for a private repo never goes into a more public one.

The manifest is JSON. The loader rejects a key it does not know, so a typo fails instead of being ignored:

```json
{
  "vault": "/path/to/Vault",
  "vault_name": "Notes",
  "repo": "../..",
  "notes_dir": "notes",
  "imported": "2026-03-12",
  "drop": ["Inbox/empty.md", "Images/unused.png"],
  "note": [
    {"src": "Work/20260301 Cache sizing.md", "date": "20260301", "date_from": "title",
     "slug": "cache-sizing", "title": "Cache sizing", "group": "caching"},
    {"src": "Work/20260305 Weekly sync.md", "date": "20260305", "slug": "weekly-sync",
     "title": "Weekly sync", "extract": true, "drop_lines": ["- a line that is not plainly work"]},
    {"src": "Work/Release checklist.md", "date": "20260310", "date_from": "mtime",
     "slug": "release-checklist", "title": "Release checklist",
     "redact": [{"match": "^- \\*\\*Private:\\*\\*.*$", "replace": "- [omitted]",
                 "note": "One line omitted and marked inline."}]}
  ]
}
```

- `vault` and `repo` are absolute, or relative to the manifest. `--vault` and `--repo` override them.
- `vault_name` is shown in each provenance block. It defaults to the vault's folder name.
- `notes_dir` defaults to `notes`. `imported` defaults to today.
- `extract_note` optionally replaces the provenance text for extracts.
- `drop` lists the vault files that are not imported. `.obsidian/`, `.trash/`, `.DS_Store`, and Obsidian Bases
  (`*.base`) are never imported and need no entry. Canvas files are not converted: drop them, or export them by hand.
- Each note's `date` is `YYYYMMDD`, and decides its folder. `date_from` says where the date came from, and defaults to
  `title`:
  - `title`: the note's title
  - `content`: the note's body
  - `mtime`: the file's modified time, for an undated note
  - `month`: a title that gives only the month, with the day from the modified time
- `extract` makes the note a work-only extract. It removes the lines in `drop_lines`, and any trailing empty bullets.
- Each `redact` entry replaces a regex match. The import fails unless the pattern matches exactly `count` times, 1 by
  default. Its `note` goes in the provenance block.
- `inventory` also writes `triage`, `drop_why`, `shared_attachments`, and each note's `chars` and `embeds`. They inform
  the triage, and the loader ignores them.

The tool resolves an image embed such as `![[shot.png|300]]` the way Obsidian does: an exact path first, then the file
with that basename closest to the note. It copies the image into the note's `-images/` folder under a kebab-case name.
A wikilink such as `[[Note#Heading|alias]]` becomes a relative link when its target is in the same manifest. Any other
wikilink, and any embedded note, is left as it is, with a warning. Nothing inside fenced or inline code is rewritten.

`import` rebuilds `notes/README.md`. It keeps the intro, and keeps entries from other imports whose files still exist.
It replaces this manifest's entries, and groups all of them by month.

## Commit Messages

This section is the repository standard that the precedence rule in `rules/commit-style.md` defers to. A wiki is all
docs, so a type prefix carries no information.

- Write a plain descriptive subject with the first word capitalized: `Add hit-ratio figures to the eviction study`.
- Never use a conventional-commit prefix such as `docs:` or `fix:`.
- A topic prefix is fine when it names the subject area rather than a change type: `caching: close out sizing notes`.
- Commit only the paths your change touched, with `git commit -- <paths>`. Never use `git add -A` or `git commit -a`.
  Another session may have work in progress in the same checkout. Earlier reports whose later-reports block your
  report changed count as touched.

The `commit-msg` hook enforces the subject style. The `pre-commit` hook runs `bin/wiki check`.

## Agent Rules

- Commit by path. Several sessions work in one checkout at once.
- Pull with `bin/wiki sync`, never a plain `git pull`. Sync only on a clean checkout. When other sessions have
  uncommitted work in it, wait for them, or sync in a clone of your own.
- Write a report in this order:
  1. Add frontmatter, and tag existing topics. Create a topic page only when none fits. Name the earlier reports
     this one follows or corrects.
  2. Update the topic's "Current position" and `reviewed` when the finding changes it.
  3. Stage the new files: `git add -- <report> <new topic pages>`. The tool sees only tracked and staged files.
  4. Run `bin/wiki build`.
  5. Commit the report, `index.md`, `reports/index.md`, every touched topic page, and every earlier report whose
     later-reports block changed, together.
- Before committing to a wiki that others can read, screen the content for that audience by `rules/disclosure.md`.
  Git keeps whatever a commit carries, even after a revert.
- Never hand-edit `index.md`, `reports/index.md`, a topic's generated "Reports" block, or a report's later-reports
  block.
- Never rewrite another session's committed report. Write a new one and link back. A session may keep amending a
  report it owns.
- To pick up an earlier line of work, read the topic page first, then the reports it links. Do not search history
  first.

## Setup

The templates live in `templates/wiki/` beside this file. To set up a wiki:

1. Copy `bin/wiki`, `.githooks/pre-commit`, `.githooks/commit-msg`, `.gitattributes`, and `wiki.json` into the wiki
   root. Keep `bin/wiki` and the hooks executable.
2. Edit `wiki.json` to name the wiki.
3. Import the wiki profile from the wiki's `CLAUDE.md` with `@~/.claude/coding-standards-current/profiles/wiki.md`.
4. Write the wiki's `README.md`, with its repository-specific rules.
5. Run `bin/wiki setup` once in each clone, from inside the wiki. It sets `core.hooksPath` to the wiki's `.githooks`,
   and defines the merge driver that `.gitattributes` names. The hooks and attributes are tracked, but both settings
   are local config, so a fresh clone needs it again. Setup writes paths from the repository's top, so it works for a
   wiki in a subdirectory too. Running it again is safe.

`bin/wiki` is a shim. It runs `scripts/wiki.py` from `$CODING_STANDARDS_ROOT` when that is set, and otherwise from
`~/.claude/coding-standards-current`, the link the coding-standards plugin keeps. A wiki that wants stability instead
of tracking the plugin can vendor the tool. Replace the shim with a copy of `wiki.py` at `bin/wiki`, so the hooks and
docs keep working unchanged.

### A Wiki in a Subdirectory

A wiki in a directory of a larger repository follows the same setup, with that directory as the wiki root. Hooks need
care, because `core.hooksPath` is one setting for the whole repository.

- `bin/wiki setup` sets `core.hooksPath` to the hooks directory's path from the repository's top, such as
  `docs/wiki/.githooks`. Git resolves a relative path from the top of the working tree. The `.gitattributes` patterns
  stay as the template has them, since git reads a nested `.gitattributes` relative to its own directory.
- Start each hook with `cd "$(dirname "$0")/.."`. Git runs a hook from the repository's top. The hooks call `bin/wiki`
  by a path relative to the wiki root. The hook's `$0` is its path from the top, so this lands in the wiki root.
- Expect the hooks to run on every commit in the repository, including commits that never touch the wiki. `pre-commit`
  runs `bin/wiki check` on all of them. `commit-msg` rejects conventional-commit subjects in all of them.
- A repository whose other commits use those prefixes cannot enable the wiki's hooks this way. Run
  `bin/wiki setup --no-hooks`, which defines only the merge driver, and run `bin/wiki check` from CI or by hand.
- A repository that already sets `core.hooksPath` has one hooks directory. `setup` leaves it alone, still defines the
  merge driver, and exits with an error that says so. Add the wiki's checks to that directory.
