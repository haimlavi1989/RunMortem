# 0007. Artifacts by reference with a digest, not in the message

Status: Accepted · Date: 2026-12-12

## Context

A run's results file is 100 KB to 5 MB and its server log can reach 50 MB. The event body
without them is about 2 KB. The ingest worker needs only the config and summary metrics; the
detector and the agent read logs, and only for some runs.

## Decision drivers

1. **Message size limits**: Pub/Sub accepts messages up to 10 MB, so a large log cannot be
   sent at all.
2. **Ingestion latency and cost scale with bytes moved** (N4): every redelivery would resend
   tens of MB to a consumer that does not read them.
3. **Integrity**: whoever reads an artifact later must be able to prove it is the one the
   event described.

## Options considered

| Option | Fit | Main cost |
|---|---|---|
| **Reference plus SHA-256 digest in the event** (claim check pattern) | Small messages; artifacts fetched only by consumers that need them; digest proves integrity and feeds the run id (ADR 0002) | Artifact store must be reachable and retained at least as long as the run is investigated |
| Inline artifacts in the message | One system | Breaks on large logs; redelivery resends everything |
| Inline small artifacts, reference large ones | Saves a fetch for small runs | Two code paths and a size threshold to maintain |

## Decision

The event carries `results_uri`, `results_sha256` and `logs_sha256`. The artifacts are
written before the event is published. Locally the store is the filesystem (`file://`); the
same contract fits object storage (`gs://`, `s3://`).

## Consequences

- Messages stay around 2 KB regardless of log size.
- The digests make the run id content-addressed and let readers verify artifacts.
- Artifacts must exist before publish, and the artifact store becomes a dependency of the
  detector and the agent.

## When this decision would flip

- **Every consumer always needs the full artifact and artifacts are reliably small** (well
  under 1 MB): inlining removes a fetch and a dependency.
