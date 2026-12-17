# 0001. Google Pub/Sub as the event broker

Status: Accepted · Date: 2026-12-12 · Rationale revised: 2026-12-16 (design doc, section 11)

## Context

Runs are reported by up to 10 remote benchmark workers, some on preemptible GPUs, at 1 to 10
per minute and in batches of up to 1,000 when a worker re-uploads a sweep (N3). Processing time per event varies by four orders of
magnitude: ingesting a run takes milliseconds, while an agent investigation takes seconds
to minutes (N6). Events are independent; no ordering is needed across runs.

## Decision drivers

1. **Per-message acknowledgement.** A slow or failing event must not hold back the ones
   behind it (N6).
2. **Built-in retry and dead-lettering.** Poison messages must leave the main flow after a
   bounded number of attempts without custom code.
3. **No ordering requirement.** Paying for ordering guarantees buys nothing here.
4. **Absorb bursts and scale consumers on backlog** without pre-planning partitions (N3).
5. **Low operational burden** for a small team: no brokers or partitions to size and
   rebalance.

## Options considered

| Option | Fit | Main cost |
|---|---|---|
| **Google Pub/Sub** | Per-message ack with lease extension; retry policy with exponential backoff and dead-letter topics built in; no partitions; consumers scale on backlog; managed | At-least-once only; no replay of acked messages beyond the retention or snapshot window; ties production to GCP's API |
| **Kafka** | Durable, replayable log; strict order per partition; very high throughput | Progress is a committed offset per partition, so one slow message delays the commit of everything after it in that partition (head-of-line blocking against driver 1); consumer parallelism is capped by the partition count chosen in advance; retries and DLQ are application code; brokers and partitions to operate |
| **Postgres as a queue** (`SELECT ... FOR UPDATE SKIP LOCKED`) | One fewer system; transactional enqueue with the data | Every poll and lock is load on the same database that serves queries; retry, backoff, visibility timeouts and DLQ are all custom code; producers must reach the database |
| **AWS SQS** | Same per-message model as Pub/Sub, with DLQ | Equivalent for this workload; choosing between them is a cloud choice, not an architectural one |

## Honest assessment

At the stated workload the Postgres option (fronted by an HTTP endpoint so producers never
hold database credentials) also meets every requirement, so the choice rests on two narrower
reasons, stated precisely.

1. **Producers are ephemeral, so the sink must be up when a run finishes (N1).** A
   preempted notebook that finishes a run hands the result to whatever is reachable at that
   moment and cannot keep retrying after its session ends. Any always-available target meets
   this, an HTTP endpoint included, so this alone does not favour a broker. What separates
   the options is who keeps the sink available and durable: with managed Pub/Sub that is the
   provider's job, with a self-run ingest service it is ours (uptime, a durable write before
   the response, retries on our side). A managed HTTP ingest service would close most of that
   gap.
2. **Slow diagnosis must never delay ingestion (N6)**, with per-message retry and
   dead-lettering for each consumer (drivers 1 and 2) and no polling load on the database.

**Not demonstrated locally.** In the development setup the Pub/Sub emulator runs on the same
machine as everything else, so it adds no availability: reason 1 is a property of the
deployed shape (managed Pub/Sub), not something the demo shows. Reason 2 does show locally.
The production shape that removes the self-run endpoint entirely is storage-driven:
producers upload results to a bucket and the bucket's object-finalize notifications publish
to Pub/Sub (design doc, section 11.3, option C); those notifications are also at least once,
so ADR 0002 applies unchanged. Publishing and handling sit behind two small functions, so
moving to the Postgres option is a contained change.

## Decision

Use Pub/Sub: topic `runs`, pull subscription `runs-ingest` with streaming pull and
client-side flow control. The code uses the official client and only the Pub/Sub API, so it
runs unchanged against the emulator in development and the managed service in production.

## Consequences

- Delivery is at least once, so every consumer must be idempotent (ADR 0002).
- Slow work never blocks fast work: each message is leased and acked on its own.
- Retry with backoff and dead-lettering after 5 attempts are subscription settings (week 2).
- No ordering is assumed anywhere. Baselines sort by the run's own `occurred_at`.
- Rebuilding derived data means re-reading from Postgres, not replaying the broker.

## When this decision would flip

- **Replay becomes a requirement**: for example, recomputing every diagnosis from the raw
  event history after changing the detector, or adding new consumers that must read all past
  events. A retained log (Kafka) is the natural fit.
- **Strict per-key ordering matters**: for example, state transitions of one run arriving as
  several events that must be applied in order.
- **Sustained throughput in the hundreds of thousands of events per second**, where Kafka's
  batching and per-partition sequential I/O give better cost per event.
- **No cloud dependency is allowed**: then SQS or Pub/Sub are out, and a Postgres queue is
  reasonable up to roughly hundreds of events per second, or Kafka beyond that.
- **The project stays at one producer type and one consumer**: then the Postgres option is
  simpler to run and should replace the broker.
- **Workers are a fixed in-house cluster that does not disappear**: the ephemeral-producer
  reason falls away, and an HTTP endpoint plus a Postgres jobs table is the simpler choice.
