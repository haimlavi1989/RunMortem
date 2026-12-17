# 0006. W3C trace context in message attributes

Status: Accepted · Date: 2026-12-12

## Context

A diagnosis is only useful if one can check how it was produced: which event started it,
how long ingestion took, which rule fired, or which tools the agent called with which
arguments (N8). The work crosses process boundaries through the broker, which breaks the
call stack that tracing normally follows.

## Decision drivers

1. **One trace per run**, from publish to the final diagnosis, across processes (N8).
2. **The event body stays a business contract**: transport metadata should not change the
   schema or the content hash (ADR 0002).
3. **Standard propagation**, so any OpenTelemetry-compatible backend can display it.

## Options considered

| Option | Fit | Main cost |
|---|---|---|
| **W3C `traceparent` in message attributes** (OpenTelemetry messaging conventions) | Standard; body untouched; the consumer starts a span before parsing the body | Every producer must inject it |
| Trace id inside the JSON body | Simple | Mixes transport into the contract; must parse before starting a span; would have to be excluded from the hash by special case |
| Correlate by `run_id` in logs only | No tracing infrastructure | No timing or parent-child structure; cannot show where time went |

## Decision

The publisher injects `traceparent` (and `tracestate` when present) into the message
attributes. The worker extracts it and starts its processing span as a child of the
producer's span. Detection, each agent step and each tool call are spans in the same trace.
Week 1 already logs `event_id` and `run_id` on every line; spans arrive in week 3.

## Consequences

- One trace shows a run end to end; this is also the backbone of the demo.
- A redelivered message carries the original context, so retries appear in the same trace.
- Consumers that ignore tracing are unaffected.

## When this decision would flip

- **Fan-in processing**, where one unit of work consumes many messages (for example, a batch
  job aggregating a whole sweep). A single parent no longer makes sense; span links to each
  producer context are used instead.
