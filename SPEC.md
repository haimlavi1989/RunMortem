# Spec: RunMortem, V1

## Objective

Engineers who own LLM serving performance run benchmark sweeps: models × quantizations ×
serving stacks × hardware × concurrency levels. Dashboards tell them **that** a number moved
or a run failed. Finding **why** is manual: read logs, diff configs, compare with older runs.
Public evidence that this work is done by hand even in large open source projects:

- vLLM's benchmark dashboard reports numbers and ratios, not causes
  ([docs](https://docs.vllm.ai/en/latest/benchmarking/dashboard/)), and an RFC notes that
  commits "may just silently regress engine performance"
  ([vllm#23431](https://github.com/vllm-project/vllm/issues/23431)).
- A 0.9 → 0.10 upgrade doubled latency for one user; the thread found a workaround, not a
  cause ([discuss.vllm.ai #1368](https://discuss.vllm.ai/t/performance-degradation-report-0-9-0-1-vs-0-10-0/1368)).
- A 6% gap between two benchmark clients was a configuration default, not a bug
  ([guidellm#470](https://github.com/vllm-project/guidellm/issues/470)).

RunMortem turns each finished run into an event, stores it exactly once, compares it with
comparable runs, and explains what it can: config diff and known log signatures first, a
bounded agent only for what is left. Output per run: category, cause, evidence, confidence.

Not validated with users. The workload numbers below are assumptions, stated so they can be
challenged.

### Workload assumptions

| Quantity | Assumption |
|---|---|
| Sweep size | 100 to 1,000 runs, 2 to 15 minutes each |
| Producers | Up to 10 benchmark workers, some preemptible; they die and resume |
| Duplicates | Up to 10% of runs reported more than once: re-uploads (same files) and re-executions (same planned run, new files) |
| Arrival | 1 to 10 runs a minute; up to 1,000 within a minute on a batch re-upload |
| Artifacts | Results up to 5 MB, logs up to 50 MB, passed by reference |
| Volume | About 100,000 runs a year; one Postgres is enough |

### Functional requirements

- F1. Ingest every finished run, succeeded or failed, with config, metrics and artifacts.
- F2. Classify failures into known categories with evidence from the logs.
- F3. Detect performance regressions against comparable runs, even with no error in the log.
- F4. Explain what F2 and a config diff cannot, as a structured, reviewable diagnosis.
- F5. Answer: why did run X fail, compare run A with B, which runs in a sweep regressed.
- F6. Before a run, warn when the configuration will not fit in GPU memory.

### Non-functional requirements

| # | Requirement | Target |
|---|---|---|
| N1 | No lost runs | 0 under worker crash, database outage or redelivery |
| N2 | No double-counted runs | Each planned run counts once, however often it is reported or re-executed |
| N3 | Burst absorption | 1,000 events in a minute drained in under 5 minutes; producers never wait on the database |
| N4 | Ingestion latency | p95 under 5 s from report to stored |
| N5 | Diagnosis latency | Deterministic path p95 under 1 minute; agent path p95 under 5 minutes |
| N6 | Isolation | A slow or failing diagnosis never delays ingestion |
| N7 | Bounded LLM cost | Agent sees only unexplained runs; at most 50,000 tokens per diagnosis, 1 million per sweep |
| N8 | Checkable diagnoses | Every diagnosis keeps its evidence and every agent tool call |
| N9 | Measurable quality | Category accuracy on runs with an injected cause, gated in CI, against a no-LLM baseline |

### Constraints

No paid service and no credit card. Runs on one laptop (Windows with WSL2) with Docker
Compose on CPU; GPU runs are batch jobs on a free notebook service.

## Tech stack

Python 3.12 with `uv`; Pydantic 2 for the event contract; Postgres 16 with SQLAlchemy Core,
psycopg 3 and Alembic; Google Cloud Pub/Sub (local emulator); GuideLLM 0.9.0 as the
benchmark client, run pinned through `uvx`; Ollama for CPU models. Decisions and their
alternatives are in [docs/adr/](docs/adr/README.md).

## Commands

```bash
uv sync --locked                       # install
uv run ruff check .                    # lint
uv run ruff format --check .           # format check
uv run mypy                            # types, strict
uv run pytest -m "not integration"     # unit tests
docker compose up -d --wait            # Postgres and the Pub/Sub emulator
uv run runmortem setup                 # migrations, topic and subscription
uv run pytest -m integration           # integration tests
uv run runmortem demo                  # one-command demo against GuideLLM's mock server
```

## Project structure

```
src/runmortem/     application code; one module per concern (events, ingest, bench, ...)
migrations/        Alembic migrations
tests/unit/        no network, no Docker
tests/integration/ real Postgres and the Pub/Sub emulator (marker: integration)
tests/fixtures/    recorded outputs of external tools, with the tool version in the name
docs/adr/          architecture decision records
examples/          sample run directories
```

## Code style

Ruff with the rules in `ruff.toml` (line length 100), run on every commit by pre-commit,
and mypy strict. Contracts are frozen
Pydantic models that reject unknown fields. Comments say why, not what:

```python
class _Strict(BaseModel):
    # Unknown fields are a contract violation, not something to silently drop.
    model_config = ConfigDict(extra="forbid", frozen=True)
```

## Contracts

**`run.completed` v1** on topic `runs`. JSON body with `schema_version`, `event_type`,
`event_id`, `run_id`, `attempt_id`, `sweep_id`, `cell_key`, `repeat_index`, `attempt`,
`occurred_at`, `status`, `config`, `metrics`, `artifacts`. Routing and tracing data go in
message attributes. Ids ([ADR 0002](docs/adr/0002-run-identity-and-idempotent-consumer.md)):

| Id | Derived from | Answers |
|---|---|---|
| `cell_key` | canonical config | which cell of the sweep |
| `run_id` | `sweep_id`, `cell_key`, `repeat_index` | which planned run; stable across re-executions |
| `attempt_id` | `run_id`, `attempt`, results and logs digests | have I stored this upload already |
| `event_id` | `event_type`, `attempt_id` | dedupe key for the consumer |

**Which attempt counts.** All attempts are stored. Per `run_id`, the highest `attempt` is
canonical; ties go to the later `occurred_at`, then the higher `attempt_id`. Arrival order
never decides. Only canonical attempts feed baselines.

**Delivery.** The broker delivers at least once. The worker inserts the `event_id` into a
ledger with `ON CONFLICT DO NOTHING` in the same transaction as the data, and acks only after
commit. A crash before commit is redelivered and applied once; a crash after commit is
redelivered and dropped by the ledger.

**Comparable runs.** Same workload key (model and revision, quantization, hardware,
`max_concurrency`, token counts, profile and dataset); the stack key (backend, version,
flags) may differ and every difference is listed in the config diff. A regression is worse
than the median of comparable canonical runs by more than max(3 × MAD, 10%) on p95 TTFT,
p95 inter-token latency or throughput.

## Testing strategy

- Unit tests for id derivation, validation, canonicalization and parsing of tool output.
- Integration tests on real Postgres and the emulator, including duplicate delivery: the same
  event twice, a redelivery after a simulated crash and concurrent duplicates end in one row;
  a re-executed cell ends in two attempts and one canonical run in either arrival order.
- CI runs lint, format, types, unit tests, integration tests, the demo and a secrets scan.
  CI never calls a model or a paid API; agent evals use recorded responses.

## Boundaries

- Always: one logical change per PR, 100 to 300 changed lines (lock files excluded); a test
  that fails without the change; verified commands and results in the PR description; an ADR
  for a decision that is hard to reverse.
- Ask first: a new dependency, service or datastore; a change to the `run.completed` schema,
  run identity or delivery semantics; a third open PR.
- Never: push to `main` or merge; commit secrets; add code, names or design details from any
  current or former employer; weaken a test, lint rule or type check to pass CI; add a
  suppression comment without a reason on the same line.

## Success criteria

| Week | Done when |
|---|---|
| 1 | `uv run runmortem demo` runs a short sweep and each run lands as a row in Postgres with its metrics; the duplicate-delivery tests pass; CI is green |
| 2 | Injected faults in a 60-run golden set are classified by rules and config diff; regressions against the baseline are reported; failures are grouped by log template and config; `runmortem triage` prints the no-LLM report |
| 3 | The agent diagnoses only unexplained runs, keeps a transcript, and is compared with the no-LLM report in CI; GPU runs on a free notebook land in the same pipeline |
| 4 | Pre-run memory check (F6); 1,000-event burst drained under 5 minutes (N3); query API (F5); demo |

The agent ships only if it beats the no-LLM report on the golden set. If it does not, the
no-LLM report is the product.

## Out of scope (deferred)

- Kubernetes and Helm: no requirement needs an orchestrator at this scale.
- MCP server: F5 is served by the API.
- Vector search over past incidents: exact template and config matches cover repeats; added
  only if an eval shows it raises accuracy.
- Collector and dashboard stack: ids in logs and the agent transcript meet N8.
- Agent frameworks: the loop is small ([ADR 0005](docs/adr/0005-bounded-agent-loop.md)).

## Open questions

- License: MIT or Apache-2.0.
- The noise band (3 × MAD, 10%) and baseline window are starting values, to be tuned on the
  golden set.
- The Ollama demo path is not yet verified end to end with a real model.

## Credits

Built only from public tools, documentation and generated data. Draws on
[Log Detective](https://github.com/fedora-copr/logdetective) (Fedora, Apache-2.0), which
explains build logs with Drain3 and an LLM; RunMortem applies a similar idea to benchmark
runs. Also [GuideLLM](https://github.com/vllm-project/guidellm),
[Drain3](https://github.com/IBM/Drain3), [Ollama](https://github.com/ollama/ollama),
[vLLM](https://github.com/vllm-project/vllm) and the
[Pub/Sub emulator](https://cloud.google.com/pubsub/docs/emulator).
