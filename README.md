# RunMortem

Root-cause analysis and pre-flight checks for LLM benchmark runs.

RunMortem turns failed runs, noisy logs and performance regressions into structured
diagnostics. Each finished benchmark run becomes an event on an idempotent pipeline;
deterministic rules classify known failures, and a bounded investigator agent handles only
what the rules cannot explain. Every diagnosis is traceable end to end and scored against
faults injected with a known root cause.

> Status: week 1 of 4, in progress. Nothing here is usable yet.

## Design

- [Design doc](docs/design.md): requirements and workload assumptions, architecture, event
  schema, delivery semantics.
- [Architecture decision records](docs/adr/README.md): each decision with its drivers from the
  requirements, the alternatives, and the point at which the decision would flip.

## Development

Requirements: [uv](https://docs.astral.sh/uv/) and Docker (Docker Desktop with WSL2 on
Windows). Everything runs locally; no cloud account or paid service is needed.

```bash
uv sync                      # create .venv with runtime and dev dependencies
uv run pre-commit install    # lint, format, type-check and secret-scan on every commit
docker compose up -d --wait  # Postgres and the Pub/Sub emulator
uv run runmortem setup       # apply migrations, create topic and subscription
uv run pytest                # unit and integration tests
uv run runmortem publish examples/run-sample   # publish a sample run.completed event
```

The Pub/Sub emulator keeps state in memory. After `docker compose restart pubsub`, run
`uv run runmortem setup` again.

Configuration lives in `.env` (git-ignored); start from `.env.example`.

## Credits

RunMortem is an independent project built only from public tools, public documentation and
data it generates itself. It draws on:

- [Log Detective](https://github.com/fedora-copr/logdetective) (Fedora, Apache-2.0), which
  explains build logs with Drain3 and an LLM. RunMortem applies a similar idea to LLM
  benchmark runs, correlating logs with metrics and configuration differences.
- [GuideLLM](https://github.com/vllm-project/guidellm) (Apache-2.0) as the benchmark client.
- [Drain3](https://github.com/IBM/Drain3) (MIT) for log template mining.
- [Google Cloud Pub/Sub emulator](https://cloud.google.com/pubsub/docs/emulator),
  [OpenTelemetry](https://opentelemetry.io/), [Ollama](https://github.com/ollama/ollama)
  and [vLLM](https://github.com/vllm-project/vllm).
