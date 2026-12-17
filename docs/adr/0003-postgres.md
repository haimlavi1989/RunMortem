# 0003. Postgres as the only datastore

Status: Accepted · Date: 2026-12-12

## Context

Runs, metrics, the dedupe ledger, log templates and diagnoses, about 100,000 runs a year.
Queries are relational: baselines filter by model, backend and hardware. The ledger row and
the run must commit together (ADR 0002).

## Decision

Postgres 16, schema versioned with Alembic. Configs as JSONB with the filtered fields
promoted to indexed columns. The pgvector extension is available in the image and not
enabled until an eval shows similar-incident search raises accuracy.

## Alternatives

- A separate vector database: two stores, no shared transaction.
- A columnar store for metrics: fast aggregation, but the ledger and run no longer commit
  together without an outbox.
- A document store: weaker joins; JSONB already covers flexible configs.

## Consequences

- Idempotency is one transaction; queries are SQL tested against a real database.

## When it flips

Millions of vectors at high query rates, or billions of metric rows with interactive
aggregation: a dedicated store fed from Postgres through an outbox.
