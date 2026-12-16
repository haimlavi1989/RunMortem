"""Publisher, emulator, worker and Postgres together, with duplicate publishes."""

import threading
import time
import uuid
from collections.abc import Iterator

import psycopg
import pytest

from runmortem import pubsub, worker
from runmortem.settings import Settings
from tests import factories
from tests.integration.conftest import count

pytestmark = pytest.mark.integration


@pytest.fixture
def running_worker(migrated_settings: Settings) -> Iterator[Settings]:
    suffix = uuid.uuid4().hex[:8]
    settings = migrated_settings.model_copy(
        update={"runs_topic": f"runs-{suffix}", "ingest_subscription": f"ingest-{suffix}"}
    )
    pubsub.ensure_topology(settings)
    stop = threading.Event()
    thread = threading.Thread(target=worker.run, args=(settings, stop), daemon=True)
    thread.start()
    yield settings
    stop.set()
    thread.join(timeout=30)
    assert not thread.is_alive(), "worker did not shut down"


def _wait_for(predicate: object, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():  # type: ignore[operator]
            return
        time.sleep(0.2)
    raise AssertionError("condition not met in time")


def test_duplicate_publishes_end_as_one_attempt_per_run(
    running_worker: Settings, conn: psycopg.Connection
) -> None:
    run_a = factories.run_completed()
    run_b = factories.run_completed(max_concurrency=4)

    for event in (run_a, run_a, run_b, run_a, run_b):
        pubsub.publish_run_completed(running_worker, event)

    _wait_for(lambda: count(conn, "run_attempts") == 2)
    time.sleep(1)  # give stray duplicates time to arrive; they must not add rows
    assert count(conn, "run_attempts") == 2
    assert count(conn, "processed_messages") == 2
    assert count(conn, "run_metrics") == 2
