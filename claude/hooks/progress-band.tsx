import type { ElementTable, RenderElement, ThemeKey } from 'claude-code'

import type { Worker } from '../types'

// Every color is a theme key, so the band follows the person's light or dark theme. A raw color
// such as 'yellow' paints the same on both, and is unreadable on one of them.
export const ACCENT: ThemeKey = 'suggestion'
const RULE_LEAD = '──'

// One item of a run, drawn as its glyph and its id. The glyph carries the status, so the color
// never has to.
export type Chip = {
  id: string
  glyph: string
  color?: ThemeKey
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
  worker?: Worker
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

// A band of up to three rows: the headline, the chips, and the active subagent. Each thing in
// flight beyond the first takes a row of its own, ahead of the chips.
export function drawBand(
  ui: Pick<ElementTable, 'Box' | 'Text'>,
  band: Band,
  columns: number,
  rows: number,
): RenderElement {
  const { Box, Text } = ui
  const { chips, before, after, gaps } = fitChips(band.chips, band.focus, columns)
  const label = ` ${band.label} `
  // The headline doubles as a rule, setting the band off from the transcript.
  const title = ` ${band.headline} `
  const fill = Math.max(0, columns - RULE_LEAD.length - label.length - RULE_LEAD.length - title.length)
  const worker = band.worker
  const lines = (band.lines ?? []).slice(0, Math.max(0, rows - 1))
  const used = 1 + lines.length

  return (
    <Box key={`band-${band.label}`} flexDirection="column">
      <Box flexDirection="row">
        <Text dimColor>{RULE_LEAD}</Text>
        <Text bold color={ACCENT}>{label}</Text>
        <Text dimColor>{RULE_LEAD}</Text>
        <Text wrap="truncate-end">{title}</Text>
        {fill > 0 && <Text dimColor>{'─'.repeat(fill)}</Text>}
      </Box>
      {lines.map(l => (
        <Text key={`line-${l}`} wrap="truncate-end">{l}</Text>
      ))}
      {rows > used && chips.length > 0 && (
        <Box flexDirection="row" gap={1}>
          {before > 0 && <Text dimColor>+{before}</Text>}
          {chips.flatMap((c, i) => [
            (gaps[i] ?? 0) > 0 && <Text key={`gap-${c.id}`} dimColor>+{gaps[i]}</Text>,
            <Text key={`chip-${c.id}`} color={c.color} dimColor={c.isDim} bold={c.isBold}>
              {c.glyph}{c.id}
            </Text>,
          ])}
          {after > 0 && <Text dimColor>+{after}</Text>}
        </Box>
      )}
      {rows > used + 1 && worker !== undefined && (
        <Text dimColor wrap="truncate-end">
          ↳ {worker.type} · {worker.description} · {worker.toolCalls} tools
          {worker.lastTool ? ` · ${worker.lastTool}` : ''}
        </Text>
      )}
    </Box>
  ) as RenderElement
}
