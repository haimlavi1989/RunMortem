"""The week 1 definition of done: duplicates, crashes and re-executions never change the result."""

import threading
from itertools import permutations
from unittest import mock

import psycopg
import pytest

from runmortem import ingest
from runmortem.ingest import Outcome, apply_event
from runmortem.settings import Settings
from tests import factories
from tests.integration.conftest import count

pytestmark = pytest.mark.integration

TABLES = ("processed_messages", "run_attempts", "run_metrics")


def test_same_event_twice_is_stored_once(conn: psycopg.Connection) -> None:
    event = factories.run_completed()

    assert apply_event(conn, event, message_id="1") is Outcome.APPLIED
    assert apply_event(conn, event, message_id="2") is Outcome.DUPLICATE

    assert [count(conn, t) for t in TABLES] == [1, 1, 1]


def test_ledger_keeps_the_message_that_applied_the_event(conn: psycopg.Connection) -> None:
    event = factories.run_completed()
    apply_event(conn, event, message_id="first")
    apply_event(conn, event, message_id="second")

    row = conn.execute("SELECT message_id FROM processed_messages").fetchone()
    assert row == ("first",)


def test_crash_mid_transaction_leaves_nothing_and_redelivery_succeeds(
    conn: psycopg.Connection,
) -> None:
    """Ledger and attempt are written, then the process "dies" before commit."""
    event = factories.run_completed()

    with (
        mock.patch.object(ingest, "_insert_metrics", side_effect=RuntimeError("worker killed")),
        pytest.raises(RuntimeError),
    ):
        apply_event(conn, event, message_id="1")
    assert [count(conn, t) for t in TABLES] == [0, 0, 0]

    assert apply_event(conn, event, message_id="1") is Outcome.APPLIED
    assert [count(conn, t) for t in TABLES] == [1, 1, 1]


def test_concurrent_duplicates_apply_exactly_once(
    conn: psycopg.Connection, migrated_settings: Settings
) -> None:
    """Two workers get the same message at the same time (redelivery during slow processing)."""
    event = factories.run_completed()
    workers = 8
    barrier = threading.Barrier(workers)
    outcomes: list[Outcome] = []
    lock = threading.Lock()

    def worker() -> None:
        with psycopg.connect(migrated_settings.database_url) as own:
            barrier.wait()
            result = apply_event(own, event, message_id="same")
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert sorted(outcomes) == [Outcome.APPLIED] + [Outcome.DUPLICATE] * (workers - 1)
    assert [count(conn, t) for t in TABLES] == [1, 1, 1]


def _canonical_attempt(conn: psycopg.Connection, run_id: str) -> int:
    row = conn.execute("SELECT attempt FROM canonical_runs WHERE run_id = %s", (run_id,)).fetchone()
    assert row is not None
    return int(row[0])


@pytest.mark.parametrize("order", list(permutations([1, 2])))
def test_re_execution_counts_once_whatever_arrives_first(
    conn: psycopg.Connection, order: tuple[int, ...]
) -> None:
    """A worker died after publishing attempt 1 and the cell ran again.

    Both attempts are kept, the run is counted once, and attempt 2 is canonical even when it
    arrives first. Each attempt is also redelivered, which must change nothing.
    """
    attempts = {
        n: factories.run_completed(attempt=n, results=f'{{"n": {n}}}'.encode()) for n in (1, 2)
    }
    for n in order:
        assert apply_event(conn, attempts[n], message_id=f"m{n}") is Outcome.APPLIED
    for n in order:
        assert apply_event(conn, attempts[n], message_id=f"redelivery-{n}") is Outcome.DUPLICATE

    assert [count(conn, t) for t in TABLES] == [2, 2, 2]
    assert count(conn, "canonical_runs") == 1
    assert _canonical_attempt(conn, attempts[1].run_id) == 2
