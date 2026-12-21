# Published Artifacts

A build can publish an artifact, such as a container image, a package, a release asset, or a bucket object. Each place
it is published to is a destination. One artifact type can go to several destinations, such as a cloud project's
private registry and a public registry.

Each pair of artifact type and destination has its own visibility. It never follows the source repo's visibility, and it
never follows the same artifact's visibility at another destination. A public repo can publish private images. One image
can be private in one registry and public in another.

## Settling a Pair's Visibility

Two questions settle the visibility of each pair. Answer both, and keep the narrower result.

1. **Disclosure.** An artifact carries content from its source: compiled code, image layers, labels, embedded config,
   and build arguments. Publishing it to a destination wider than its source is a promotion. Follow "Promotion" in
   `rules/disclosure.md` before making it public. A private source keeps its artifacts private unless the user approves
   the promotion.
2. **Cost.** A public destination serves anyone who asks. Find out who pays for that. Some destinations bill the owner
   for storage and every download. Others serve public artifacts at no charge, or bill or rate-limit the client that
   pulls them. Read the destination's current billing docs, since these terms change. A destination that bills the
   owner adds a running cost. See "Choosing Options" in `rules/decision-making.md`. Make the pair public only when the
   user or the project has accepted that cost.

Until both questions are answered, publish the pair as private. Read the destination's current visibility from the
destination itself, then ask the user to confirm it, as "Visibility" in `rules/disclosure.md` says for repos.

## Reporting

Report each pair's visibility, and the reason for it, when you set up or change a build that publishes.
