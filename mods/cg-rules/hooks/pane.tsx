import type { EngineInterface, RenderElement } from 'claude-code'

import type { Argv, Kind, Problem, Section, WritableLayer } from '../types'
import {
  describeWhere,
  displayArgv,
  formatRule,
  groupRules,
  offersAllowFields,
  offersBasename,
  ruleFromForm,
  safe,
} from './contract'
import type { Target } from './contract'
import {
  EMPTY_FORM,
  apply,
  changeForm,
  clearConflict,
  denyDeclined,
  refresh,
  removeRule,
  replaceHeld,
  setDenyLayer,
  setMessage,
  snapshot,
} from './engine'

export const PANE = 'cg-rules'

export const RESTART_NOTICE =
  'Restart the running cg mcp server for this change to take effect, for example with /mcp.'

const MAX_ROW_CHARS = 120

const LAYERS = [{ value: 'project' }, { value: 'global' }]
const SECTIONS = ['allow', 'deny', 'restrict'].map(value => ({ value }))
const KINDS = ['prefix', 'exact', 'wrapper', 'glob', 'regex'].map(value => ({ value }))

const PROBLEM_TITLES: Record<string, string> = {
  invalid: 'cg rejected the rule',
  conflict: 'The rule already exists with other fields',
  not_found: 'No such rule',
  lock_timeout: 'Another process holds the rules file lock. Try again',
  failed: 'The change failed',
  unclassified: 'cg reported something this mod does not know',
  unsupported_version: 'Version mismatch',
  no_cg: 'cg is not available',
  old_cg: 'The installed cg is too old',
  usage: 'cg refused the call',
  not_json: 'Unreadable output from cg',
  no_root: 'Unknown session directory',
}

const YES_NO = [{ value: 'no' }, { value: 'yes' }]

function clean(children: unknown): unknown {
  if (typeof children === 'string') return safe(children)
  if (Array.isArray(children)) return children.map(clean)

  return children
}

function layerLabel(layer: string): string {
  return layer === 'builtin' ? 'built-in (read-only)' : layer
}

function isWritable(layer: string): layer is WritableLayer {
  return layer === 'project' || layer === 'global'
}

