"""Idempotent ingestion of `run.completed` events (ADR 0002).

`apply_event` is the whole correctness story and knows nothing about Pub/Sub:
one transaction writes the dedupe ledger row and the attempt, or nothing at all.
`handle_message` adds the broker rule: ack only after the commit succeeded.
"""

import enum
import logging

from google.cloud.pubsub_v1.subscriber.message import Message
from psycopg import Connection
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import ValidationError

from runmortem.events import RunCompleted

log = logging.getLogger(__name__)


class Outcome(enum.StrEnum):
    APPLIED = "applied"
    DUPLICATE = "duplicate"


def apply_event(conn: Connection, event: RunCompleted, message_id: str) -> Outcome:
    """Store the attempt once. Safe to call any number of times with the same event.

    A re-executed run arrives as a different attempt with its own event_id, so it is stored
    as a second row; which attempt counts is the canonical_runs view's job, not this one's.

    The ledger insert comes first. If another transaction is inserting the same event_id at
    the same moment, Postgres makes this one wait on the primary key until the other commits
    or rolls back, so two workers can never both apply the same event.
    """
    with conn.transaction():
        claimed = conn.execute(
            """
            INSERT INTO processed_messages (event_id, event_type, message_id)
            VALUES (%s, %s, %s)
            ON CONFLICT (event_id) DO NOTHING
            RETURNING event_id
            """,
            (event.event_id, event.event_type, message_id),
        ).fetchone()
        if claimed is None:
            return Outcome.DUPLICATE
        _insert_attempt(conn, event)
        _insert_metrics(conn, event)
    return Outcome.APPLIED


def _insert_attempt(conn: Connection, event: RunCompleted) -> None:
    cfg = event.config
    conn.execute(
        """
        INSERT INTO run_attempts (attempt_id, run_id, sweep_id, cell_key, repeat_index,
                                  attempt, status, occurred_at, model, backend, hardware,
                                  config, error_message, results_sha256, logs_sha256,
                                  results_uri)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            event.attempt_id,
            event.run_id,
            event.sweep_id,
            event.cell_key,
            event.repeat_index,
            event.attempt,
            event.status,
            event.occurred_at,
            cfg.model,
            cfg.backend,
            cfg.hardware,
            Jsonb(cfg.model_dump(mode="json")),
            event.error_message,
            event.artifacts.results_sha256,
            event.artifacts.logs_sha256,
            event.artifacts.results_uri,
        ),
    )


def _insert_metrics(conn: Connection, event: RunCompleted) -> None:
    m = event.metrics
    conn.execute(
        """
        INSERT INTO run_metrics (attempt_id, requests_completed, requests_failed,
                                 ttft_ms_p50, ttft_ms_p95, itl_ms_p50, itl_ms_p95,
                                 request_latency_ms_p50, request_latency_ms_p95,
                                 output_tokens_per_s)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            event.attempt_id,
            m.requests_completed,
            m.requests_failed,
            m.ttft_ms_p50,
            m.ttft_ms_p95,
            m.itl_ms_p50,
            m.itl_ms_p95,
            m.request_latency_ms_p50,
            m.request_latency_ms_p95,
            m.output_tokens_per_s,
        ),
    )


def handle_message(pool: ConnectionPool, message: Message) -> None:
    """Pub/Sub callback body. Never raises: every path ends in exactly one ack or nack."""
    context = {"message_id": message.message_id, "delivery_attempt": message.delivery_attempt}
    try:
        event = RunCompleted.from_message(message.data)
    except ValidationError:
        # A malformed message will never succeed. Week 2 routes it to a dead-letter topic
        # after a few attempts; until then it is nacked and logged.
        log.exception("invalid run.completed payload", extra=context)
        message.nack()
        return

    context |= {
        "event_id": event.event_id,
        "run_id": event.run_id,
        "attempt_id": event.attempt_id,
        "attempt": event.attempt,
    }
    try:
        with pool.connection() as conn:
            outcome = apply_event(conn, event, message.message_id)
    except Exception:
        # Nothing was committed (the transaction rolled back), so redelivery is safe.
        log.exception("failed to store attempt, will be redelivered", extra=context)
        message.nack()
        return

    # Only now is the effect durable. If this ack is lost, the redelivery hits the ledger.
    message.ack()
    log.info("run.completed processed", extra=context | {"outcome": outcome.value})
