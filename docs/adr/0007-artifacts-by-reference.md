# 0007. Artifacts by reference with a digest

Status: Accepted · Date: 2026-12-12

## Context

Results files reach 5 MB and logs 50 MB; Pub/Sub messages are limited to 10 MB. Ingestion
reads only the config and summary metrics (N4).

## Decision

The event carries `results_uri`, `results_sha256` and `logs_sha256`. Artifacts are written
before the event is published. Locally the store is the filesystem (`file://`); object
storage fits the same contract.

## Alternatives

- Inline artifacts: fails on large logs; every redelivery resends them.
- Inline small, reference large: two code paths and a threshold.

## Consequences

- Messages stay about 2 KB; digests feed the attempt id and prove integrity.
- The artifact store is a dependency of detection and the agent.

## When it flips

Every consumer always needs the full artifact and artifacts stay well under 1 MB.
