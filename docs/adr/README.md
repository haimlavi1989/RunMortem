# Architecture Decision Records

Each record follows one structure: context, decision drivers (taken from the requirements
and workload in [the design doc](../design.md#2-requirements)), options considered,
decision, consequences, and **when this decision would flip**: the requirement or scale at
which a rejected option becomes the better one. Project constraints such as budget or
"runs on a laptop" are never used as drivers.

A decision is changed by a new ADR that supersedes the old one, not by editing history.

| # | Decision | Main drivers | Status |
|---|---|---|---|
| [0001](0001-message-broker.md) | Google Pub/Sub as the event broker (simpler Postgres option noted; ephemeral producers, managed availability) | N6, per-message ack, native retry and DLQ | Accepted |
| [0002](0002-content-hash-ids-and-idempotent-consumer.md) | Plan-derived run ids, content-hash attempt ids, idempotent consumer, ack after commit | N1, N2 | Accepted |
| [0003](0003-postgres-and-pgvector.md) | Postgres as the only datastore; pgvector only if evals justify it | N2 (one transaction), volume, ops | Accepted |
| [0004](0004-rules-before-agent.md) | Deterministic rules before the LLM agent | N5, N7, N9 | Accepted |
| [0005](0005-bounded-agent-loop.md) | A bounded, own agent loop instead of a framework | N7, N8, N9 | Accepted |
| [0006](0006-trace-context-in-message-attributes.md) | W3C trace context in message attributes | N8 | Accepted |
| [0007](0007-artifacts-by-reference.md) | Artifacts by reference with a digest, not in the message | Artifact sizes, N4 | Accepted |
| [0008](0008-python.md) | Python as the implementation language | I/O-bound workload, ecosystem | Accepted |

Planned, written when the decision is made: the no-LLM report versus the agent, decided by
the eval (week 3), and the pre-run memory check formula (week 4). Kubernetes, MCP and vector
search were cut; see the cut list in the design doc.
