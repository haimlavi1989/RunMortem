# 0001. Google Pub/Sub as the event broker

Status: Accepted · Date: 2026-12-12

## Context

Up to 10 benchmark workers, some preemptible, report runs at 1 to 10 a minute and up to
1,000 in a minute on a batch re-upload (N3). Ingesting a run takes milliseconds; diagnosing
one takes seconds to minutes (N6). No ordering is needed across runs.

## Decision

Pub/Sub: topic `runs`, pull subscription `runs-ingest`, per-message ack, retry with backoff
and a dead-letter topic after 5 attempts. Two reasons:

1. Producers are ephemeral, so the sink must be available when a run finishes (N1). Any
   always-on endpoint meets that; the difference is who keeps it available. With managed
   Pub/Sub it is the provider. This holds in deployment, not with the local emulator.
2. A slow or failing diagnosis never delays ingestion (N6), with retry and dead-lettering
   per consumer and no polling load on the database.

Publish and handle sit behind two small functions, so replacing the broker is contained.

## Alternatives

- HTTP ingest endpoint plus a Postgres jobs table (`SKIP LOCKED`): meets every requirement
  at this scale; retry, visibility timeouts and dead-lettering become our code.
- Kafka: one slow message holds back its partition's offset; partitions sized in advance;
  brokers to run.
- SQS: same model as Pub/Sub; a cloud choice, not an architectural one.

## Consequences

- At-least-once delivery, so the consumer must be idempotent (ADR 0002).
- Production is tied to the Pub/Sub API.

## When it flips

A fixed in-house cluster where producers reach the database reliably: HTTP endpoint plus a
jobs table is simpler.
