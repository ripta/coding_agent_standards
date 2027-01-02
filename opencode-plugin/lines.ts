import { fitChips } from './run-progress/band'
import type { Band, BandColor } from './run-progress/band'
import type { Subagent } from './subagents'

export type Part = { text: string; color?: BandColor; isDim?: boolean; isBold?: boolean }

// One row of the band or the panel. A line that does not wrap is cut to the width.
export type Line = { parts: Part[]; wraps?: boolean; gapBefore?: boolean }

// A run's band, and whether the run still goes.
export type Stacked = { band: Band; isRunning: boolean }

const RULE_LEAD = '──'

export function subagentText(s: Subagent): string {
  const count = s.toolCalls === undefined ? '' : ` · ${s.toolCalls} tools`
  return `${s.type} · ${s.description}${count}${s.lastTool ? ` · ${s.lastTool}` : ''}`
}

// The most rows the stacked bands take together. A short terminal keeps most of its rows for the
// transcript and the prompt.
export function rowCap(height: number): number {
  return Math.min(8, Math.max(1, Math.floor(height / 4)))
}

// The rows of each band, given the rows each could use. Every band gets one for its headline, and the
// spare rows are dealt one at a time in stack order.
function shareRows(wanted: number[], cap: number): number[] {
  const rows = wanted.map(() => 1)
  let spare = cap - rows.length
  let isDealing = true
  while (spare > 0 && isDealing) {
    isDealing = false
    for (let i = 0; i < rows.length && spare > 0; i++) {
      if ((rows[i] as number) >= (wanted[i] as number)) continue
      rows[i] = (rows[i] as number) + 1
      spare -= 1
      isDealing = true
    }
  }
  return rows
}

// The headline doubles as a rule, setting the band off from the transcript.
function titleLine(band: Band, width: number): Line {
  const label = ` ${band.label} `
  const title = ` ${band.headline} `
  const fill = Math.max(0, width - RULE_LEAD.length * 2 - label.length - title.length)
  return {
    parts: [
      { text: RULE_LEAD, isDim: true },
      { text: label, isBold: true, color: 'suggestion' },
      { text: RULE_LEAD, isDim: true },
      { text: title },
      ...(fill > 0 ? [{ text: '─'.repeat(fill), isDim: true }] : []),
    ],
  }
}

function chipLine(band: Band, width: number): Line {
  const { chips, before, after, gaps } = fitChips(band.chips, band.focus, width)
  const hidden = (n: number): Part[] => (n > 0 ? [{ text: `+${n}`, isDim: true }] : [])
  const items = [
    ...hidden(before),
    ...chips.flatMap((c, i) => [
      ...hidden(gaps[i] ?? 0),
      { text: `${c.glyph}${c.id}`, color: c.color, isDim: c.isDim, isBold: c.isBold },
    ]),
    ...hidden(after),
  ]
  return { parts: items.flatMap((part, i) => (i === 0 ? [part] : [{ text: ' ' }, part])) }
}

// A band in at most `rows` rows: the headline, each thing in flight, the chips, and the subagent.
function bandLines(band: Band, rows: number, width: number, worker?: Subagent): Line[] {
  const lines = [titleLine(band, width)]
  for (const text of (band.lines ?? []).slice(0, rows - 1)) lines.push({ parts: [{ text }] })
  if (lines.length < rows && band.chips.length > 0) lines.push(chipLine(band, width))
  if (lines.length < rows && worker !== undefined) {
    lines.push({ parts: [{ text: `↳ ${subagentText(worker)}`, isDim: true }] })
  }
  return lines
}

// The band of the first run still going carries the subagent line, else the first band.
export function carrierOf<T extends { isRunning: boolean }>(runs: T[]): T | undefined {
  return runs.find(r => r.isRunning) ?? runs[0]
}

// Every band, in stack order, within the row cap for the terminal's height.
export function stackLines(runs: Stacked[], width: number, height: number, worker?: Subagent): Line[] {
  const cap = rowCap(height)
  // With more runs than rows, the ended ones drop out first.
  const kept = new Set([...runs.filter(r => r.isRunning), ...runs.filter(r => !r.isRunning)].slice(0, cap))
  const shown = runs.filter(r => kept.has(r))
  const carrier = carrierOf(shown)

  const wanted = shown.map(r =>
    1 + (r.band.lines?.length ?? 0) + (r.band.chips.length > 0 ? 1 : 0) + (r === carrier && worker ? 1 : 0))
  const rows = shareRows(wanted, cap)

  return shown.flatMap((r, i) => bandLines(r.band, rows[i] as number, width, r === carrier ? worker : undefined))
}
