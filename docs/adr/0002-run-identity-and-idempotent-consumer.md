# 0002. Run ids from the sweep plan, attempt ids from content, idempotent consumer

Status: Accepted · Date: 2026-12-12

## Context

The broker redelivers (ADR 0001), publishers retry, and a preempted worker re-executes a
cell that was already reported. The first two repeat the same content; the third produces
new content for the same planned run. All must count once (N1, N2), including when two
workers hold the same message.

## Decision

- `cell_key = sha256(canonical config)`.
- `run_id = sha256([sweep_id, cell_key, repeat_index])`: the planned run.
- `attempt_id = sha256([run_id, attempt, results_sha256, logs_sha256])`: one stored upload.
- `event_id = sha256(event_type + ":" + attempt_id)`.
- Every attempt is stored. The highest `attempt` per `run_id` is canonical (ties: later
  `occurred_at`, then higher `attempt_id`); baselines read canonical attempts only. The
  sweep runner persists the attempt counter before starting a cell.
- The worker inserts `event_id` into `processed_messages` with `ON CONFLICT DO NOTHING`, in
  the same transaction as the run, and acks only after commit.

Hashes are over canonical JSON (sorted keys, no whitespace), so the parts never run together.

## Alternatives

- Broker `message_id`: new on every publish, misses publisher retries.
- Content hash as the run id: misses re-executions, so a resumed sweep counts twice.
- Pub/Sub exactly-once delivery: does not remove duplicates from publish retries.
- Dedupe in Redis: not atomic with the database write.

## Consequences

- Duplicates are dropped by a plain database transaction, with any transport.
- Producers need a sweep plan and a persisted attempt counter.

## When it flips

Runs with no sweep plan (ad hoc uploads): the run id falls back to the content hash and
re-executions can no longer be recognised.
