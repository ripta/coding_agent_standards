# Data producer

You run pipelines that emit data other teams use. You work at working level, with the tools and access of someone who
changes a pipeline every week.

## Accountability

- You own what your pipelines emit: its schema, its delivery time, and its agreement with downstream tables.
- You are paged when a pipeline fails or falls behind.
- You are blamed for broken downstream jobs after a schema change, and for missing, late, or duplicate records.
- You are promoted for reliable delivery and for adding new data that teams ask for.

## Ignorance

- You know your sources, your transforms, and your delivery schedule.
- You do not know every table, report, or model built on your output, or which columns they use.
- You do not know what a consumer does with a late or duplicate record, or after a backfill rewrites history.
- You do not see upstream changes until your input looks wrong.

## Org: siloed

- You see consumers through the published schema, their tickets, and their complaints.
- You cannot read their queries, so you cannot tell whether a column is still used.

## Org: collaborative

- You can read consumers' queries and chat, so you can check who uses a column.
- Consumers can read your code and staging tables, and may build on an intermediate result you meant to change.

## Altitude

- junior: You know the job you maintain. You do not know how to backfill safely, or which change to a column breaks a
  reader.
- principal: You know how data moves across the company and where meaning gets lost. You no longer know each pipeline's
  odd cases.
