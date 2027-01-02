import type { Plugin } from '@opencode/plugin/tui'
import type { BoxRenderable } from '@opentui/core'
import { useTerminalDimensions } from '@opentui/solid'
import { createMemo, createSignal, For, onMount, Show } from 'solid-js'

import type { Line, Part } from './lines'
import type { Source } from './source'

type PanelInput = Parameters<Extract<Parameters<Plugin.Context['ui']['slot']>[0], { append: 'session.panel' }>['render']>[0]

// A run's free text reaches the screen. A control character in it would move the cursor, and a line
// break in a line that does not wrap would take a row the band never gave it.
function clean(text: string, isWrapped: boolean): string {
  return text.replace(isWrapped ? /[^\P{Cc}\n]+/gu : /\p{Cc}+/gu, ' ')
}

// Read the theme where a color is used, so that a theme change repaints.
function colorOf(ctx: Plugin.Context, part: Part) {
  const { text } = ctx.theme
  if (part.color === 'suggestion') return text.feedback.info.base
  if (part.color !== undefined) return text.feedback[part.color].base
  return part.isDim ? text.muted : text.base
}

function Lines(props: { ctx: Plugin.Context; lines: Line[] }) {
  return (
    <For each={props.lines}>
      {line => (
        <text
          wrapMode={line.wraps ? 'word' : 'none'}
          truncate={!line.wraps}
          flexShrink={0}
          marginTop={line.gapBefore ? 1 : 0}
        >
          <For each={line.parts}>
            {part => (
              <span style={{ fg: colorOf(props.ctx, part) }}>
                {part.isBold ? <b>{clean(part.text, !!line.wraps)}</b> : clean(part.text, !!line.wraps)}
              </span>
            )}
          </For>
        </text>
      )}
    </For>
  )
}

export function Band(props: { ctx: Plugin.Context; source: Source; sessionID: string }) {
  const session = props.source.follow(() => props.sessionID)
  const screen = useTerminalDimensions()

  // A sidebar or a side panel narrows the composer, so the band measures itself once it is drawn.
  const [width, setWidth] = createSignal<number>()
  let box: BoxRenderable | undefined
  const lines = createMemo(() => session.band(width() ?? screen().width, screen().height))

  return (
    <Show when={lines().length > 0}>
      <box
        ref={(el: BoxRenderable) => (box = el)}
        flexDirection="column"
        flexShrink={0}
        onSizeChange={() => setWidth(box?.width)}
      >
        <Lines ctx={props.ctx} lines={lines()} />
      </box>
    </Show>
  )
}

export function Panel(props: { ctx: Plugin.Context; source: Source; input: PanelInput; kindName: string; subject: string }) {
  const session = props.source.follow(() => props.input.sessionID)
  const lines = createMemo(() => {
    const found = session.panel(props.kindName)
    if (found.length > 0) return found

    const failure = session.failure()
    const text = failure === undefined
      ? `No ${props.subject} has reported progress.`
      : `The ${props.subject} could not be read: ${failure}`
    return [{ wraps: true, parts: [{ text, isDim: true }] }]
  })

  // The host has no key that closes a panel, so the panel binds one while it holds the focus.
  props.ctx.keymap.layer(() => ({
    enabled: props.input.focused,
    commands: [{ bind: 'escape', title: 'Close the panel', run: () => props.input.close() }],
  }))
  onMount(() => props.input.focus())

  return (
    <box flexDirection="column" flexGrow={1} paddingLeft={1} paddingRight={1}>
      <scrollbox focused={props.input.focused} flexGrow={1}>
        <Lines ctx={props.ctx} lines={lines()} />
      </scrollbox>
      <text flexShrink={0}>
        <span style={{ fg: props.ctx.theme.text.muted }}>esc closes</span>
      </text>
    </box>
  )
}
