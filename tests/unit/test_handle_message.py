"""The ack rule, tested with fakes: ack only after commit, nack on any failure."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest import mock

from runmortem import ingest
from runmortem.ingest import Outcome, handle_message
from tests import factories


class FakeMessage:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.message_id = "m-1"
        self.delivery_attempt = None
        self.acked = False
        self.nacked = False

    def ack(self) -> None:
        self.acked = True

    def nack(self) -> None:
        self.nacked = True


class FakePool:
    @contextmanager
    def connection(self) -> Iterator[Any]:
        yield object()


def _message() -> FakeMessage:
    body, _ = factories.run_completed().to_message()
    return FakeMessage(body)


def test_acks_after_successful_apply() -> None:
    message = _message()
    with mock.patch.object(ingest, "apply_event", return_value=Outcome.APPLIED):
        handle_message(FakePool(), message)  # type: ignore[arg-type]
    assert message.acked and not message.nacked


def test_acks_duplicates_so_they_stop_being_redelivered() -> None:
    message = _message()
    with mock.patch.object(ingest, "apply_event", return_value=Outcome.DUPLICATE):
        handle_message(FakePool(), message)  # type: ignore[arg-type]
    assert message.acked and not message.nacked


def test_nacks_when_the_database_fails() -> None:
    message = _message()
    with mock.patch.object(ingest, "apply_event", side_effect=OSError("connection lost")):
        handle_message(FakePool(), message)  # type: ignore[arg-type]
    assert message.nacked and not message.acked


def test_nacks_invalid_payload_without_touching_the_database() -> None:
    message = FakeMessage(b'{"not": "an event"}')
    with mock.patch.object(ingest, "apply_event") as apply:
        handle_message(FakePool(), message)  # type: ignore[arg-type]
    apply.assert_not_called()
    assert message.nacked and not message.acked
