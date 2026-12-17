# RunMortem: design doc

Status: draft, week 1 · Owner: @haimlavi1989 · Last updated: 2026-12-12

## 1. Problem and users

### Who has the problem

Engineers who own the serving performance of LLMs: inference platform teams, teams choosing
a model, quantization, serving stack and GPU for a product, and maintainers of serving
engines. They run benchmark sweeps: models × quantizations × serving stacks (Ollama, vLLM)
× hardware × concurrency levels. Every run produces a results file (TTFT, inter-token
latency, throughput, percentiles), server logs, and a configuration.

### What they do today

Dashboards and comparison scripts tell them **that** a number moved or a run failed. Finding
**why** is manual: open the logs, diff the configs, compare against older runs, sometimes
bisect versions. Public evidence that this gap is real:

- vLLM runs continuous benchmarking every 4 hours plus benchmarks on labelled PRs, and
  publishes the results on a dashboard. The dashboard and its comparison script report
  numbers and ratios; they do not explain a change
  ([vLLM docs: performance dashboard](https://docs.vllm.ai/en/latest/benchmarking/dashboard/)).
- A vLLM RFC states that "it's quite common in practice that commits may just silently
  regress engine performance", and proposes anomaly detection, alerting and automated
  bisection as future work ([vllm#23431](https://github.com/vllm-project/vllm/issues/23431)).
  Detection exists; getting from a moved number to a cause is the open part.
- A user reported that after upgrading vLLM from 0.9.0.1 to 0.10.0, average latency for an
  FP8 model at 60 requests per second went from about 2.8 s to about 5.6 s. The thread found a
  workaround (enabling async scheduling) but no root cause
  ([discuss.vllm.ai #1368](https://discuss.vllm.ai/t/performance-degradation-report-0-9-0-1-vs-0-10-0/1368)).
- A reported 6% throughput gap between GuideLLM and `vllm bench serve` was explained by
  different defaults (a concurrency cap), not by a bug
  ([guidellm#470](https://github.com/vllm-project/guidellm/issues/470)). Many "regressions"
  are configuration differences, which is why a config diff is the first thing RunMortem
  checks.

### What this evidence does and does not show

It shows that the triage work exists and is done by hand even in the best-resourced open
source project in this space. It does **not** show how often it happens inside companies,
how much time it costs, or that a team would adopt a tool for it. RunMortem has not been
validated with users. Section 2's numbers are assumptions for a team that runs regular
sweeps, stated so they can be challenged.

### What RunMortem does

Turns each finished run into an event, stores it exactly once, detects failures and
regressions against comparable runs, explains what deterministic checks can explain (config
diff, known log signatures), and sends only the rest to a bounded investigator agent. Output:
a diagnosis with category, cause, evidence (log lines, metrics, config diff) and confidence.
Before a run, a memory-fit check warns about configurations that will run out of GPU memory.

### Scope note

Two parts go beyond the minimum: event-driven ingestion on a managed broker, and a
tool-using agent with evals. The broker has its reasons in ADR 0001, and the agent is gated
by an eval (N9). Each still has to meet the requirements below and is compared with the
simplest alternative in section 3; where the simplest alternative would do, the document
says so.

## 2. Requirements

### Workload

| Quantity | Assumption | Consequence |
|---|---|---|
| Sweep size | 100 to 1,000 runs (for example 4 models × 2 quantizations × 2 stacks × 2 GPU types × 4 concurrency levels × 3 repeats = 384) | Results for one question arrive as hundreds of related runs |
| Run duration | 2 to 15 minutes each | A sweep is many GPU hours; results arrive over hours |
| Producers | Up to 10 benchmark workers, some on preemptible or free notebook GPUs with session limits | Workers die mid-sweep and resume, so the same run is reported twice; reports arrive in batches when a worker uploads at the end of a session |
| Duplicate reports | Expected, not rare (assume up to 10% of runs reported more than once). Two kinds: a **re-upload** of the same files, and a **re-execution** of the same sweep cell after a worker resumes, which produces new files | Both must count once; content hashing alone only catches re-uploads (section 4) |
| Arrival pattern | 1 to 10 runs per minute steady; up to 1,000 within a minute when a sweep is re-uploaded | Small for any broker or database; needs flow control, not raw throughput |
| Event body | About 2 KB (config, metrics, digests) | Fits any transport |
| Artifacts | Results 100 KB to 5 MB; logs up to 50 MB | Passed by reference (ADR 0007) |
| Ordering | None across runs | Baselines use the run's own timestamp |
| Failure and regression rate | Assume 5% to 15% of runs need a diagnosis | Tens of diagnoses per sweep |
| Volume | About 100,000 runs a year | One Postgres is enough |
| Retention | Runs and diagnoses indefinitely (history is the baseline); dedupe ledger at least as long as broker retention (7 days) | Storage grows slowly |

### Functional

- F1. Ingest every finished run (succeeded or failed) with its config, metrics and artifacts.
- F2. Classify failures into known categories with evidence from the logs.
- F3. Detect performance regressions against comparable runs, even when the log has no error.
- F4. Explain the failures and regressions that F2 and a config diff cannot, with a
  structured, reviewable diagnosis.
- F5. Answer queries: why did run X fail, compare run A to B, which runs regressed in a sweep.
- F6. Before a run, warn when the configuration will not fit in GPU memory.

### Non-functional

| # | Requirement | Target | Why |
|---|---|---|---|
| N1 | No lost runs | 0 under worker crash, database outage, redelivery | A missing failed run is a missed incident |
| N2 | No double-counted runs | Each planned run counts once in baselines, however often it is reported or re-executed | Duplicates skew baselines and fake or hide regressions |
| N3 | Burst absorption | 1,000 events within a minute drained in under 5 minutes; producers never wait on the database | Sweeps are re-uploaded in batches |
| N4 | Ingestion latency | p95 under 5 s from report to stored | Diagnoses build on stored runs |
| N5 | Diagnosis latency | Deterministic path p95 under 1 minute; agent path p95 under 5 minutes | People read results after the sweep, not live |
| N6 | Isolation of slow work | A slow or failing investigation never delays ingestion | Agent steps take seconds to minutes |
| N7 | Bounded LLM cost | Agent sees only runs the deterministic path left unexplained; at most 50,000 tokens per diagnosis and 1 million per sweep | Tokens are the main variable cost |
| N8 | Checkable diagnoses | Every diagnosis keeps the evidence and every agent tool call with inputs and outputs | Nobody should act on an unexplained claim |
| N9 | Measurable quality | Category accuracy on runs with a known injected cause, gated in CI, compared with a no-LLM baseline | The agent must earn its place |

### Project constraints

Not technical drivers for any decision:

- Zero budget: no paid service, no credit card.
- Runs on one laptop (Windows with WSL2) with Docker Compose, CPU only; GPU runs are batch
  jobs on a free notebook service. About 2 hours of work a day; demo by 2026-12-26.

## 3. Architecture

```mermaid
flowchart LR
  R[bench runner<br/>GuideLLM] -->|run.completed| T[(topic: runs)]
  R -->|results, logs| S[(artifact store)]
  T --> W[ingest worker]
  W -->|one transaction| DB[(Postgres)]
  W -. 5 failed attempts .-> DLQ[(dead-letter topic)]
  DB --> D[detector<br/>config diff + rules + baseline]
  D -->|unexplained runs only| A[investigator agent]
  A -->|reads| S
  A --> DB
  DB --> API[FastAPI]
  P[pre-run check] -.-> R
```

### Each component against the requirements

For each part: the requirement it serves, the simplest alternative that would also work,
and the verdict.

| Component | Serves | Simplest alternative | Verdict |
|---|---|---|---|
| Plan-derived run ids, content-hash attempt ids, idempotent consumer | N1, N2; workers that re-upload or re-execute | Unique key on a content hash with insert-if-absent (misses re-executions) | **Core.** Needed with any transport: an HTTP retry duplicates just like a redelivery, and a re-executed cell has new content. The ledger generalizes to more event types |
| Message broker (Pub/Sub) | N3, N6; several independent consumers (ingest, detect, diagnose); retry and dead-lettering | HTTP ingest endpoint writing to Postgres, plus a jobs table read with `SKIP LOCKED` for detection and diagnosis | **Kept, for two reasons (ADR 0001).** Producers are ephemeral, so the sink must be available when a run finishes; a managed broker makes that the provider's job, where a self-run endpoint makes it ours. And slow diagnosis never delays ingestion (N6). The first reason holds for managed Pub/Sub in deployment and is not demonstrated by the local emulator. It flips to the jobs table for a fixed in-house cluster. Publish and handling sit behind two small functions, so swapping is small |
| Postgres | Every requirement; one transaction for ledger and run | None simpler | **Core** |
| Artifacts by reference | Artifact sizes | Inline small results | **Core** (logs exceed the message limit) |
| Config diff against the baseline run | F4, N7 | None simpler | **Core, added by this review.** Cheapest explanation for many regressions |
| Drain3 templates and rules | F2, N5, N7 | A list of regular expressions | **Kept.** Log formats differ across stacks and versions; templates make "new kind of line since the baseline" cheap. Rules are still regexes over templates |
| Baseline regression detection | F3 | Compare with the previous run of the same config, fixed threshold | **Kept, in the simple form:** median of the canonical attempts of comparable runs, a noise band, no ML (section 3, "Comparable runs") |
| Investigator agent | F4 for the leftover runs | A no-LLM report: config diff plus new log templates plus metric deltas | **Kept, and gated:** it ships only if it beats the no-LLM report on the golden set (N9). If it does not, the no-LLM report is the product and that is a valid result |
| Fault injector, golden set, evals | N9 | Manual spot checks | **Core.** Without it no claim about the agent is checkable |
| Agent transcript in Postgres | N8 | None simpler | **Core** |
| OpenTelemetry tracing | N8 across services | Correlation ids in JSON logs | **Reduced:** ids in logs from week 1, spans only around ingestion and agent tool calls; no collector stack beyond a local viewer |
| FastAPI queries | F5 | CLI over SQL | **Kept, small** |
| Pre-run memory-fit check | F6; avoids wasted GPU hours | Public memory formula (weights plus KV cache per token × context × concurrency) | **Kept, as that formula.** Classified out-of-memory runs only tune its safety margin; no learned model |
| Load test | N3, N4 | A script that publishes 1,000 events and times the drain | **Kept as that script** |

### Cut list

| Cut | Why |
|---|---|
| Kubernetes and Helm | No requirement needs an orchestrator at this scale; one container image plus Compose, or a single managed container service, meets every target |
| MCP server | F5 is served by the REST API. An MCP wrapper meets no requirement. Bonus only, labelled as such |
| pgvector and "similar past incidents" | No requirement needs semantic search yet; template ids and config keys match exact repeats. Added only if an eval shows it raises category accuracy. The Postgres image keeps the extension available |
| 10,000-event burst target | Not derived from the workload; replaced by 1,000 per minute (N3) |
| Full observability stack (collector, Grafana) | The transcript and ids in logs meet N8 |
| LangGraph and hosted-model bonus | Already dropped; the own loop is enough (ADR 0005) |

### Plan by week (about 14 hours a week)

| Week | Scope |
|---|---|
| 1 | Skeleton, event schema and publisher, idempotent worker, bench runner, one-command demo |
| 2 | Retry and dead-letter topic, fault injector and a golden set of 60 runs, Drain3 and rules, baseline detection, config diff, failure grouping by log template and config, the no-LLM report, and a `runmortem triage` CLI over the same library |
| 3 | Bounded agent with transcript, eval gate comparing it with the no-LLM report, minimal tracing, GPU runs on a free notebook |
| 4 | Pre-run memory-fit check, load test script, FastAPI queries, README and demo |

### Comparable runs (the baseline for F3)

A run is compared with earlier runs that have the same **workload key**: model and its
revision or digest, quantization, hardware type, `max_concurrency`, prompt and output token
counts, and benchmark profile and dataset. Only canonical attempts count (section 4).

The **stack key** (backend, `backend_version`, server flags) may differ. That is the point:
"same workload, new vLLM version, slower" is the main case. Every stack-key difference from
the baseline is listed in the config diff and is the first suspect.

The baseline is the median of the comparable canonical runs in the most recent earlier sweep
(or the last 5 such runs when there is no sweep). A run is a regression when its p95 TTFT,
p95 inter-token latency or throughput is worse than the baseline by more than the noise band:
the larger of 3 × the median absolute deviation of the baseline runs and 10%. Both numbers
are starting assumptions, tuned on the golden set.

Known weakness: 3 repeats give a weak noise estimate, and CPU runs with Ollama on a laptop
are noisy (other processes, thermal throttling). So the demo regression is an injected one
(added inter-token delay on GuideLLM's mock server, or a halved concurrency limit) sized
well outside the band, at least +50%. Claims about detecting small real regressions wait for
GPU runs with more repeats.

Decisions and their drivers are in the [ADRs](adr/README.md).

## 4. The `run.completed` event (v1)

Published to topic `runs`. The body is JSON; routing and tracing data travel in message
attributes, so a consumer can filter or start a span without parsing the body.

```json
{
  "schema_version": 1,
  "event_type": "run.completed",
  "event_id": "sha256 hex of event_type + attempt_id",
  "run_id": "sha256 hex of sweep_id + cell_key + repeat_index",
  "attempt_id": "sha256 hex of the canonical config + results digest + logs digest",
  "sweep_id": "id from the sweep plan",
  "cell_key": "sha256 hex of the canonical config",
  "repeat_index": 0,
  "attempt": 1,
  "occurred_at": "2026-12-13T10:00:00Z",
  "status": "succeeded | failed",
  "config": { "model": "qwen2.5:0.5b", "backend": "ollama", "backend_version": "...",
              "hardware": "cpu", "max_concurrency": 1, "prompt_tokens": 128, "output_tokens": 64 },
  "metrics": { "requests_completed": 10, "requests_failed": 0,
               "ttft_ms_p50": 0, "ttft_ms_p95": 0, "itl_ms_p50": 0, "itl_ms_p95": 0,
               "output_tokens_per_s": 0 },
  "artifacts": { "results_sha256": "...", "logs_sha256": "...", "results_uri": "file://..." }
}
```

Attributes: `event_type`, `schema_version`, `event_id`, and later `traceparent`.

**Run identity comes from the plan; the content hash dedupes uploads.** Two different
questions need two ids:

- **Which planned run is this?** `run_id` comes from the sweep plan: the sweep, the cell
  (the canonical config) and the repeat index. A worker that dies and re-executes the cell
  produces new results but the same `run_id`, with `attempt` increased.
- **Have I already stored this upload?** `attempt_id` hashes the config and the artifact
  digests. A re-upload of the same files, a publisher retry or a broker redelivery has the
  same `attempt_id` and the same `event_id`, so the ledger drops it. The broker's
  `message_id` cannot do this, because it is new on every publish.

**Which attempt counts.** All attempts are stored. For each `run_id`, the attempt with the
highest `attempt` number is canonical; baselines and regression detection read only
canonical attempts, and earlier ones are marked superseded but stay queryable (a failed first
attempt is itself evidence). Attempts may arrive out of order, so "canonical" is decided by
the attempt number, never by arrival. If two attempts carry the same number (a worker lost
its state), the later `occurred_at` wins, then the higher `attempt_id`. The sweep runner
owns the attempt counter and persists it with the sweep state before starting a cell.

Details in [ADR 0002](adr/0002-content-hash-ids-and-idempotent-consumer.md). PR 2's event
schema still has the earlier single content-hash `run_id`; it is updated to this shape once
the transport decision is made.

## 5. Data model (week 1)

| Table | Key | Purpose |
|---|---|---|
| `processed_messages` | `event_id` | Dedupe ledger: one row per event whose effect was committed, with `message_id` and `processed_at` for debugging |
| `run_attempts` | `attempt_id` | One row per stored attempt: `run_id`, `sweep_id`, `cell_key`, `repeat_index`, `attempt`, status, config (JSONB), artifact digests and location, timestamps. Unique on (`run_id`, `attempt`, `attempt_id`) |
| `run_metrics` | `attempt_id` | Normalized numbers for queries and baselines |
| `canonical_runs` (view) | `run_id` | The canonical attempt per run, as defined in section 4; the only input to baselines |

`model`, `backend` and `hardware` are promoted out of the JSONB config with an index,
because the baseline lookup (F3) filters on them. Migrations are versioned with Alembic.

## 6. Delivery semantics

The broker delivers at least once. The worker makes the effect happen once:

1. Receive the message, parse and validate.
2. `BEGIN`; `INSERT INTO processed_messages ... ON CONFLICT DO NOTHING RETURNING event_id`.
3. No row returned: duplicate. `COMMIT`, ack, done.
4. Otherwise insert `runs` and `run_metrics`; `COMMIT`.
5. Ack only after the commit succeeds.

| Failure point | What happens | Result |
|---|---|---|
| Crash before commit | Transaction rolls back, no ack, redelivered after the ack deadline | Applied once on redelivery |
| Crash after commit, before ack | Redelivered | Ledger hit, acked, no second write |
| Ack lost in the network | Same as above | Same |
| Same attempt published twice | Same `event_id` | Second one is a no-op |
| Cell re-executed after a worker died | Same `run_id`, new `attempt_id`, higher `attempt` | Both stored; the later attempt is canonical, the earlier one superseded |
| Re-executed attempt arrives before the earlier one | Canonical is chosen by `attempt`, not arrival | Same result as in order |
| Two workers get the same message | Primary key on `event_id` serializes the inserts | One applies, one sees the conflict |
| Database down | Worker nacks, messages stay in the subscription | Backlog grows, nothing lost (N1) |
| Invalid payload | Week 1: logged and nacked. Week 2: dead-letter topic after 5 attempts | Never blocks valid messages |

Broker-side exactly-once delivery was considered and rejected; see ADR 0002.

## 7. Observability

The publisher injects the W3C `traceparent` into message attributes; the worker continues
the same trace, so one trace shows a run from the benchmark through ingestion and every
agent tool call (week 3). The agent transcript in Postgres is what N8 relies on; tracing is
the operational view. See [ADR 0006](adr/0006-trace-context-in-message-attributes.md).
Week 1 emits structured JSON logs that already carry `event_id` and the run ids.

## 8. Testing

- Unit tests for id derivation, event validation and config canonicalization.
- Integration tests against real Postgres and the Pub/Sub emulator, including a
  duplicate-delivery test: the same event published twice, a redelivery after a simulated
  crash, and concurrent duplicates all end in exactly one row; a re-executed cell ends in two
  attempts and one canonical run, in either arrival order.
- CI runs lint (ruff), types (mypy strict), unit and integration tests, and secret scanning
  (gitleaks). CI never calls a model or a paid API; agent evals in CI use recorded responses.

## 9. Week 1 definition of done

One command runs a short benchmark and the run lands as a row in Postgres with its metrics,
the duplicate-delivery test passes, and CI is green.

## 10. Hard design questions

The hardest "why?" questions, with the honest answer.

1. **Why a message broker for 10 runs a minute?** Not for throughput. Diagnosis takes
   seconds to minutes and ingestion milliseconds, so the broker keeps a slow or failing
   investigation from ever delaying ingestion (N6), with per-message retry and
   dead-lettering per consumer. Second, producers are ephemeral: a preempted worker must hand
   its result to something that is up at that moment. An HTTP endpoint is also an
   always-there target, so the real difference is who keeps it available: the provider for
   managed Pub/Sub, us for a self-run ingest service. That holds in deployment; the local
   emulator does not demonstrate it, and I say so in ADR 0001. On a fixed in-house cluster an
   HTTP endpoint plus a Postgres jobs table is simpler, and I would switch.
2. **Then what is the hard part?** Correctness under duplicates, of two kinds. Re-uploads and
   redeliveries carry the same content, so a content-hash id plus a ledger in the same
   transaction drops them. A worker that dies and re-executes a cell produces new content, so
   identity has to come from the sweep plan, with an explicit rule for which attempt counts.
   Tests cover both, under crash and concurrency, with any transport.
3. **Why an LLM? Isn't grep enough?** For known failures, yes, and grep-style rules run
   first. The agent only sees what rules and the config diff leave unexplained, and it must
   beat a no-LLM report on labelled runs or it does not ship.
4. **How do you know the agent is right?** Faults are injected with a known cause, so the
   golden set has ground truth. Category accuracy is measured against it in CI with recorded
   responses, and every diagnosis keeps its evidence and tool calls for review.
5. **Your golden set is synthetic. Does it generalize?** Partly. Injected faults cover known
   categories well and novel failures poorly. That is a stated limitation; real failed runs
   from public issues are added to the set when their logs are public.
6. **Why not use a framework for the agent?** The loop is small: tool calls, a step and
   token budget, a structured final answer. Owning it makes budgets and tracing
   exact. A framework becomes worth it with branching multi-agent flows (ADR 0005).
7. **Isn't this Log Detective?** Log Detective explains package build logs from one log. RunMortem
   works on benchmark runs: it compares metrics with a baseline, diffs configs, and finds
   regressions where the log has no error at all. Credit is in section 12.
8. **Who would actually use this, and what did you cut?** A team that runs regular sweeps
   and today triages by hand; section 1 gives public evidence of that work and admits it is
   not user-validated. Kubernetes, MCP and vector search were cut because no requirement
   needed them.

## 11. Planning review: problem, options, position

This section applies a fixed planning checklist to the plan itself: state what is really
being decided, work back from the user's problem with "why" questions, list genuinely
different options before judging any, then state a position and test its assumptions.
Section 11.4 states the author's position. A reader who wants to form an independent view
should do so before reading it.

### 11.1 What is being decided

Two questions were mixed in earlier drafts: what system solves the user's problem, and what
project shows senior backend and AI infrastructure skill. The design must answer the first;
the second is only a filter at the end (11.4). The open decision is not "Pub/Sub or a
Postgres jobs table". It is: what is the smallest system that answers the user's question,
and which parts of it carry real engineering weight. Code already written (PR 2, the worker
branch) is not a reason to keep anything.

### 11.2 The problem behind the ticket

The ticket reads "build an event pipeline and an investigator agent for benchmark runs".
Working back from the user:

1. **Why would anyone need this?** After a sweep, someone has to make a decision (ship a
   serving version, pick a GPU or a config), and some runs failed or look slower.
2. **Why is that hard?** For each bad run they must decide whether it is a real problem,
   noise, or a setup mistake, and what caused it.
3. **Why is finding the cause slow?** Each run's evidence is in three places (results,
   server log, config), and the comparison needs the right earlier runs, found by hand.
4. **Why by hand?** Benchmark tools write per-run files, and dashboards plot numbers over
   time. GuideLLM exports reports "for dashboards, analysis, and regression tracking" but
   does not compare runs or explain failures ([README](https://github.com/vllm-project/guidellm)).
   Nothing joins one run's config, metrics and logs to its comparable history and to the
   other failed runs of the same sweep.
5. **Why does that matter?** Without that join, one cause is investigated many times, and
   predictable failures are found only after the GPU hours are spent.

Root cause: a missing join (run to history to sibling failures) with correct run identity.
Not a missing LLM, and not a missing queue.

**The user's story** (numbers illustrative). Dana, an inference engineer, starts a sweep of
384 runs on Friday on 10 workers, some preemptible. On Saturday two workers are preempted;
the sweep resumes and re-runs 30 cells. On Monday the dashboard shows 41 failed runs and 12
slower ones. Where it goes wrong for her:

| What she sees | What is true | What would have helped |
|---|---|---|
| 384 + 30 results | 30 are re-executions of the same planned runs | Run identity from the plan (section 4) |
| 41 failures | 4 causes: 26 out-of-memory at concurrency 64 on the smaller GPU, 9 timeouts from one dead node, 4 from a wrong server flag, 2 unknown | **Grouping failures by log signature and config** |
| 12 slower runs | 9 share a serving version change from the last sweep; 3 are noise | Config diff and a noise band (section 3) |
| 26 out-of-memory runs | Predictable before the sweep started | Pre-run memory-fit check |
| 2 unknown | Need someone to read logs | The investigator agent |

Most of the value is in identity, grouping and the diff. The agent covers the smallest slice.
**Grouping failures by cause was missing from the plan.**

### 11.3 Options

The first design (a broker, a store, rules and an agent) was set aside while listing these.

| Option | Idea |
|---|---|
| A. Event pipeline | The current design: producers publish events, a worker stores runs, rules and an agent explain them |
| B. Less code: a CLI | `runmortem triage <sweep>` reads result files and logs, applies plan identity, groups failures, diffs against a baseline sweep and prints a report. One database file, no broker, no service |
| C. Storage-driven ingestion | Workers only upload artifacts, which they must do anyway (ADR 0007). The bucket's object-created notification is the event. Cloud Storage sends these to Pub/Sub at least once, possibly duplicated and unordered ([docs](https://docs.cloud.google.com/storage/docs/pubsub-notifications)), so the idempotent consumer is unchanged. Workers carry no publisher code |
| D. Prevention first | Plan the sweep: drop configs that cannot fit in memory and run the riskiest cells first; explanation second |
| E. CI-native | A GitHub Action that runs after a benchmark job and comments on the pull request with the diff against the main branch and grouped failures |
| F. Contribute upstream | Add comparison and grouping to GuideLLM instead of a new project |
| G. Automated bisection | On a regression, bisect the serving version range, as the vLLM RFC proposes |

Inverting the constraint ("solve it by deleting code") gives option B, and shows that the
broker and the agent are layers on top of a small core, not the core itself.

### 11.4 Position, then filter

Criteria: value to the user per hour of work; backend depth (correctness under failure,
data modelling, operations); AI infrastructure depth; fits about 28 hours of work before
2026-12-26; holds up under the hard design questions in section 10.

| Option | User value | Backend depth | AI depth | Fits time | Verdict |
|---|---|---|---|---|---|
| A | Medium as planned (agent-heavy) | High | High | Tight | Too much weight on the agent |
| B | High | Low alone | Low | Easy | The right core, too thin alone |
| C | High | High | Medium | Medium | Best production shape; bucket notifications cannot be exercised in the local emulator setup |
| D | High | Medium | Low | Medium | Already in the plan as the memory check |
| E | Medium to high | Medium | Low | Medium | Later |
| F | High (real users) | Low to medium | Low | No: review time is outside our control | Not for this deadline |
| G | High | Medium | Low | No: needs GPU budget per bisection step | Out |

**Position.** Build B's logic (plan identity, failure grouping, config diff, baseline with a
noise band) as a library that both a CLI and the ingest worker use. Keep ingestion
event-driven (A), and name C as the production shape. Keep the agent gated on beating the
no-LLM report. Add failure grouping as a first-class feature, and build grouping and the
diff before the agent.

**On the broker, the reason that survives.** Not throughput. Producers
are ephemeral: a preempted notebook that finishes a run must hand the result to something
that is up at that moment, and cannot keep retrying after its session ends. A managed broker,
or bucket notifications, gives that; a single self-hosted HTTP endpoint makes ingestion
availability the producer's problem, which is where runs get lost (N1). Isolation of slow
diagnosis (N6) is the second reason. Said plainly: in the local setup the emulator adds no
availability, so this is an argument about the production shape, and it flips to the
Postgres jobs table for a fixed in-house cluster whose workers do not disappear.

**Assumptions checked.**

| Assumption | Holds? | If wrong |
|---|---|---|
| Teams run sweeps on unreliable workers | Yes for preemptible and free GPUs; weaker for fixed clusters | The jobs-table option becomes the better transport |
| Failures cluster into a few causes | Plausible (out-of-memory at high concurrency is systematic) but unmeasured | The golden set must include a clustered sweep to test it |
| The agent adds value on the leftover runs | Unknown | The eval gate decides; the no-LLM report ships either way |
| About 2 hours a day holds | Unknown | Cut order: agent last, then the load test |

**Decided on 2026-12-16 (approved by the owner), now applied:**

- Week 2: failure grouping (by log template and config) in the no-LLM report, and a
  `runmortem triage` CLI over the same library (section 3, plan by week).
- ADR 0001: the earlier rationale is replaced by the ephemeral-producer and N6
  reasons, stated as true for managed Pub/Sub in deployment and not demonstrated by the
  local emulator, with storage notifications named as the production shape.
- Weeks 3 and 4 unchanged.

For the code that follows, each pull request still does one thing. The remaining gap in
review is a second person: one experienced engineer reading this document before code
resumes would catch what a single author and a model both miss.

## 12. Prior art and credits

RunMortem is an independent project built from public tools and public documentation only.

- [Log Detective](https://github.com/fedora-copr/logdetective) (Fedora, Apache-2.0):
  explains build logs with Drain3 and an LLM behind a FastAPI service. RunMortem differs in
  scope (benchmark runs, not package builds), correlates logs with metrics and config
  diffs, detects regressions with no error in the log, and is event-driven with evals from
  injected faults.
- [GuideLLM](https://github.com/vllm-project/guidellm) (Apache-2.0): benchmark client.
- [Drain3](https://github.com/IBM/Drain3) (MIT): online log template mining.
- Google Cloud Pub/Sub documentation on at-least-once and exactly-once delivery, ack
  deadlines and dead-letter topics, and the [Pub/Sub emulator](https://cloud.google.com/pubsub/docs/emulator).
- [OpenTelemetry](https://opentelemetry.io/) messaging semantic conventions.
- [Ollama](https://github.com/ollama/ollama) and [vLLM](https://github.com/vllm-project/vllm).
