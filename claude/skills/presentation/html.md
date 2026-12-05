# HTML Decks

An HTML deck is a fullscreen deck for a browser. It has motion: entrances, step reveals, count-up numbers, and story
bars along the top. It is one self-contained file that opens anywhere, with no server and no install.

The deck has two files in its directory:

- `slides.html` is the source. You write it. It holds only `<section>` slides in the vocabulary below
- `deck.html` is the build. `html_deck.py build` writes it from `slides.html`, the engine in `html/`, and a theme. Never
  edit it by hand. Edit `slides.html` and build again

`style.md` still governs what a slide holds: the spine, the tiers, the density limits, and the notes. This file says how
those slides are written in HTML.

## The engine

`html/engine.js` and `html/engine.css` are the engine. The build inlines both into every deck, so every deck behaves
the same. Do not write a deck's own script or styles. `html_deck.py check` rejects `<script>`, `<style>`, `<link>`, and
event handlers in `slides.html`. When a deck needs something the engine lacks, change the engine here, with a test, so
every later deck gets it.

What the engine gives every deck:

- `→`, space, Enter, or a click on the right two thirds advances. `←`, Backspace, or a click on the left third goes
  back. Home and End jump to the ends
- The story bars along the top show progress. A click on a bar jumps to that slide
- `O` opens an overview grid of every slide. The arrows move through it, Enter opens a slide, and `Esc` closes it
- `S` shows the current slide's speaker notes in a panel along the bottom
- `F` toggles fullscreen
- The URL hash names the slide, as `#4`. A reload reopens the same slide, so rehearsing while editing keeps its place
- Printing gives one page per slide, in its finished state
- The canvas is 1600 by 900 and scales to fit the window, with the rest letterboxed
- Under reduced motion, every entrance is instant, and each step still appears on its own press

## Slides

Each slide is a `<section>` holding exactly one `.frame` and at most one speaker note:

```html
<section>
  <div class="frame">
    <h2 class="h1 anim">Compute is 70% of spend</h2>
    <p class="body anim" style="--d:1">Storage and egress share the rest</p>
  </div>
  <aside class="notes">- 70% is compute, from the November bill
- storage 18%, egress 12%</aside>
</section>
```

Everything is sized for the 1600 by 900 canvas. Never set a font size, a color, or a layout inline. The only inline
style a slide may set is a custom property: `--d` for a stagger step, `--cols` for the card count in a row, and
`--split` for a column split such as `--split: 3fr 2fr`.

### Frames

- `frame`: the theme's main background
- `frame alt`: the theme's statement color, for the spine, the ask, and a takeaway. Use it for two or three slides at
  most, so it keeps its weight
- `frame deep`: the theme's secondary background, for a beat that should feel different, such as a divider
- `frame left`: aligns the content to the start instead of the center. Use it for bullet slides and appendix slides

### Type

- `kicker`: a small uppercase label above a title
- `mega`: a huge uppercase title, for the title slide and dividers
- `h1`: a claim title
- `h2`: a smaller title or a follow-up line
- `body`: a line of supporting text
- `fine`: a footnote pinned to the bottom
- `backs`: the `Backs:` line under an appendix slide's title
- `hl`: the one word or number that carries the claim, in the accent color. Add `sweep` to underline it once after the
  entrance
- `muted` and `danger`: muted text, and a warning color for one word
- `mono`: inline code-styled text. `<code>` does the same

### Slide types

These are the HTML forms of the types in `style.md` "Slide types".

- Divider: `<section data-divider>`, then a frame with a `mega` or an `h1`. It needs no speaker note
- Statement: an `alt` frame with one `h1`. Put the spine and the ask here
- Claim and evidence: an `h1`, then one visual. Beside it, up to three bullets go in `<div class="cols">`
- Key number: a `kicker`, then `<div class="huge" data-count="240">240</div>` with one `body` line under it. Two
  numbers side by side go in `<div class="numbers">`. Mark the one that carries the claim `accent`
- Cards: `<div class="cards">` of up to four `<div class="card">`, each with `n` for a big number or `tag` for a
  mono label, `t` for its title, and `s` for one line under it. Mark the card that is the risk `bad`. Set `--cols` when
  there are not three
- Ladder: `<div class="ladder">` of `<div class="rung">` rows, each with `g` for its grade, `c` for its claim, and
  `who` for a pill. Mark the cheap end `good` and the costly end `bad`
