# 0006. Trace context in message attributes

Status: Accepted · Date: 2026-12-12

## Context

A diagnosis must be checkable end to end (N8), and the work crosses processes through the
broker. The event body is a contract whose hash must not change with transport data
(ADR 0002).

## Decision

The publisher puts the W3C `traceparent` in message attributes; the worker starts its span
as a child. Detection, agent steps and tool calls are spans in the same trace. Logs carry
`event_id` and `run_id` on every line.

## Alternatives

- Trace id in the JSON body: mixes transport into the contract and the hash.
- Correlation ids in logs only: no timing or parent-child structure.

## Consequences

- One trace per run; a redelivery appears in the same trace.

## When it flips

Fan-in work that consumes many messages at once: span links replace a single parent.
