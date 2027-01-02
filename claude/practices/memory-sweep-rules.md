# Memory Sweep Rules

`/memory-sweep` applies these rules. A session that promotes a memory because the user asks follows "Homes and
Promotion" too. `rules/memory.md` holds the rest of the memory rule. Its "Before Writing a Memory" is the rubric named
below, and step 4 is that rubric's last step.

## Thresholds

- An observation becomes a pattern at 3 counting instances on 3 distinct days
- An observation with no instance of any kind for 60 days is offered for expiry
- A pattern decays only by contradiction. A fact decays only by proving wrong

## Homes and Promotion

Each memory names its home, which the rubric picks when the memory is written. The home is `memory` when step 4
applies, or the doc the lesson belongs in.

When a memory's home is anything but `memory`, `/memory-sweep` offers to promote it, whatever its tier. That covers a
home in a shared product repo. Promotion moves the lesson to that home, then deletes the memory. It needs
the user's approval in the sweep, or their own request. A declined promotion gets a `Promotion: held` line, which stops
the offers until a new instance arrives. A pattern whose home is `memory` stays.

A promotion removes the memory with `memory.py trash --reason promoted`, never with a plain delete, so it can be undone
and is recorded.

A promotion to another repo follows `rules/guardian-requests.md`. A promotion to a repo of wider visibility follows
`rules/disclosure.md`.
