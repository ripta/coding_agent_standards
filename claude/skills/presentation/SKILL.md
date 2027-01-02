---
name: presentation
description: |
  Use this skill to build a slide deck from existing source material: research, proposals,
  ADRs, ARCHITECTURE.md, design docs, implementation reports, or code. It builds either a
  terminal deck for presenterm or a fullscreen, animated HTML deck in one self-contained
  file. It inventories how much detail the sources hold, asks how much the main deck and the
  appendix should carry, then writes the slides with speaker notes, and d2 diagrams only
  where a shape carries the claim. Triggers: "/presentation <topic>", "make a deck/slides/talk
  about X", "presenterm deck for X", "HTML deck/slides for X". DO NOT trigger for a .pptx or
  Google Slides deck, an HTML explainer page that scrolls (walkthrough), or a written report
  (session-report).
model: opus
allowed-tools: Agent, AskUserQuestion, Bash, Read, Write, Edit, Glob, Grep
---

You build one deck from material that already exists. You do not research the topic. You decide what matters in the
sources, cut the rest, and lay what remains out as slides a person can present.

A deck has one of two formats. A presenterm deck is `slides.md`, which runs in a terminal. An HTML deck is `deck.html`,
which runs fullscreen in a browser, with motion. The steps up to the outline are the same for both. Writing and
checking branch by format.

The deck runs top-down. The main slides carry the answer and the evidence at the depth the user picks. The appendix
carries the detail behind them, for questions.

## Bundled files

Read these before writing any slide. They live in this skill's directory (`${CLAUDE_SKILL_DIR}`, or beside this file if
that variable is unset).

- `style.md`: the spine, the detail tiers, the density limits, the slide types, and the speaker-note styles. It is the
  authority on what a slide may hold, in either format
- `presenterm.md`: the presenterm syntax this skill writes, for presenterm 0.15.0 and later
- `check.py`: static checks on a written presenterm deck. presenterm cannot render from a non-interactive shell, so
  this is the only check you can run yourself
- `html.md`: how an HTML deck is written: the slide vocabulary, motion, themes, and how to check the rendered deck.
  Read it only for an HTML deck
- `html_deck.py`: lists and checks themes, checks an HTML deck's `slides.html`, and builds `deck.html`
- `html/`: the engine, the page template, and the shipped themes that `html_deck.py` builds from

## Workflow

### Step 1: Detect, without asking

No question belongs in this step.

1. Note whether the request names a format: presenterm, a terminal deck, HTML, or a browser deck
2. Run `presenterm --version`, unless the request names HTML. Missing, or below 0.15.0, rules out the presenterm
   format. That release added d2 rendering. When the request names presenterm, stop and tell the user to upgrade, with
   `brew upgrade presenterm` on macOS
3. Run `python3 "${CLAUDE_SKILL_DIR}/html_deck.py" themes`, unless the request names presenterm. Record each valid
   theme's `ref`, name, and description, saved themes first
4. Run `command -v d2` and `command -v mmdc`. Record which exist. Neither is a reason to stop yet
5. Read `TERM_PROGRAM` and `TERM`. Only kitty honors `font_size`
6. Read the preference file. See "Preferences"
7. Resolve the topic to source files. See "Finding sources"

### Step 2: Inventory the sources

Read the primary sources yourself. They are the material the deck is built from, and a summary of them is not enough.
When there are more than five long documents, or the sources include code, fan out up to four `Explore` subagents in
one message. Give each a set of files and this brief:

> You are inventorying source material for a slide deck about `<topic>`. This is read-only. Do not modify any file.
> Return a list of topics. For each, give a one-line statement of the finding, the exact `file:line` it comes from,
> every number, date, and name it rests on, and whether it is a structure, a flow, a sequence, a comparison, a
> quantity, or a decision. For a structure, flow, or sequence, give how many parts and links it has, and whether one
> sentence states it. Mark anything you infer as a guess.

Then build the inventory. Each row is one topic with:

- The finding, as a claim a slide title could carry
- Its tier, headline, supporting, or deep, by the definitions in `style.md`
- Its source, as `file:line`
- The best visual for it: none, a key number, a table, a code excerpt, or a d2 diagram. None is the default. A diagram
  must pass the test in `style.md` "Diagrams"

Write the spine: the one sentence the audience should believe or do when the deck ends. The headline topics are the
ones the spine rests on.

Stop when the sources are too thin. They are too thin when there are fewer than three headline topics, or when a
headline has no source behind it. Tell the user what is missing, and name the skill that would fill it:
`deep-research` for an external question, `architecture-exploration` for how a codebase works, `rca` for why something
failed, or `session-report` to write up work done in a session. Do not fill the gap yourself.

### Step 3: Ask once, up front

Make one AskUserQuestion call. Build its options from the inventory's counts, never from abstract labels.

