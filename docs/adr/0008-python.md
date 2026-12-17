# 0008. Python as the implementation language

Status: Accepted · Date: 2026-12-12

## Context

The services wait on I/O almost all the time: pulling messages, database round trips, HTTP
calls to model servers. The CPU-heavy work in the system (running models) happens in the
inference servers, not in RunMortem. The surrounding tools are Python: GuideLLM, vLLM's
benchmark tooling, Drain3, the OpenTelemetry SDK, the Pub/Sub client, and the main LLM SDKs.

## Decision drivers

1. **Workload is I/O-bound** at 1 to 10 events per minute steady and 1,000 in a burst (N3).
2. **Direct use of the domain libraries** (benchmark clients, log mining, LLM clients)
   without bindings or sidecars.
3. **Strong typing at the boundaries**: event schemas and tool inputs validated at runtime.

## Options considered

| Option | Fit | Main cost |
|---|---|---|
| **Python 3.12+ with Pydantic and mypy strict** | Native access to every library above; runtime validation of events and tool calls; threads or asyncio are enough for I/O-bound work | Slower CPU-bound code; the GIL limits CPU parallelism in one process |
| Go | Fast, low memory, simple concurrency, single binary | Drain3, GuideLLM and most LLM tooling are Python; they would run as separate processes or be reimplemented |
| Java or Kotlin | Mature for services and Kafka | Same ecosystem gap; heavier for a small service |

## Decision

Python, with Pydantic models at every boundary (events, settings, tool inputs and outputs),
mypy in strict mode, ruff for lint and format, and uv for dependency management with a
locked `uv.lock`.

## Consequences

- One language across the runner, the pipeline and the agent.
- Throughput per process is limited for CPU-heavy work; the service scales horizontally by
  adding workers.

## When this decision would flip

- **A CPU-bound hot path at high volume**: for example, template-mining gigabytes of logs per
  minute. That component would move to Go or Rust behind the same event contract, while the
  rest stays in Python.
