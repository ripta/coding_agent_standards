import type { ElementTable, RenderElement } from 'claude-code'

import type { Landing } from '../types'
import type { RunKind } from './progress-kind'
import {
  batchChip,
  landBranchProgress,
  landingBand,
  landingHeadline,
  LANDING_PANE,
  parseRunFile,
  reportLanding,
  runFileOf,
} from './run-progress/land-branch'

export {
  landingBand,
  landingHeadline,
  LANDING_PANE,
  parseRunFile,
  reportLanding,
  runFileOf,
}

function drawPane(l: Landing, ui: Pick<ElementTable, 'Box' | 'Text'>): RenderElement {
  const { Box, Text } = ui
  return (
    <Box flexDirection="column">
      <Text bold>{landingHeadline(l)}</Text>
      {l.batches.length === 0 && <Text dimColor>No batches planned yet.</Text>}
      {l.batches.map(b => {
        const chip = batchChip(b)
        return (
          <Box key={`batch-${b.name}`} flexDirection="column" marginTop={1}>
            <Text color={chip.color} dimColor={chip.isDim} wrap="truncate-end">
              {chip.glyph} {b.name}{b.pr !== undefined ? ` #${b.pr}` : ''} · {b.status}
            </Text>
            {b.after !== undefined && b.after.length > 0 && (
              <Text dimColor wrap="wrap">lands after: {b.after.join(', ')}</Text>
            )}
            {l.notes[b.name] !== undefined && <Text wrap="wrap">{l.notes[b.name]}</Text>}
          </Box>
        )
      })}
    </Box>
  ) as RenderElement
}

export const landBranch: RunKind<Landing> = { ...landBranchProgress, drawPane }
