# Code Review Practices

## Review Priority

1. Security issues
2. Stability concerns (nil pointers, resource leaks, panics)
3. Correctness issues
4. Consistency with the project's conventions, written or observed
5. Performance

## What Counts as a Finding

A clean result is a valid result. Say "no findings", and list what you verified.

A finding names a failure. Before you report one, it must pass four tests:

- **It can happen.** Name the input or state, and who or what produces it. Two implementations that could disagree
  on some input are not a finding until something real sends that input.
- **It is worse than today.** Compare the outcome with the behavior before the change. When two sides disagree, say
  which one is right. A difference that leaves nobody worse off is not a finding. A change that adds a violation of
  a convention the project follows, written or observed, is worse than today. Name the convention as the failure.
  A security or privacy harm cites its source, per "Threat Model" in `project-management/tracking.md`. With no
  source, it is a question.
- **It is about this change.** The change causes it, exposes it, or makes it worse. Who approved a decision is a
  question for whoever asked for the review. An earlier review's wish list is context, not a checklist.
- **You checked it.** Run the claim when a run is cheap. Otherwise trace it. Hold your own claims to the bar you
  hold the author's. A claim you could not check is a question, marked unverified, never a finding.

A note is a suggestion on a change that is correct. It names the failure it guards against, why the existing checks
would miss it, and a fix that is cheap now. Report notes apart from findings, marked as not blocking. "There could
be more tests" names no failure.

Do not pad a review with cosmetic points or status tables nobody asked for. A point of taste that no convention
backs is at most a note, and only when it names a failure.

When a finding is challenged, run it through the four tests again. Then stand by it or withdraw it whole. Do not
retreat to a weaker version that has not passed them.

## Standards

- No `//nolint` or equivalent suppression without explicit justification
- Fix root causes; don't suppress linter warnings
- No temporary files or debug artifacts in commits
- Generated code must be regenerated, not hand-edited

## Before Submitting

- Run the checks that "Choosing the Check Scope" in `practices/check-scope.md` picks, and verify they pass. A
  project's own stated rule, such as `make test lint`, wins
- Review your own diff before requesting review
- Keep PRs focused on one concern; split unrelated changes