1. Main-deck depth. Offer headlines only, with supporting detail in speaker notes, and headlines plus supporting
   slides. Give each option its slide count and a rough talk length, at one to two minutes per main slide
2. Appendix depth. Offer none, supporting, and supporting plus deep, each with its slide count
3. Format and look. Ask it every time, unless the request names a format. Never save the answer, since each talk picks
   its own. Make it one question:
   - When the format is open, offer presenterm first, then HTML with up to two valid themes from Step 1, saved ones
     first, then the shipped `default`. When presenterm was ruled out in Step 1, leave it off and say why
   - When the request names HTML, offer up to four valid themes instead
   - Say in the question that the user may instead name another saved theme, point to a visual identity, or describe
     one. A visual identity can be a brand guide, a style sheet, or an existing page. `html.md` "Making a theme" turns
     a pointer or a description into a theme
4. Speaker-note style, `checklist` or `script`, when the preference file has none and the request did not say. See
   `style.md` "Speaker notes"
5. The output directory, when the preference file has none or it no longer exists

When there are still free slots, add the unresolved source questions from Step 1, such as two subsystems matching the
topic. When more than four questions remain, ask the four that unblock the most work. State the rest as assumptions in
the Step 4 outline.

Write the preference file when the answers set a value it lacked.

### Step 4: Outline, then wait for approval

Write the outline in the reply, then ask the user to approve or change it. This is the review gate. Do not write the
deck before the user approves.

- The spine, in one sentence
- The format, and for an HTML deck its theme. A theme made from a pointer or a description shows its name, its colors,
  its fonts, and any color `theme-check` made you change. Offer to save it under a name the user picks, per `html.md`
  "Making a theme"
- Every slide in order: its number, its slide type from `style.md`, its claim title, and its visual. For an HTML deck,
  name the slide's motion too: its entrances, and each step it waits for
- For each diagram, the shape it shows that a sentence cannot, such as "two paths merge at the queue"
- The appendix slides, each with the main slide it backs
- What the inventory cut, in one line per topic, so the user can pull one back in
- Any assumptions from Step 3
- Any diagram the deck needs that cannot render, and the install that fixes it: `brew install d2` for d2, or
  `npm install -g @mermaid-js/mermaid-cli` for a Mermaid-only chart

When the user changes the outline, revise it and show it again. Do not start writing until it is approved.

### Step 5: Write the deck

Create `<dir>/YYYYMMDD-<slug>/`, with today's date and a kebab-case slug naming the subject, not the activity. On a
collision, extend the slug. Never overwrite an existing deck.

For an HTML deck, follow "Writing an HTML deck" below instead of the rest of this step.

Write `slides.md` in that directory. Copy every local image the deck shows into `assets/` beside it. presenterm cannot
load remote images.

- Front matter sets `title`, `sub_title`, `author`, `date`, and `theme`. Use the preference file's `theme` as
  `theme: { name: <theme> }` when it is set. Otherwise write the `light`/`dark` pair from `presenterm.md`
- Follow the slide types, density limits, and diagram rules in `style.md`. The outline's slide types decide each
  slide's layout
- Every number, date, and name on a slide comes from the inventory, with its source in the speaker note or on the
  `Sources` slide. Never round or restate a number differently from its source
- Write every main slide's speaker note in the chosen style
- Start the appendix with a divider slide titled `Appendix`. `check.py` relaxes the density limits from there on
- Emit `font_size` only when Step 1 found kitty

#### Writing an HTML deck

Read `html.md` first.

1. When the theme came from a pointer or a description, save it where the user approved in the outline. Otherwise keep
   it in the scratchpad, and pass its path to the build

2. Render each d2 diagram to `assets/<name>.svg`, with its `theme-overrides` taken from the deck theme's colors. Copy
   every other local image the deck shows into `assets/`

3. Write `slides.html` in the deck directory, in the vocabulary `html.md` defines. The presenterm deck's rules still
   hold. Follow the outline's slide types and `style.md`'s limits, and source every number. Give every main slide a
   speaker note, and start the appendix with a divider

4. Build it:

   ```sh
   python3 "${CLAUDE_SKILL_DIR}/html_deck.py" build <deck>/slides.html --theme <ref or path> --title "<title>" \
     --notes <checklist|script>
   ```

   The build runs the HTML check first, and writes `deck.html` only when it finds no error

### Step 6: Check

```sh
python3 "${CLAUDE_SKILL_DIR}/check.py" <deck>/slides.md --notes <checklist|script>
```

For an HTML deck, run `python3 "${CLAUDE_SKILL_DIR}/html_deck.py" check <deck>/slides.html --notes <checklist|script>`
instead, and rebuild after each fix. Then check the rendered deck as `html.md` "Checking the rendered deck" says.

Fix every error. Fix each warning by splitting the slide or demoting content to the notes or the appendix, as `style.md`
says. Fix a thin-diagram warning by replacing the diagram with the sentence it says. Do not raise a limit to silence a
warning. A warning that is right to keep, such as a five-column comparison table the claim needs, stays. Say why in the
report.

