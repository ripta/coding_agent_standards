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

## Iterating

These come from two image projects in one illustration style, on one model family. Expect other styles and models to
differ.

- Show the user a draft before redoing it. They may like one that misses the brief
- Fix a problem by editing the draft, not by generating it again. Name the change, and list what must stay the same. In
  the edits compared pixel by pixel, the rest of the image stayed as it was
- Make one change per edit. An edit that asked for four changes left two of them undone. When an object keeps its size,
  ask to remove it and draw a new one at the size you want
- After an edit, check every change it asked for. A skipped change is easy to miss when another one worked
- For a set of images, pass one approved draft as the style reference for the rest. Tell the model to copy its style,
  and not its objects or layout

## Upscales

- Treat a model's upscale as a redraw, not an enlargement. Every upscale compared so far kept the composition, and
  invented fine detail. One added wheels to a small cart
- Settle the composition at the draft size first, then upscale once
- Compare the result with the draft at full size. Look hardest at faces, small objects, text, logos, and anything that
  must stay exact. Faint marks can come out looking more like writing
- A comparison at the draft size does not show these changes. The upscaled image can match the draft there and still
  differ up close

## Waiting and Checking

- For a few images, poll for the result in the main session. A subagent loads its own setup before its first poll. In
  the one case measured, that setup was nearly all of the subagent's tokens, and the polling was a small part
- For a long batch, reuse one subagent, so its setup loads once
- Set that subagent's model. Use Haiku when it only fetches files for the user to judge. Use Sonnet when it checks
  images against the prompt. In two small tests on illustrations, Sonnet made no errors. Haiku made a few, and passed
  one image that broke a requirement. Neither test had photos or readable text
- Give the checker a numbered list of requirements, each with only one reading. "Upright" is unclear for a tilted pen.
  Have it enlarge small details before judging them
- A checker says whether an image meets the brief. Only the user says whether it is good
- A preview attached to a result may be smaller than the file. Download the full file before judging fine detail
- A sandboxed shell may need the output URL's host allowed before it can download

## Atlas Cloud

- The cheaper edition is usually the one called Developer. Its model ID holds `developer`, either in the model name or
  at the end, such as `google/nano-banana-3-developer/text-to-image` and `google/nano-banana-2/text-to-image-developer`
- `atlas_get_model_info` gives `estimated_price_at_defaults_usd`. Two editions can have different defaults, so read
  both schemas before comparing. The quote from a generation tool prices the exact request
- An estimate of 0 does not mean free. On 2026-12-28, both Nano Banana 3 upscale editions showed 0 beside a base price
  above 0. Get a quote instead
- Request one quote per configuration when comparing sizes or editions. A call without `confirmed` normally only quotes,
  but an auto-submit limit set on the deployment can start the job at once
- A quote can be an estimate. Atlas Cloud holds an amount at submission and settles it on actual usage. The Developer
  editions of Nano Banana 3 edit and upscale say that the request parameters alone set their price
- Pass a result's output URL straight into the next edit or upscale. A new result can be missing from the asset library
  for a while
- Parameter names differ between models. Input images are `reference_images` on `google/nano-banana-3-developer/edit`
  and `images` on `bytedance/seedream-v5.0-pro/edit`. A call that fails validation costs nothing, and its error lists
  every accepted parameter
- Developer is not always cheaper. On 2026-12-28, the estimate for GPT Image 2.5 Sunburst was higher on Developer than
  on the standard edition. It was lower on Developer for Nano Banana 3, MiniMax H3-Image, Grok Imagine Image 2.0, and
  MiniMax H3 video
- MiniMax H3-Image Developer uses the prompt verbatim, with no prompt expansion. It also takes fewer reference images
- The Atlas Cloud docs do not define Developer. Do not tell the user that its quality, speed, or reliability matches
  the standard edition
