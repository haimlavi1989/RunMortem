# 0003. Postgres as the only datastore, pgvector only if evals justify it

Status: Accepted · Date: 2026-12-12

## Context

The system stores runs, normalized metrics, the dedupe ledger, log templates, diagnoses and
possibly embeddings of diagnoses for "find similar past incidents". Volume is about
100,000 runs a year and thousands to tens of thousands of vectors. Queries are relational:
baselines filter runs by model, backend and hardware and compare metrics over time;
diagnoses join to runs and evidence.

## Decision drivers

1. **The ledger row and the run must commit in one transaction** (ADR 0002, N1, N2). Any
   split across stores breaks that guarantee.
2. **Relational queries with filters and joins** for baselines and the API (F3, F5).
3. **Vector search at small scale**, always combined with relational filters (same model
   family, same backend).
4. **One system to operate, back up and secure.**

## Options considered

| Option | Fit | Main cost |
|---|---|---|
| **Postgres + pgvector** | ACID transactions across all tables; SQL joins and filters; HNSW and IVFFlat indexes for vectors in the same query as the filters | Vector search is less tuned than dedicated engines at very large scale |
| Postgres + dedicated vector database (Qdrant, Weaviate) | Better ANN performance and features at large scale | Two stores to keep in sync; no transaction across them; another system to run |
| Postgres + columnar store (ClickHouse) for metrics | Fast aggregations over very large metric histories | Two stores; the ledger and the run can no longer commit together without an outbox |
| Document store (MongoDB) | Flexible schema for configs | Weaker relational queries; the config is already well served by JSONB |

## Decision

Postgres 16 is the single datastore. The pgvector extension is available in the image but
is not enabled: no requirement needs semantic search yet, and exact matches on log template
ids and config keys cover repeated incidents. It is enabled only if an eval on the golden
set shows that similar-incident retrieval raises the agent's category accuracy. Configs are kept as JSONB,
with the fields that queries filter on promoted to indexed columns. Schema changes are
versioned with Alembic.

## Consequences

- The idempotency guarantee is a plain database transaction.
- Baseline and comparison queries are SQL, testable against a real database in
  CI.
- Analytical queries over long metric histories will be slower than in a columnar store.
  At the expected volume this is not noticeable.

## When this decision would flip

- **Vectors in the many millions with high query rates**, or advanced retrieval features
  (hybrid sparse plus dense, multi-tenancy at scale): a dedicated vector database, fed from
  Postgres through an outbox so the transactional guarantee stays in Postgres.
- **Metric history in the billions of rows** with interactive aggregations across it: a
  columnar store for metrics, again fed asynchronously.
- **Write rates where a single primary saturates**: partitioning by time first, then
  sharding.