- Bullets: `<ul class="bullets">`, up to five items
- Comparison: `<div class="cols">` with two children, each led by an `<h3>`
- Table: `<table class="table">` with a `<thead>`. Mark number columns `num`, and the one row that matters `key`
- Code: `<pre class="code">`, with the lines to look at wrapped in `<mark>`
- Diagram or image: `<figure class="figure"><img src="assets/name.svg" alt="what it shows"></figure>`
- Word beat: `<div class="words mega">` of short `<span>`s that pop in one after another, such as three verbs
- Title decoration: `<svg class="rings">` with four circles, as the title slide in "Example" shows

Any element with `data-count` shows its final number as its text, and the engine counts up to it on each visit. The text
must match `data-count`, so the overview, print, and reduced motion show the right number.

### Motion

- `anim` rises in when the slide opens. `popin` pops in. Stagger them with `style="--d:N"`, where each step adds a
  beat
- `step` waits for a press, then pops in. Steps appear in document order
- Every entrance replays each time the slide is shown

Motion follows `style.md` "Reveals". A step is a beat in the talk, such as the answer after a question, or the next item
in a sequence the presenter walks through. Most slides need entrances and no steps. Never put a step in the appendix.

### Appendix

Mark the appendix divider `<section data-appendix data-divider>`. The density limits stop there, as in `check.py`.
Every appendix slide carries a `backs` line naming the main slide it backs.

### Diagrams

A diagram follows `style.md` "Diagrams" and is drawn in d2, as in a presenterm deck. Render it to SVG with
`d2 --layout elk <name>.d2 assets/<name>.svg`. Its `vars.d2-config.theme-overrides` use the deck theme's colors, so the
diagram matches the slides. The build inlines every file under `assets/` into `deck.html`.

## Themes

A theme is a JSON file that sets the deck's colors and fonts. Every color the engine draws comes from it.

```json
{
  "name": "Default",
  "description": "Neutral slate with a blue accent and light statement slides, in the system fonts",
  "colors": {
    "ink": "#0b0e13", "bg": "#161b24", "bg_glow": "#243044", "deep": "#1f3a5f",
    "text": "#eef1f6", "muted": "#a3acbb", "accent": "#6ea8ff", "accent_2": "#7dd3c0", "danger": "#ff8a7a",
    "alt_bg": "#f2f4f7", "alt_text": "#161b24", "alt_accent": "#2357c6"
  },
  "fonts": {
    "display": "ui-sans-serif, system-ui, sans-serif",
    "body": "ui-sans-serif, system-ui, sans-serif",
    "mono": "ui-monospace, Menlo, monospace",
    "stylesheets": []
  }
}
```

- `ink` is the letterbox and the darkest shade. `bg` is the main slide background, and `bg_glow` its highlight
- `deep` is the secondary background. `alt_bg`, `alt_text`, and `alt_accent` are the statement slide
- `accent` marks the claim. `accent_2` marks labels and mono tags. `danger` marks a risk
- `stylesheets` may list Google Fonts URLs. Offline, the deck falls back to the font stack, so the stack names a close
  system font

`html_deck.py theme-check` validates a theme. It rejects any value that is not plain color or font syntax, since the
values land inside the deck's styles. It checks contrast to WCAG 2.2 AA: 4.5:1 for text and muted text on their
backgrounds, and 3:1 for the accents.

### Where themes come from

- The skill ships `html/themes/default.json`, a neutral theme
- Saved themes live in `~/.config/coding_agent_standards/presentation-themes/`, one JSON file each. A saved theme
  shadows a shipped one with the same file name
- `html_deck.py themes` lists both, with each one's name, description, and whether it is valid

A team's or a company's visual identity is a saved theme. It never lands in this repo, which is public. The same goes
for any theme drawn from a private repo or an internal brand guide.

### Making a theme

When the user points to a visual identity, read it: a brand guide, a style sheet, an existing deck or page, or a
screenshot. Take its background, text, and accent colors and its fonts. Map them onto the theme's keys. When the user
describes a look instead, choose colors and fonts that match the description.

Either way, write the theme to the scratchpad and run `theme-check` on it. Fix every contrast error by adjusting the
color the source left least specified, and say which you changed. Show the theme in the outline, and offer there to save
it to the saved themes directory under a name the user picks.

## Checking the rendered deck

`html_deck.py check` reads `slides.html` statically. It cannot see the layout. When a browser automation tool is
available, such as Chrome DevTools, open `deck.html` and look at every slide. Look for text that overflows its frame,
text that collides with the story bars or the footnote, and a step that never appears. Without one, say that the layout
is unchecked, and ask the user to look.

Start the browser with reduced motion off when the tool allows it. With reduced motion on, every entrance is instant, so
a screenshot cannot show whether the motion works.

## Example

A short deck about a build cache, with one slide of each type. The numbers are synthetic.

