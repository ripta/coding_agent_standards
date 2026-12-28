# Media Generation

How to choose a model when generating images, video, or audio through a paid service. The rules hold for any vendor. No
vendor is preferred. Use the one the user names, or the one the session has connected.

A service's own confirmation step still applies. Nothing here approves a charge.

## Drafts and Finals

A draft is any output made to explore or iterate. A final is one the user means to keep or ship.

- Draft on the cheapest edition of the chosen model that can show what the draft is testing
- Compare live prices at the same settings before picking an edition. Match the size, quality, duration, and output
  count. An edition's name does not prove that it is cheaper
- Move to the standard edition for finals, or when the user asks for it
- When a model has no cheaper edition, say so, and quote the standard one
- Read how the editions differ before drafting. They may treat the same prompt differently, so a draft may not predict
  the final. Tell the user about a difference that matters to the work

## Choosing a Model

- Check the live catalog for the newest version of a model. A connector's suggested order can name older ones
- Never quote a price from memory, or from this file. Prices and discounts change

## Atlas Cloud

- The cheaper edition is usually the one called Developer. Its model ID holds `developer`, either in the model name or
  at the end, such as `google/nano-banana-3-developer/text-to-image` and `google/nano-banana-2/text-to-image-developer`
- `atlas_get_model_info` gives `estimated_price_at_defaults_usd`. Two editions can have different defaults, so read
  both schemas before comparing. The quote from a generation tool prices the exact request
- Developer is not always cheaper. On 2026-12-28, the estimate for GPT Image 2.5 Sunburst was higher on Developer than
  on the standard edition. It was lower on Developer for Nano Banana 3, MiniMax H3-Image, Grok Imagine Image 2.0, and
  MiniMax H3 video
- MiniMax H3-Image Developer uses the prompt verbatim, with no prompt expansion. It also takes fewer reference images
- The Atlas Cloud docs do not define Developer. Do not tell the user that its quality, speed, or reliability matches
  the standard edition
