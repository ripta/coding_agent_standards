import type { ElementTable, RenderElement } from 'claude-code'

import type { Sweep } from '../types'
import type { RunKind } from './progress-kind'
import {
  bugChip,
  bugSweepProgress,
  parseSweep,
  sweepBand,
  sweepHeadline,
  SWEEP_PANE,
} from './run-progress/bug-sweep'

export {
  parseSweep,
  sweepBand,
  sweepHeadline,
  SWEEP_PANE,
}

function drawPane(s: Sweep, ui: Pick<ElementTable, 'Box' | 'Text'>): RenderElement {
  const { Box, Text } = ui
  return (
    <Box flexDirection="column">
      <Text bold>{sweepHeadline(s)}</Text>
      {s.bugs.length === 0 && <Text dimColor>No bugs on the list.</Text>}
      {s.bugs.map(b => {
        const chip = bugChip(b)
        return (
          <Box key={`bug-${b.id}`} flexDirection="column" marginTop={1}>
            <Text color={chip.color} dimColor={chip.isDim} wrap="truncate-end">
              {chip.glyph} {b.id} · {b.status}
            </Text>
            {b.commit !== undefined && <Text dimColor wrap="truncate-end">{b.commit}</Text>}
            {b.note !== undefined && <Text wrap="wrap">{b.note}</Text>}
          </Box>
        )
      })}
    </Box>
  ) as RenderElement
}

export const bugSweep: RunKind<Sweep> = { ...bugSweepProgress, drawPane }
