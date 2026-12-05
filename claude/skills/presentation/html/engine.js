/*
 * HTML deck engine. html_deck.py inlines this file into every deck, so a deck is one file with no dependencies.
 *
 * The deck's markup is a .deck element holding a .deck-canvas of <section> slides. Each slide holds one .frame and
 * an optional <aside class="notes">. Elements marked .step appear one press at a time. html.md is the authoring
 * contract.
 *
 * The position logic, the hash format, and the key map are plain functions with no DOM, so engine.test.mjs runs them
 * in node. mountDeck wires them to the page.
 */
'use strict';

const DECK_W = 1600;
const DECK_H = 900;

const DECK_HINT = '← → space or click to advance · O overview · S notes · F fullscreen';

/*
 * The deck's position: which slide is current, and how many of its steps are shown.
 *
 * next() shows the next step, then moves to the next slide with none shown. prev() hides the last shown step, then
 * moves to the previous slide with all of its steps shown, so stepping back retraces the talk. Each call returns
 * 'slide', 'step', or null when nothing moved.
 */
function createPosition(stepCounts) {
  const last = stepCounts.length - 1;
  let slide = 0;
  let step = 0;

  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));

  return {
    get slide() { return slide; },
    get step() { return step; },

    go(index, shown = 0) {
      slide = clamp(index, 0, last);
      step = clamp(shown, 0, stepCounts[slide]);
      return 'slide';
    },

    next() {
      if (step < stepCounts[slide]) {
        step += 1;
        return 'step';
      }

      if (slide < last) {
        slide += 1;
        step = 0;
        return 'slide';
      }

      return null;
    },

    prev() {
      if (step > 0) {
        step -= 1;
        return 'step';
      }

      if (slide > 0) {
        slide -= 1;
        step = stepCounts[slide];
        return 'slide';
      }

      return null;
    },
  };
}

// The URL hash names the current slide, 1-based, as #3. A reload then reopens the same slide while rehearsing.
function parseHash(hash, count) {
  const m = /^#(\d+)$/.exec(hash || '');
  if (!m) return null;

  const n = Number(m[1]);
  return n >= 1 && n <= count ? n - 1 : null;
}

function formatHash(index) {
  return `#${index + 1}`;
}

/*
 * Maps a key to an action. Enter and space map to nothing while the overview is open, so the focused thumbnail's own
 * click handles them.
 */
function keyAction(key, overviewOpen) {
  if (overviewOpen) {
    const moves = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down' };
    if (key in moves) return `overview-${moves[key]}`;
    if (key === 'Escape' || key === 'o' || key === 'O') return 'overview-close';
    if (key === 'f' || key === 'F') return 'fullscreen';
    return null;
  }

  if (['ArrowRight', 'ArrowDown', 'PageDown', ' ', 'Enter'].includes(key)) return 'next';
  if (['ArrowLeft', 'ArrowUp', 'PageUp', 'Backspace'].includes(key)) return 'prev';
  if (key === 'Home') return 'first';
  if (key === 'End') return 'last';
  if (key === 'o' || key === 'O') return 'overview-open';
  if (key === 's' || key === 'S') return 'notes';
  if (key === 'f' || key === 'F') return 'fullscreen';
  return null;
}

// Where a grid move lands, given the columns that fit right now. Moves stop at the ends instead of wrapping.
function overviewTarget(at, move, cols, count) {
  const delta = { left: -1, right: 1, up: -cols, down: cols }[move];
  return Math.min(count - 1, Math.max(0, at + delta));
}

