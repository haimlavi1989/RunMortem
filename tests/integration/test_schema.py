"""The canonical-attempt rule, checked in SQL against real Postgres.

Needs `docker compose up -d --wait` and `runmortem setup` (CI does both). Each test empties the
tables inside its own transaction and rolls back at the end, so it sees only its own rows and
leaves other tests' rows as they were.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from itertools import permutations

import psycopg
import pytest

from runmortem.events import RunCompleted
from runmortem.settings import Settings
from tests import factories

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
T1 = datetime(2026, 12, 13, 11, 0, tzinfo=UTC)


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    with psycopg.connect(Settings().database_url) as connection:
        connection.execute("TRUNCATE processed_messages, run_attempts, run_metrics")
        yield connection
        connection.rollback()


def _insert(conn: psycopg.Connection, event: RunCompleted) -> None:
    conn.execute(
        """
        INSERT INTO run_attempts (attempt_id, run_id, sweep_id, cell_key, repeat_index, attempt,
            status, occurred_at, model, backend, hardware, config, results_sha256, logs_sha256,
            results_uri)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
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
            event.config.model,
            event.config.backend,
            event.config.hardware,
            event.config.model_dump_json(),
            event.artifacts.results_sha256,
            event.artifacts.logs_sha256,
            event.artifacts.results_uri,
        ),
    )


def _canonical(conn: psycopg.Connection, run_id: str) -> str:
    row = conn.execute(
        "SELECT attempt_id FROM canonical_runs WHERE run_id = %s", (run_id,)
    ).fetchone()
    assert row is not None
    return str(row[0])


def test_highest_attempt_wins_in_any_arrival_order(conn: psycopg.Connection) -> None:
    attempts = [
        factories.run_completed(attempt=n, results=f'{{"n": {n}}}'.encode()) for n in (1, 2, 3)
    ]
    run_id = attempts[0].run_id
    for order in permutations(attempts):
        conn.execute("DELETE FROM run_attempts WHERE run_id = %s", (run_id,))
        for event in order:
            _insert(conn, event)
        assert _canonical(conn, run_id) == attempts[2].attempt_id


def test_same_attempt_number_breaks_ties_by_time_then_id(conn: psycopg.Connection) -> None:
    early = factories.run_completed(attempt=2, occurred_at=T0, logs=b"a\n")
    late = factories.run_completed(attempt=2, occurred_at=T1, logs=b"b\n")
    _insert(conn, late)
    _insert(conn, early)
    assert _canonical(conn, early.run_id) == late.attempt_id

    same_time = factories.run_completed(attempt=3, occurred_at=T0, logs=b"c\n")
    other = factories.run_completed(attempt=3, occurred_at=T0, logs=b"d\n")
    _insert(conn, same_time)
    _insert(conn, other)
    assert _canonical(conn, early.run_id) == max(same_time.attempt_id, other.attempt_id)


def test_superseded_attempts_are_kept(conn: psycopg.Connection) -> None:
    first = factories.run_completed(attempt=1, results=b'{"failed": true}')
    second = factories.run_completed(attempt=2)
    _insert(conn, first)
    _insert(conn, second)
    count = conn.execute(
        "SELECT count(*) FROM run_attempts WHERE run_id = %s", (first.run_id,)
    ).fetchone()
    assert count == (2,)


def test_each_repeat_is_its_own_canonical_run(conn: psycopg.Connection) -> None:
    r0 = factories.run_completed(sweep_id="sweep-repeats", repeat_index=0)
    r1 = factories.run_completed(sweep_id="sweep-repeats", repeat_index=1)
    _insert(conn, r0)
    _insert(conn, r1)
    rows = conn.execute(
        "SELECT count(*) FROM canonical_runs WHERE sweep_id = 'sweep-repeats'"
    ).fetchone()
    assert rows == (2,)


def test_duplicate_upload_is_rejected_by_the_key(conn: psycopg.Connection) -> None:
    event = factories.run_completed(sweep_id="sweep-dup")
    _insert(conn, event)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _insert(conn, event)
