# 0005. Own bounded agent loop, no framework

Status: Accepted · Date: 2026-12-12

## Context

One agent, one job: investigate one run with a few tools and return a structured
diagnosis. It needs hard limits (N5, N7), every step recorded (N8), and tests that replay
recorded model responses (N9).

## Decision

A loop of about 200 lines on an OpenAI-compatible chat API with tool calling. A step cap of
8, a token budget and a timeout, ending in `needs_review` when hit. Tools are plain
functions with Pydantic inputs and outputs; the answer is a validated `submit_diagnosis`
call.

## Alternatives

- LangGraph: checkpointing and multi-agent patterns this system does not need; limits and
  error paths sit inside the framework.
- Other agent frameworks: the same trade-off.

## Consequences

- Every limit and failure path is in one short file with tests.
- If needs grow, the loop is replaced, not grown into a framework.

## When it flips

Several cooperating agents, or long-lived investigations that pause for people and must
survive restarts.