export async function drawPane(
  $: EngineInterface,
  e: Parameters<EngineInterface['ui']['resolve']>[0],
): Promise<RenderElement> {
  const { Box, Text: RawText, Button, Input, Select } = $.ui.resolve(e)

  // Every line of text goes through here. Rule fields, argvs, paths, and cg's own
  // messages are untrusted, and a control character in one must show as an escape.
  const Text = (props: Parameters<typeof RawText>[0]) =>
    RawText({ ...props, children: clean(props.children) })

  const state = await snapshot($)
  const { listing, message, conflict, form } = state

  const problemLines = (problem: Problem) => (
    <Box key="problem" flexDirection="column">
      <Text color="red" bold>
        {PROBLEM_TITLES[problem.code] ?? problem.code}
      </Text>
      <Text>{problem.message}</Text>
      {problem.existing && <Text dimColor>Existing: {formatRule(problem.existing)}</Text>}
      {problem.elsewhere && problem.elsewhere.length > 0 && (
        <Text dimColor>The same rule is in: {problem.elsewhere.map(describeWhere).join(', ')}</Text>
      )}
    </Box>
  )

  // The form is read again when the handler runs. A draw's copy can be older than
  // the last keystroke.
  const addRule = async () => {
    const live = (await snapshot($)).form
    const built = ruleFromForm(live)
    if (!built.ok) {
      await setMessage($, { kind: 'problem', problem: built.problem })
      return
    }

    const target: Target = { layer: live.layer, section: live.section, rule: built.value }
    if (await apply($, 'add', target)) {
      await changeForm($, old => ({
        ...old,
        text: '',
        message: '',
        asBasename: false,
        envs: '',
        sandbox: '',
      }))
    }
  }

  const listed = listing.kind === 'ok' ? groupRules(listing.ls.rules) : []

  const writesTo = (layer: WritableLayer) => (
    <Text dimColor>
      {listing.kind === 'ok'
        ? `Writes to ${listing.ls.paths[layer]}`
        : 'The file written shows once the rules load.'}
    </Text>
  )

  return (
    <Box flexDirection="column" gap={1}>
      {state.restart && (
        <Text key="restart" color="yellow" bold>
          {RESTART_NOTICE}
        </Text>
      )}

      {message.kind === 'problem' && problemLines(message.problem)}
      {message.kind === 'done' && (
        <Box key="done" flexDirection="column">
          <Text color="green">{message.text}</Text>
          {message.warnings.map((warning, at) => (
            <Text key={`warning-${at}`} color="yellow">
              warning: {warning}
            </Text>
          ))}
        </Box>
      )}

      {conflict && (
        <Box key="conflict" flexDirection="column">
          <Text>Replace: {conflict.existing ? formatRule(conflict.existing) : 'the existing rule'}</Text>
          <Text>With: {formatRule(conflict.rule)}</Text>
          <Box flexDirection="row" gap={1}>
            <Button key="replace" onPress={() => replaceHeld($)}>
              Replace
            </Button>
            <Button key="keep" onPress={() => clearConflict($)}>
              Keep existing
            </Button>
          </Box>
        </Box>
      )}

      {state.unclassified.length > 0 && (
        <Text key="unclassified" color="yellow">
          Refusals not listed, because the mod does not know them or cannot hold them:{' '}
          {state.unclassified.join(', ')}.
        </Text>
      )}

      <Box key="declined" flexDirection="column">
        <Box flexDirection="row" gap={1}>
          <Text bold>Declined this session ({state.declined.length})</Text>
          <Select
            key="deny-layer"
            label="Deny in"
            options={LAYERS}
            value={state.denyLayer}
            onSelect={value => setDenyLayer($, isWritable(value) ? value : 'project')}
          />
        </Box>
        {writesTo(state.denyLayer)}
        {state.declined.length === 0 && <Text dimColor>No declined cg_run commands yet.</Text>}
        {state.declined.length === 0 && (
          <Text dimColor>
            This list fills only when the running cg mcp ends refusals with a cg-refusal: line. If
            it stays empty after a decline, restart cg mcp after updating cg.
          </Text>
        )}
        {state.declined.map((argv: Argv, at) => (
          <Box key={`declined-${at}`} flexDirection="row" gap={1}>
            <Button key={`deny-${at}`} onPress={() => denyDeclined($, argv)}>
              Deny
            </Button>
            <Text>{displayArgv(argv, MAX_ROW_CHARS)}</Text>
          </Box>
        ))}
      </Box>

      <Box key="rules" flexDirection="column">
        <Box flexDirection="row" gap={1}>
          <Text bold>Rules</Text>
          <Button key="refresh" onPress={() => refresh($)}>
            Refresh
          </Button>
        </Box>

        {listing.kind === 'none' && <Text dimColor>Loading rules.</Text>}
        {listing.kind === 'failed' && problemLines(listing.problem)}

        {listed.map(group => (
          <Box key={`layer-${group.layer}`} flexDirection="column">
            <Text bold>{layerLabel(group.layer)}</Text>
            {group.sections.map(section => (
              <Box key={`section-${group.layer}-${section.section}`} flexDirection="column">
                <Text dimColor> {section.section}</Text>
                {section.rules.map((rule, at) => (
                  <Box
                    key={`rule-${group.layer}-${section.section}-${at}`}
                    flexDirection="row"
                    gap={1}
                  >
                    {isWritable(group.layer) && (
                      <Button
                        key={`rm-${group.layer}-${section.section}-${at}`}
                        onPress={() =>
                          removeRule($, {
                            layer: group.layer as WritableLayer,
                            section: section.section as Section,
                            rule,
                          })
                        }
                      >
                        Remove
                      </Button>
                    )}
                    <Text> {formatRule(rule)}</Text>
                  </Box>
                ))}
              </Box>
            ))}
          </Box>
        ))}
      </Box>

      <Box key="add" flexDirection="column">
        <Text bold>Add a rule</Text>
        <Box flexDirection="row" gap={1}>
          <Select
            key="form-layer"
            label="Layer"
            options={LAYERS}
            value={form.layer}
            onSelect={value =>
              changeForm($, old => ({ ...old, layer: isWritable(value) ? value : old.layer }))
            }
          />
          <Select
            key="form-section"
            label="Section"
            options={SECTIONS}
            value={form.section}
            onSelect={value => changeForm($, old => ({ ...old, section: value as Section }))}
          />
          <Select
            key="form-kind"
            label="Kind"
            options={KINDS}
            value={form.kind}
            onSelect={value => changeForm($, old => ({ ...old, kind: value as Kind }))}
          />
        </Box>
        {writesTo(form.layer)}
        <Input
          key="form-text"
          placeholder={
            form.kind === 'glob' || form.kind === 'regex' ? 'pattern' : 'tokens, such as: git status'
          }
          value={form.text}
          submitLabel="add"
          onInput={value => changeForm($, old => ({ ...old, text: value }))}
          onSubmit={() => addRule()}
        />
        <Input
          key="form-message"
          placeholder="message shown on a refusal (deny and restrict only, optional)"
          value={form.message}
          onInput={value => changeForm($, old => ({ ...old, message: value }))}
          onSubmit={() => addRule()}
        />
        <Button
          key="form-advanced"
          onPress={() => changeForm($, old => ({ ...old, isAdvanced: !old.isAdvanced }))}
        >
          {form.isAdvanced ? 'Hide advanced' : 'Advanced'}
        </Button>
        {form.isAdvanced && (
          <Box key="advanced" flexDirection="column">
            {offersBasename(form) && (
              <Select
                key="form-basename"
                label="Match the basename"
                options={YES_NO}
                value={form.asBasename ? 'yes' : 'no'}
                onSelect={value => changeForm($, old => ({ ...old, asBasename: value === 'yes' }))}
              />
            )}
            {offersAllowFields(form) && (
              <Input
                key="form-envs"
                placeholder="unsafe environment variables to permit, separated by commas"
                value={form.envs}
                onInput={value => changeForm($, old => ({ ...old, envs: value }))}
                onSubmit={() => addRule()}
              />
            )}
            {offersAllowFields(form) && (
              <Input
                key="form-sandbox"
                placeholder="sandbox name defined in the rules file"
                value={form.sandbox}
                onInput={value => changeForm($, old => ({ ...old, sandbox: value }))}
                onSubmit={() => addRule()}
              />
            )}
            {!offersBasename(form) && !offersAllowFields(form) && (
              <Text dimColor>Nothing more applies to this kind and section.</Text>
            )}
          </Box>
        )}
        <Box flexDirection="row" gap={1}>
          <Button key="add-rule" onPress={() => addRule()}>
            Add rule
          </Button>
          <Button key="reset-form" onPress={() => changeForm($, () => EMPTY_FORM)}>
            Clear
          </Button>
        </Box>
      </Box>
    </Box>
  )
}
