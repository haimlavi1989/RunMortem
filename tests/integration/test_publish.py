"""Publish to the real Pub/Sub emulator and read the message back.

Needs `docker compose up -d --wait`. Uses its own topic and subscription per test so tests do
not interfere with each other or with a running worker.
"""

import uuid
from collections.abc import Iterator

import pytest
from google.cloud import pubsub_v1
from google.pubsub_v1.types import ReceivedMessage

from runmortem import pubsub
from runmortem.events import RunCompleted
from runmortem.settings import Settings
from tests import factories

pytestmark = pytest.mark.integration


@pytest.fixture
def settings() -> Iterator[Settings]:
    suffix = uuid.uuid4().hex[:8]
    s = Settings(runs_topic=f"runs-{suffix}", ingest_subscription=f"runs-ingest-{suffix}")
    pubsub.ensure_topology(s)
    yield s


def _pull_one(s: Settings) -> ReceivedMessage:
    subscriber = pubsub_v1.SubscriberClient()
    path = subscriber.subscription_path(s.pubsub_project_id, s.ingest_subscription)
    try:
        response = subscriber.pull(request={"subscription": path, "max_messages": 1}, timeout=10)
        assert len(response.received_messages) == 1
        message = response.received_messages[0]
        subscriber.acknowledge(request={"subscription": path, "ack_ids": [message.ack_id]})
        return message
    finally:
        subscriber.close()


def test_published_event_arrives_with_body_and_attributes(settings: Settings) -> None:
    event = factories.run_completed()

    message_id = pubsub.publish_run_completed(settings, event)

    received = _pull_one(settings)
    assert received.message.message_id == message_id
    assert RunCompleted.from_message(received.message.data) == event
    assert received.message.attributes["event_id"] == event.event_id


def test_ensure_topology_is_idempotent(settings: Settings) -> None:
    pubsub.ensure_topology(settings)  # second call must not raise


def test_republishing_a_run_gets_a_new_message_id_but_the_same_event_id(
    settings: Settings,
) -> None:
    """The reason ADR 0002 keys on event_id: the broker cannot tell these apart."""
    event = factories.run_completed()
    first = pubsub.publish_run_completed(settings, event)
    second = pubsub.publish_run_completed(settings, event)
    assert first != second