function mountDeck(doc, win) {
  const deck = doc.querySelector('.deck');
  const canvas = deck.querySelector('.deck-canvas');
  const slides = [...canvas.children].filter((el) => el.tagName === 'SECTION');

  if (slides.length === 0) return;

  const stepsOf = slides.map((s) => [...s.querySelectorAll('.step')]);
  const pos = createPosition(stepsOf.map((s) => s.length));
  const reducedMotion = win.matchMedia('(prefers-reduced-motion: reduce)');

  const bars = deck.querySelector('.deck-bars');
  const notes = deck.querySelector('.deck-notes');
  const notesText = notes.querySelector('div');
  const overview = deck.querySelector('.deck-overview');
  const hint = doc.querySelector('.deck-hint');

  if (hint) hint.textContent = DECK_HINT;

  let shownSlide = -1;
  let overviewOpen = false;

  bars.innerHTML = slides
    .map((_, n) => `<button type="button" aria-label="Go to slide ${n + 1} of ${slides.length}"><i></i></button>`)
    .join('');

  const barButtons = [...bars.children];

  barButtons.forEach((b, n) => b.addEventListener('click', (e) => {
    e.stopPropagation();
    render(pos.go(n, 0));

    // Drop focus so the next space or Enter advances the deck instead of clicking this bar again.
    b.blur();
  }));

  const thumbs = slides.map((s, n) => {
    const t = doc.createElement('button');
    t.type = 'button';
    t.className = 'deck-thumb';
    t.setAttribute('aria-label', `Go to slide ${n + 1} of ${slides.length}`);

    const frame = s.querySelector('.frame');
    if (frame) t.appendChild(frame.cloneNode(true));

    t.insertAdjacentHTML('beforeend', `<span class="num" aria-hidden="true">${n + 1}</span>`);
    t.addEventListener('click', () => {
      closeOverview();
      render(pos.go(n, 0));
    });

    overview.appendChild(t);
    return t;
  });

  // Each visit starts a new count. An older count sees the newer run and stops, so two never race on one number.
  const countRuns = new Map();

  function runCounters(section) {
    const run = (countRuns.get(section) ?? 0) + 1;
    countRuns.set(section, run);

    section.querySelectorAll('[data-count]').forEach((el) => {
      const target = Number(el.dataset.count);
      const text = el.dataset.final ?? el.textContent;

      el.dataset.final = text;
      el.textContent = text;

      if (!Number.isFinite(target) || reducedMotion.matches) return;

      const start = win.performance.now() + 300;
      const dur = 1400;

      el.textContent = '0';

      const tick = (now) => {
        if (countRuns.get(section) !== run || !section.hasAttribute('data-on')) {
          if (countRuns.get(section) === run) el.textContent = text;
          return;
        }

        const t = Math.min(1, Math.max(0, (now - start) / dur));
        el.textContent = t < 1 ? String(Math.round(target * (1 - Math.pow(1 - t, 3)))) : text;
        if (t < 1) win.requestAnimationFrame(tick);
      };

      win.requestAnimationFrame(tick);
    });
  }

  function showSteps() {
    stepsOf[pos.slide].forEach((el, n) => {
      if (n < pos.step) el.setAttribute('data-shown', '');
      else el.removeAttribute('data-shown');
    });
  }

  function render(change) {
    if (change === null) return;

    if (change === 'slide') {
      if (shownSlide >= 0) {
        const old = slides[shownSlide];
        old.removeAttribute('data-state');
        old.removeAttribute('data-on');
        stepsOf[shownSlide].forEach((el) => el.removeAttribute('data-shown'));
      }

      shownSlide = pos.slide;

      const s = slides[shownSlide];
      s.setAttribute('data-state', 'current');

      // Force a layout so removing and re-adding data-on restarts the entrance animations.
      void s.offsetWidth;
      s.setAttribute('data-on', '');

      barButtons.forEach((b, n) => {
        if (n <= shownSlide) b.setAttribute('data-done', '');
        else b.removeAttribute('data-done');

        if (n === shownSlide) b.setAttribute('aria-current', 'step');
        else b.removeAttribute('aria-current');
      });

      deck.dataset.tone = s.querySelector('.frame.alt') ? 'alt' : 'base';
      notesText.textContent = s.querySelector('aside.notes')?.textContent.trim() ?? '';

      if (win.location.hash !== formatHash(shownSlide)) {
        win.history.replaceState(null, '', formatHash(shownSlide));
      }

      runCounters(s);
    }

    showSteps();
  }

  function layout() {
    const w = deck.clientWidth;
    const h = deck.clientHeight;
    const s = Math.min(w / DECK_W, h / DECK_H);

    canvas.style.setProperty('--deck-scale', s);

    // The bars sit outside the scaled canvas so their hit area stays full size. Line them up with the slide's own
    // edges, not the window's, so they never run into the letterbox.
    const left = (w - DECK_W * s) / 2;
    const top = (h - DECK_H * s) / 2;

    bars.style.left = `${left + 40 * s}px`;
    bars.style.right = `${left + 40 * s}px`;
    bars.style.top = `${top + 19 * s}px`;

    if (overviewOpen && thumbs[0]) overview.style.setProperty('--deck-thumb-scale', thumbs[0].clientWidth / DECK_W);
  }

  function openOverview() {
    overviewOpen = true;
    overview.setAttribute('data-open', '');
    layout();

    thumbs.forEach((t, n) => t.setAttribute('aria-current', n === pos.slide ? 'true' : 'false'));
    thumbs[pos.slide].focus();
    thumbs[pos.slide].scrollIntoView({ block: 'nearest' });
  }

  function closeOverview() {
    overviewOpen = false;
    overview.removeAttribute('data-open');
    doc.activeElement?.blur();
  }

  function toggleFullscreen() {
    if (doc.fullscreenElement) doc.exitFullscreen();
    else deck.requestFullscreen?.().catch(() => {});
  }

  doc.addEventListener('keydown', (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;

    const action = keyAction(e.key, overviewOpen);
    if (action === null) return;

    if (action.startsWith('overview-') && action !== 'overview-open' && action !== 'overview-close') {
      e.preventDefault();

      const at = Math.max(0, thumbs.indexOf(doc.activeElement));
      const cols = win.getComputedStyle(overview).gridTemplateColumns.split(' ').length;
      const to = overviewTarget(at, action.slice('overview-'.length), cols, thumbs.length);

      thumbs[to].focus();
      thumbs[to].scrollIntoView({ block: 'nearest' });
      return;
    }

    if (action === 'next' || action === 'prev') e.preventDefault();

    switch (action) {
      case 'next': render(pos.next()); break;
      case 'prev': render(pos.prev()); break;
      case 'first': render(pos.go(0, 0)); break;
      case 'last': render(pos.go(slides.length - 1, Infinity)); break;
      case 'overview-open': openOverview(); break;
      case 'overview-close': closeOverview(); break;
      case 'notes': notes.toggleAttribute('data-open'); break;
      case 'fullscreen': toggleFullscreen(); break;
    }
  });

  canvas.addEventListener('click', (e) => {
    const r = canvas.getBoundingClientRect();
    render(e.clientX < r.left + r.width / 3 ? pos.prev() : pos.next());
  });

  win.addEventListener('hashchange', () => {
    const at = parseHash(win.location.hash, slides.length);
    if (at !== null && at !== pos.slide) render(pos.go(at, 0));
  });

  win.addEventListener('resize', layout);
  doc.addEventListener('fullscreenchange', layout);

  let idleTimer;
  const wake = () => {
    doc.body.removeAttribute('data-idle');
    win.clearTimeout(idleTimer);
    idleTimer = win.setTimeout(() => doc.body.setAttribute('data-idle', ''), 2500);
  };

  doc.addEventListener('mousemove', wake);
  doc.addEventListener('keydown', wake);
  wake();

  layout();
  render(pos.go(parseHash(win.location.hash, slides.length) ?? 0, 0));
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => mountDeck(document, window));
  else mountDeck(document, window);
}
