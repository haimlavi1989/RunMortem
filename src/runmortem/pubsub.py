"""Thin helpers over the official Pub/Sub client: setup and publishing."""

import contextlib
import os

from google.api_core.exceptions import AlreadyExists
from google.cloud import pubsub_v1

from runmortem.events import RunCompleted
from runmortem.settings import Settings


def use_emulator(settings: Settings) -> None:
    """Point the Google client at the emulator.

    The client library only reads PUBSUB_EMULATOR_HOST from the process environment, while
    settings may come from `.env`, so copy it across before any client is created.
    """
    if settings.pubsub_emulator_host:
        os.environ["PUBSUB_EMULATOR_HOST"] = settings.pubsub_emulator_host


def ensure_topology(settings: Settings) -> None:
    """Create the topic and the ingest subscription if missing. Safe to run repeatedly."""
    use_emulator(settings)
    publisher = pubsub_v1.PublisherClient()
    subscriber = pubsub_v1.SubscriberClient()
    topic = publisher.topic_path(settings.pubsub_project_id, settings.runs_topic)
    subscription = subscriber.subscription_path(
        settings.pubsub_project_id, settings.ingest_subscription
    )
    try:
        with contextlib.suppress(AlreadyExists):
            publisher.create_topic(request={"name": topic})
        with contextlib.suppress(AlreadyExists):
            subscriber.create_subscription(
                request={
                    "name": subscription,
                    "topic": topic,
                    "ack_deadline_seconds": settings.ingest_ack_deadline_s,
                }
            )
    finally:
        subscriber.close()


def publish_run_completed(
    settings: Settings,
    event: RunCompleted,
    publisher: pubsub_v1.PublisherClient | None = None,
) -> str:
    """Publish one event and wait for the broker to accept it. Returns the broker message id.

    Waiting makes a failed publish visible to the caller. Publishing the same run again is
    harmless: the event id is derived from content, so the consumer drops the duplicate.
    """
    use_emulator(settings)
    client = publisher or pubsub_v1.PublisherClient()
    topic = client.topic_path(settings.pubsub_project_id, settings.runs_topic)
    body, attributes = event.to_message()
    # Attributes are keyword arguments in this API; the type stubs only describe the fixed ones.
    future = client.publish(topic, body, **attributes)  # type: ignore[arg-type]
    message_id: str = future.result(timeout=30)
    return message_id
