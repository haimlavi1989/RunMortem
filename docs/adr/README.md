# Architecture decision records

One file per decision that is hard to reverse. Each has: Status, Date, Context, Decision,
Alternatives, Consequences, and when the decision would flip. Requirement ids (F1, N1, ...)
refer to [SPEC.md](../../SPEC.md).

| ADR | Decision |
|---|---|
| [0001](0001-message-broker.md) | Google Pub/Sub as the event broker |
| [0002](0002-run-identity-and-idempotent-consumer.md) | Run ids from the sweep plan, attempt ids from content, idempotent consumer |
| [0003](0003-postgres.md) | Postgres as the only datastore |
| [0004](0004-rules-before-agent.md) | Deterministic rules before the agent |
| [0005](0005-bounded-agent-loop.md) | Own bounded agent loop, no framework |
| [0006](0006-trace-context-in-message-attributes.md) | Trace context in message attributes |
| [0007](0007-artifacts-by-reference.md) | Artifacts by reference with a digest |
| [0008](0008-python.md) | Python |
