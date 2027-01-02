import { Plugin } from '@opencode/plugin/tui'

import { PLUGIN_ID } from './rpc'

// The TUI part draws nothing yet.
export default Plugin.define({
  id: PLUGIN_ID,
  setup: () => {},
})