```html
<section>
  <div class="frame">
    <svg class="rings" viewBox="0 0 1600 900" aria-hidden="true">
      <circle cx="1300" cy="200" r="160" style="--d:0"/><circle cx="1300" cy="200" r="160" style="--d:1"/>
      <circle cx="1300" cy="200" r="160" style="--d:2"/><circle cx="1300" cy="200" r="160" style="--d:3"/>
    </svg>
    <p class="kicker anim" style="--d:0">build team · 2026-12-04</p>
    <h1 class="mega anim" style="--d:1">Faster<br><span class="hl">builds</span></h1>
    <p class="body anim" style="--d:2">Where the time goes, and what a shared cache saves</p>
  </div>
  <aside class="notes">- title
- the cache, then the ask</aside>
</section>

<section>
  <div class="frame alt">
    <h2 class="h1 anim">Most build time is <span class="hl sweep">waiting on a cold cache</span>.</h2>
  </div>
  <aside class="notes">- the spine</aside>
</section>

<section>
  <div class="frame">
    <p class="kicker anim">Median build, in minutes</p>
    <div class="numbers">
      <div><div class="huge" data-count="38">38</div><p class="body">today</p></div>
      <div class="step"><div class="huge accent">9</div><p class="body">with a shared cache</p></div>
    </div>
  </div>
  <aside class="notes">- 38 today, 9 in the trial</aside>
</section>

<section>
  <div class="frame">
    <h2 class="h1 anim">A hit costs nothing</h2>
    <div class="ladder">
      <div class="rung step"><span class="g">hit</span><span class="c">The output is reused</span><span class="who good">seconds</span></div>
      <div class="rung step"><span class="g">miss</span><span class="c">Everything rebuilds</span><span class="who bad">minutes</span></div>
    </div>
  </div>
  <aside class="notes">- a miss is the cold path</aside>
</section>

<section>
  <div class="frame">
    <h2 class="h1 anim">Two ways a cache goes cold</h2>
    <div class="cards" style="--cols:2">
      <div class="card popin" style="--d:1"><div class="tag">new_runner</div><div class="t">A fresh machine starts empty</div></div>
      <div class="card bad popin" style="--d:2"><div class="tag">key_change</div><div class="t">A toolchain bump clears it</div><div class="s">Every job rebuilds</div></div>
    </div>
  </div>
  <aside class="notes">- key changes hurt most</aside>
</section>

<section>
  <div class="frame deep">
    <div class="words mega"><span class="popin" style="--d:0">Fetch.</span><span class="popin" style="--d:1">Build.</span></div>
  </div>
  <aside class="notes">- the two phases every job runs</aside>
</section>

<section>
  <div class="frame">
    <h2 class="h1 anim">Local and shared caches differ</h2>
    <div class="cols anim" style="--d:1">
      <div><h3>Local</h3><ul class="bullets"><li>Lost with the runner</li></ul></div>
      <div><h3>Shared</h3><ul class="bullets"><li>Survives every runner</li></ul></div>
    </div>
  </div>
  <aside class="notes">- shared needs one bucket</aside>
</section>

<section>
  <div class="frame">
    <h2 class="h1 anim">The trial cut every job</h2>
    <table class="table anim" style="--d:1">
      <thead><tr><th>Job</th><th class="num">Before</th><th class="num">After</th></tr></thead>
      <tbody><tr><td>unit</td><td class="num">12</td><td class="num">4</td></tr><tr class="key"><td>integration</td><td class="num">26</td><td class="num">5</td></tr></tbody>
    </table>
    <p class="fine">Minutes, median of the trial week.</p>
  </div>
  <aside class="notes">- integration gained most</aside>
</section>

<section>
  <div class="frame">
    <h2 class="h1 anim">Turning it on is one line</h2>
    <pre class="code anim" style="--d:1">cache:
  backend: <mark>shared</mark></pre>
  </div>
  <aside class="notes">- per repo, no code change</aside>
</section>

<section>
  <div class="frame">
    <h2 class="h1 anim">Jobs read the cache first</h2>
    <figure class="figure anim" style="--d:1"><img src="assets/flow.svg" alt="Each job checks the shared cache before it builds"></figure>
  </div>
  <aside class="notes">- the d2 diagram, rendered to SVG</aside>
</section>

<section data-appendix data-divider>
  <div class="frame"><h2 class="mega">Appendix</h2></div>
</section>

<section>
  <div class="frame left">
    <h2 class="h2">What a cache key holds</h2>
    <p class="backs">Backs: Two ways a cache goes cold</p>
    <ul class="bullets"><li>The toolchain version</li><li>The lockfile hash</li><li>The target platform</li></ul>
    <p class="body"><span class="muted">Muted</span>, <span class="danger">danger</span>, and <span class="mono">mono</span> text.</p>
  </div>
</section>
```
