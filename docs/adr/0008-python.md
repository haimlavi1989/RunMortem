# 0008. Python

Status: Accepted · Date: 2026-12-12

## Context

The services are I/O bound (messages, database, HTTP to model servers). GuideLLM, Drain3,
the Pub/Sub client, OpenTelemetry and the LLM SDKs are Python.

## Decision

Python 3.12 with `uv`, Pydantic at every boundary, mypy strict and ruff.

## Alternatives

- Go: fast and simple to deploy, but the domain libraries would run as separate processes
  or be rewritten.
- Java or Kotlin: the same library gap, heavier for a small service.

## Consequences

- Direct use of the tools; runtime validation of events and tool calls.
- CPU-bound work would be slow, and none is planned here.

## When it flips

CPU-bound processing inside RunMortem, such as parsing very large logs at high rates.
