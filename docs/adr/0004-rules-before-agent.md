# 0004. Deterministic rules before the agent

Status: Accepted · Date: 2026-12-12

## Context

Many failed runs carry a known signature (out of memory, context length, 429, model not
found). Others are regressions with no error, or new failures (F2, F3, F4). Tokens are the
main variable cost (N7) and the deterministic path must be fast (N5).

## Decision

Logs are reduced to templates with Drain3, rules match known signatures, metrics are
compared with the baseline, and the config is diffed. Only runs that nothing explains reach
the agent. Each diagnosis records whether a rule or the agent produced it.

## Alternatives

- Rules only: nothing explains new failures.
- Agent on every run: costs scale with all runs; can get wrong what a regex gets right.
- A trained classifier: needs a labelled history that does not exist.

## Consequences

- Known failures are classified the same way every time and are unit-testable.
- The share of runs that reach the agent is tracked; repeated agent findings become rules.

## When it flips

When new failure kinds dominate, or a labelled history of thousands of runs exists.
