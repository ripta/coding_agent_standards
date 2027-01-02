import type { ElementTable, RenderElement } from 'claude-code'

import { ACCENT, fitChips } from './run-progress/band'
import type { Band } from './run-progress/band'

export { ACCENT, fitChips }

const RULE_LEAD = '──'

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