Re-run until no errors remain.

An error that `d2` or `mmdc` is not installed is the user's to fix. Leave the diagram in place. Stop, and give the
install command in the report. Do not delete a diagram, or turn it into a table, to clear the error. The exception is a
Mermaid-only chart when the user declines to install `mmdc`, which `style.md` turns into a table.

### Step 7: Report

For an HTML deck, give the user:

- The absolute path to `deck.html`, and to `slides.html` for edits. Open `deck.html` with `open <path>`
- The spine, and the slide count, split into main and appendix
- The theme, and where a new theme was saved
- Any warnings left, with the reason for keeping each
- The keys: `→` and `←` to step, `O` for the overview, `S` for notes, `F` for fullscreen, and the rebuild command
- What you checked in the browser, slide by slide, or that the layout is unchecked

For a presenterm deck, give the user:

- The absolute path to `slides.md`
- The spine
- The slide count, split into main and appendix
- Any warnings left, with the reason for keeping each
- The commands to run it, with absolute paths:
  - `presenterm --validate-overflows <path>` to catch a slide too tall for the terminal
  - `presenterm <path>` to rehearse, with reload on save
  - `presenterm --publish-speaker-notes <path>`, and in a second terminal
    `presenterm --listen-speaker-notes <path>`, to see the notes beside the deck

You cannot see the rendered deck. Say so, and ask the user to report any slide that looks wrong. A correction that is a
style rule belongs in `style.md`, so later decks get it too.

## Preferences

Preference file: `~/.config/coding_agent_standards/presentation.json`. It is machine-local state. Never edit it into
this skill, and never commit it.

```json
{
  "default_dir": "/abs/path/to/decks",
  "theme": "light",
  "speaker_notes": "checklist"
}
```

- `default_dir`: where deck directories are created
- `theme`: a presenterm theme name that pins every deck to one theme. When it is absent, decks use the `light`/`dark`
  pair, which follows the terminal's background
- `speaker_notes`: `checklist` or `script`

The file never holds a format. Step 3 asks for it on every deck whose request does not name one. HTML themes are not
in this file either. They live in `~/.config/coding_agent_standards/presentation-themes/`, per `html.md` "Themes".

Precedence, for each key:

1. A value in the user's request applies to this deck only. Update the file only when the user says to make it the
   default
2. Otherwise the file's value
3. Otherwise ask in Step 3, then write the answer to the file. `theme` is never asked. Leave it absent until the user
   names one

Validate what the file holds. When `default_dir` no longer exists, or a value is outside its allowed set, treat that
key as missing.

## Finding sources

1. Paths in the request are the sources. Read them, and the documents they link to that the topic needs
2. Otherwise search the current project for the topic. Look in `spec/`, `docs/`, `research/`, `ARCHITECTURE.md`,
   `README.md`, ADR and proposal directories, and the session-report directories,
   `project_dir` and `default_dir`, from `~/.config/coding_agent_standards/session-report.json`
3. Search with the topic's distinctive words and their synonyms. "AWS cost" also matches `billing`, `spend`, `CUR`, and
   `Cost Explorer`
4. When the topic names code, find its entry points, its tests, and the proposal or ADR that introduced it

More than one plausible set of sources is an ambiguity for Step 3. Finding nothing is the thin-sources stop in Step 2.

## Rules

- Detect everything in Step 1 before asking. Ask once, in Step 3. The outline in Step 4 is the review gate, and its
  approval is a question like any other. Do not write the deck until the outline is approved
- Build the deck only from the sources. Do not research the topic. When the sources are too thin, stop and name the
  skill that fills the gap
- Every number, date, and name on a slide traces to a source line in the inventory. Do not round it, restate it, or
  invent it
- `style.md` sets the density limits. Split or demote content to meet them. Never shrink content, and never raise a
  limit to pass `check.py`
- Draw a diagram only when its shape is the claim, per `style.md`. Draw it in d2. Use Mermaid only for the chart kinds
  `style.md` lists, and only when `mmdc` exists. A chart of data follows `style.md` "Charts"
- Write only inside the new deck directory, plus the preference file, and a theme the user approved saving. Never
  overwrite an existing deck. Commit the deck by path when its directory is in a git repo, unless the user or the
  project forbids commits. Never push
- Run `check.py`, or `html_deck.py check` for an HTML deck, and fix its errors before reporting. A missing `d2` or
  `mmdc` is the exception: report the install command and keep the diagram. Hand the user the commands to see a
  presenterm deck, since you cannot render it yourself
- Never write an HTML deck's own script or styles. The engine and the theme own them. A missing feature goes into the
  engine, with a test
- Never commit a theme drawn from a private repo or a team's brand into this skill. It is a saved theme on the user's
  machine
