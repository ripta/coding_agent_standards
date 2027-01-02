import type { ElementTable, RenderElement } from 'claude-code'

import type { Run } from '../types'
import type { RunKind } from './progress-kind'
import { ACCENT } from './run-progress/band'
import {
  headline,
  inFlightLines,
  isActive,
  isQueueRunning,
  milestoneChip,
  PANE,
  parseRun,
  visibleChips,
  workQueueBand,
  workQueueProgress,
} from './run-progress/work-queue'

export {
  headline,
  inFlightLines,
  isQueueRunning,
  PANE,
  parseRun,
  visibleChips,
  workQueueBand,
}

function drawPane(r: Run, ui: Pick<ElementTable, 'Box' | 'Text'>): RenderElement {
  const { Box, Text } = ui
  return (
    <Box flexDirection="column">
      <Text bold>{headline(r)}</Text>
      {r.rows.map(p => (
        <Box key={`row-${p.id}`} flexDirection="column" marginTop={1}>
          <Text bold color={ACCENT} wrap="truncate-end">
            {p.id}{p.title ? ` · ${p.title}` : ''}{isActive(p.current) ? ` · ${p.current.step}` : ''}
          </Text>
          {p.held && <Text dimColor wrap="wrap">⏸ held: {p.held}</Text>}
          {p.blocked && <Text color="error" wrap="wrap">✗ blocked: {p.blocked}</Text>}
          {p.milestones.map(m => {
            const chip = milestoneChip(m)
            return (
              <Text key={`row-${m.id}`} color={chip.color} dimColor={chip.isDim} wrap="truncate-end">
                {chip.glyph} {m.id}{m.commit ? ` ${m.commit}` : ''}{m.title ? ` ${m.title}` : ''}
              </Text>
            )
          })}
        </Box>
      ))}
    </Box>
  ) as RenderElement
}

export const workQueue: RunKind<Run> = { ...workQueueProgress, drawPane }
