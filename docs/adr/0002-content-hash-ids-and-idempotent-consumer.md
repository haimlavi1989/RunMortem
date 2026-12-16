# 0002. Plan-derived run ids, content-hash attempt ids, idempotent consumer

Status: Accepted · Date: 2026-12-12

## Context

Pub/Sub delivers each message at least once (ADR 0001). A message is redelivered when the
ack deadline expires, when an ack is lost, or when a worker dies mid-processing. Separately,
the same run can be published more than once: the publisher retries after a timeout, or the
same results are re-imported. The broker's `message_id` is stable across redelivery but new
on every publish, so it cannot detect the second case.

A third case has new content: a benchmark worker on a preemptible GPU dies and the sweep
resumes, re-executing a cell that was already reported. The results differ, so no content
hash matches, yet it is the same planned run and must count once in baselines (N2).

## Decision drivers

1. **N1, no lost runs**: a crash at any point must lead to the run being stored eventually.
2. **N2, no double counting**: a duplicate run would skew the baseline that regression
   detection depends on (F3).
3. Must hold under **concurrent duplicates**: two workers can hold the same message when a
   lease expires during slow processing.
4. Must not depend on broker features that the dead-letter and retry setup needs to stay
   compatible with.

## Options considered

| Option | Redelivery | Duplicate publish | Notes |
|---|---|---|---|
| Key on broker `message_id` | Yes | No | New id on every publish |
| Random UUID per run in the producer | Yes | No | A retry from a fresh process makes a new UUID |
| **Key derived from run content** | Yes | Yes | Same upload, same id; a re-execution gets a new id |
| **Run id from the sweep plan, plus content-hash attempt id** | Yes | Yes | Also identifies a re-execution as the same run; needs a sweep plan and an attempt counter |
| Pub/Sub exactly-once delivery | Yes | No | Pull subscriptions only, subscribers in one region; Google's documentation states it does not remove duplicates from publish retries |

And for where to record that an event was applied:

| Option | Notes |
|---|---|
| Unique key on `runs.run_id` only | Enough while one message writes one row; does not generalize to multi-row effects or side effects |
| **Ledger table `processed_messages` written in the same transaction** | Generic for any effect; records when and from which message an event was applied |
| Separate dedupe store (Redis `SETNX`) | Not atomic with the write: a crash between the two leaves them inconsistent |

## Decision

1. `run_id = sha256(canonical_json([sweep_id, cell_key, repeat_index]))`, where `cell_key`
   is the hash of the canonical config. It names the planned run. Hashing a JSON array keeps
   the parts from running into each other.
2. `attempt_id = sha256(canonical_json([run_id, attempt, results_sha256, logs_sha256]))`.
   Canonical JSON has sorted keys, no insignificant whitespace, UTF-8. Timestamps are excluded
   on purpose. It names one stored upload. `run_id` is part of it so that two repeats with
   byte-identical artifacts (possible with a deterministic mock server) stay two runs instead
   of colliding into one; the config is covered through `cell_key`.
3. `event_id = sha256(event_type + ":" + attempt_id)`, so one attempt can later carry other
   event types with their own ids.
4. Every attempt is stored. The attempt with the highest `attempt` number is canonical for
   its `run_id` (ties: later `occurred_at`, then higher `attempt_id`); baselines read only
   canonical attempts. The sweep runner persists the attempt counter before starting a cell.
5. The worker applies an event in **one transaction**: insert the ledger row with
   `ON CONFLICT DO NOTHING`; if it already existed, commit and stop; otherwise write the run
   and metrics, then commit.
6. **Ack only after the commit succeeds**; nack on any failure.
7. The consumer recomputes the ids from the content and rejects a message whose ids do not
   match, so a buggy producer cannot merge two runs or split one.

## Consequences

- Every failure point resolves to exactly one committed effect (design doc, section 6).
- Concurrent duplicates are serialized by the primary key: the second insert waits for the
  first transaction, then sees the conflict.
- The ledger grows by one row per event. It must be kept at least as long as the broker can
  redeliver (7 days of retention by default); pruning is a later concern.
- A re-executed cell is a new attempt of the same run, not a new run, so baselines count it
  once. A different config is a different cell and a different run.
- Producers without a sweep plan (a one-off run) get a one-cell sweep of their own.

## When this decision would flip

- **The effect is not in a transactional store** (for example, writing to object storage or
  calling an external API). The ledger and the effect can no longer commit atomically; the
  effect itself must then be idempotent (conditional writes, idempotency keys on the API),
  or use an outbox.
- **Throughput where one ledger insert per event is a bottleneck** (tens of thousands of
  events per second on one database): batch the ledger writes or move deduplication into a
  stream processor with keyed state.
- **Runs are not planned in sweeps**, for example ad hoc runs from many sources with no
  shared plan. Then the producer must mint a stable run id and persist it before the first
  attempt, and attempts are grouped by that id.
