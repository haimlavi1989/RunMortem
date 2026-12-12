"""The ingest worker process: streaming pull from the ingest subscription."""

import logging
import signal
import threading
from types import FrameType

from google.cloud import pubsub_v1
from psycopg_pool import ConnectionPool

from runmortem import pubsub
from runmortem.ingest import handle_message
from runmortem.settings import Settings

log = logging.getLogger(__name__)

# Messages held by this worker at once. It bounds memory and how much work is redelivered
# if the worker dies; the pool size matches so no callback waits for a connection.
MAX_IN_FLIGHT = 10


def run(settings: Settings, stop: threading.Event) -> None:
    """Consume until `stop` is set, then stop pulling and let in-flight messages finish."""
    pubsub.use_emulator(settings)
    subscriber = pubsub_v1.SubscriberClient()
    path = subscriber.subscription_path(settings.pubsub_project_id, settings.ingest_subscription)
    flow = pubsub_v1.types.FlowControl(max_messages=MAX_IN_FLIGHT)

    with (
        ConnectionPool(settings.database_url, min_size=1, max_size=MAX_IN_FLIGHT) as pool,
        subscriber,
    ):
        future = subscriber.subscribe(
            path,
            callback=lambda message: handle_message(pool, message),
            flow_control=flow,
            # On shutdown, let callbacks that are running finish, so our own shutdown never
            # abandons a message between commit and ack.
            await_callbacks_on_shutdown=True,
        )
        log.info("worker started on %s", path)
        stop.wait()
        future.cancel()  # stop pulling; unacked held messages go back to the broker
        future.result(timeout=30)  # wait for the shutdown, including running callbacks
    log.info("worker stopped")


def run_until_signalled(settings: Settings) -> None:
    stop = threading.Event()

    def _stop(signum: int, _: FrameType | None) -> None:
        log.info("shutdown requested by signal %s", signum)
        stop.set()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    run(settings, stop)
