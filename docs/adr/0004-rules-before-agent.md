# 0004. Deterministic rules before the LLM agent

Status: Accepted · Date: 2026-12-12

## Context

Many failed benchmark runs carry a recognizable signature in the server log or the results:
an out-of-memory message, a context-length error, HTTP 429 or 503 responses, a model that
was not found. Others are regressions with no error at all, or failures that do not match any
known pattern (F2, F3, F4).

## Decision drivers

1. **Correctness on known failures**: a known signature should be classified the same way
   every time (N9).
2. **Latency**: the deterministic path has a target of 1 minute p95; an agent investigation
   has 5 minutes (N5).
3. **Cost**: tokens are the dominant variable cost (N7).
4. **Coverage of the unknown**: new failure modes and silent regressions still need an
   explanation (F4).

## Options considered

| Option | Known failures | Unknown failures | Cost and latency |
|---|---|---|---|
| Rules only | Deterministic, cheap | No explanation | Lowest |
| Agent on every run | Probabilistic; can misclassify what a regex gets right | Explained | Highest; scales with all runs |
| **Rules first, agent for the remainder** | Deterministic | Explained | Scales with the unexplained fraction only |
| Classifier trained on labeled runs | Good once trained | Poor on new classes | Needs a labeled dataset that does not exist yet |

## Decision

The detector runs first: log lines are reduced to templates with Drain3, known signatures are
matched by rules, and metrics are compared to a baseline of comparable runs. A run reaches
the investigator agent only when no rule explains it or when a regression has no matching
rule. Every diagnosis records whether it came from a rule or the agent.

## Consequences

- Known failures are classified deterministically, for free, and are unit-testable.
- The share of runs that reach the agent is itself a tracked metric, and the main cost lever.
- Rules need maintenance. Agent diagnoses that repeat are candidates for new rules: the
  agent's output becomes the rule backlog.
- Evals score both paths, so a misfiring rule is as visible as an agent mistake.

## When this decision would flip

- **Unknown failures dominate** (for example, a new serving stack where few signatures are
  known yet): the rule layer adds little, and most runs reach the agent anyway.
- **A labeled history of thousands of diagnosed runs exists**: a trained classifier may
  replace much of the rule set, with the agent still handling low-confidence cases.
