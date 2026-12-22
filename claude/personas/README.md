# Persona Lenses

A lens is a markdown file that shapes what one hat knows, wants, and does. The `persona` agent wears one hat. A hat is
a composition of lenses, so there is no file per combination. The `persona-panel` skill reads the lens files and
inlines their text into each brief. The agent reads no file.

## Layout

One subdirectory per axis. A lens's kind comes from its directory, so a lens cannot be missing its kind or misname it.

- `roles/` holds one lens per role, such as `sre.md`. A role lens describes a working-level practitioner. A hat with no
  altitude gets that baseline.
- `situations/` holds the moment the hat is in, such as `on-call.md`. A situation varies independently of the role.
- `org/` holds an org context, such as `siloed.md`. It shifts what every role can see of other teams.
- `altitude/` holds a seniority shift, such as `junior.md`. It is optional on any role.

File names are lowercase words joined by hyphens. A name is how a brief and the heading check refer to a lens, as
`roles/sre`.

## Headings

Each kind has fixed level-2 headings. A heading inside a fenced block does not count. Every required section needs a
body.

A role lens has:

- `## Accountability`: what gets this person paged, blamed, or promoted.
- `## Ignorance`: what this person does not know or cannot see. It matters more than priorities.
- `## Org: NAME`: one section for each file in `org/`, saying how the ignorance shifts in that org context.
- `## Altitude`: one bullet for each file in `altitude/`, written `- NAME: text`. The text is the correction for this
  role, or `the generic shift holds`. A role's note overrides the altitude lens.

A situation lens has `## Questions`: the behavior questions this moment adds to every brief. Each asks what the hat
would do, not what it thinks.

An org or altitude lens has `## Shift`: the change that applies to every role.

## Checks

`scripts/personas.py check` validates the tree, and `make ci` runs it. The required `Org` and `Altitude` entries come
from the files that exist. Adding an org lens fails every role lens until it has a section for it. Adding an altitude
lens fails every role lens until its Altitude section names it. An Altitude bullet that names an altitude with no file
fails too.

`scripts/personas.py resolve KIND/NAME ...` prints the named lenses. When any named lens does not exist, it prints
nothing, names each missing lens on stderr, and exits 1. A caller stops there, before any hat answers.

## Writing a lens

Write what the person does and cannot see, not an adjective. A hat that says "I care about users" adds nothing. A lens
that says the hat cannot read an infrastructure metric label changes what it does. The security lens names risks and
mitigations in its abuse cases and never writes exploit steps.

The skill resolves lenses through `panel.py plan`, which calls `resolve` before it writes any brief.
