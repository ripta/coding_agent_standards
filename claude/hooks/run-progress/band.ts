// Every color is a theme key, so the band follows the person's light or dark theme. A raw color
// such as 'yellow' paints the same on both, and is unreadable on one of them.
export type BandColor = 'suggestion' | 'success' | 'warning' | 'error'

export const ACCENT: BandColor = 'suggestion'

// The subagent a band names, as far as drawing it goes.
export type ActiveWorker = {
  type: string
  description: string
  toolCalls: number
  lastTool?: string
}

// One item of a run, drawn as its glyph and its id. The glyph carries the status, so the color
// never has to.
export type Chip = {
  id: string
  glyph: string
  color?: BandColor
  isDim?: boolean
  isBold?: boolean
}

export type Band = {
  label: string
  headline: string
  // One line for each thing in flight, drawn under the headline when there are several.
  lines?: string[]
  chips: Chip[]
  // The chips to keep in view when they do not all fit. A run with several things in flight names
  // one per thing.
  focus: number | number[]
  worker?: ActiveWorker
}

// The items that fit in `columns`, with every one at `at` kept. Each item is its glyph, the id, and
// one column of gap. The items shown are in order. `gaps[i]` counts the items hidden between
// `chips[i - 1]` and `chips[i]`. An anchor is kept even when it does not fit.
export function fitChips<T extends { id: string }>(
  all: T[],
  at: number | number[],
  columns: number,
): { chips: T[]; before: number; after: number; gaps: number[] } {
  const width = (c: T) => c.id.length + 2
  const total = all.reduce((n, c) => n + width(c), 0)
  if (total <= columns) return { chips: all, before: 0, after: 0, gaps: [] }

  const anchors = [...new Set(Array.isArray(at) ? at : [at])].sort((x, y) => x - y)
  const shown = new Set(anchors)
  // "+N " on each side, and on each interior gap.
  const room = columns - 8 - 3 * Math.max(0, anchors.length - 1)
  let used = anchors.reduce((n, i) => n + width(all[i] as T), 0)
  while (true) {
    let best = -1
    for (const i of shown) {
      for (const j of [i - 1, i + 1]) {
        if (j < 0 || j >= all.length || shown.has(j)) continue
        const w = width(all[j] as T)
        const bw = best < 0 ? Infinity : width(all[best] as T)
        if (w < bw || (w === bw && j > best)) best = j
      }
    }
    if (best < 0 || width(all[best] as T) + used > room) break
    shown.add(best)
    used += width(all[best] as T)
  }

  const at2 = [...shown].sort((x, y) => x - y)
  return {
    chips: at2.map(i => all[i] as T),
    before: at2[0] as number,
    after: all.length - (at2[at2.length - 1] as number) - 1,
    gaps: at2.map((i, k) => (k === 0 ? 0 : i - (at2[k - 1] as number) - 1)),
  }
}
