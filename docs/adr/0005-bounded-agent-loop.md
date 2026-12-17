# 0005. A bounded, own agent loop instead of a framework

Status: Accepted · Date: 2026-12-12

## Context

The investigator calls a handful of tools (get the run, search log templates, diff against a
baseline, query metrics) and must end with a structured
diagnosis. It is one agent with one job and a short life: one investigation per run.

## Decision drivers

1. **Hard limits enforced in code**: a step cap (8), a token budget and a timeout, with a
   `needs_review` outcome when they are hit or confidence is low (N5, N7).
2. **Deterministic control flow** around a non-deterministic model: invalid tool arguments,
   a model that never calls the final tool, and timeouts each have an explicit code path.
3. **Every step and tool call is a span** in the run's trace (N8).
4. **Testable with recorded model responses**, so evals run in CI without a model (N9).

## Options considered

| Option | Fit | Main cost |
|---|---|---|
| **Own loop on an OpenAI-compatible chat API with tool calling** | Limits, error paths and spans are explicit code; replay of recorded responses is trivial | Features such as checkpointing or graph visualization are not available |
| LangGraph | State graphs, checkpointing, human-in-the-loop, multi-agent patterns | Limits and error paths live inside framework abstractions; more surface to trace and to test |
| Other agent frameworks (AutoGen, BeeAI) | Multi-agent conversation patterns | Same trade-off, aimed at problems this system does not have |

## Decision

A loop of about 200 lines. Tools are plain functions with Pydantic input and output models;
the final answer is a `submit_diagnosis` tool call validated against a Pydantic schema.
The model client speaks the OpenAI-compatible API, so the serving backend can change
without touching the loop.

## Consequences

- Every limit and failure path is visible in a short file and covered by tests.
- Tracing each step needs no framework integration.
- If needs grow (multiple cooperating agents, long-running stateful workflows), this loop is
  replaced, not extended into a home-made framework.

## When this decision would flip

- **Multiple cooperating agents** or routing between specialized agents.
- **Long-lived, resumable workflows**: investigations that pause for human input for hours
  and must survive restarts. Framework checkpointing then saves real work.
- **Many teams building agents on a shared platform**, where a common framework buys
  consistency.
