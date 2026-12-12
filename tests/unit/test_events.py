from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from runmortem.events import RunCompleted, canonical_json, compute_run_id
from tests import factories


def test_canonical_json_ignores_key_order() -> None:
    assert canonical_json({"b": 1, "a": 2}) == canonical_json({"a": 2, "b": 1}) == '{"a":2,"b":1}'


def test_same_run_gets_same_ids_regardless_of_when_it_is_published() -> None:
    first = factories.run_completed()
    later = first.model_copy(update={"occurred_at": datetime(2027, 1, 1, tzinfo=UTC)})
    rebuilt = RunCompleted.build(
        occurred_at=later.occurred_at,
        status=later.status,
        config=later.config,
        metrics=later.metrics,
        artifacts=later.artifacts,
    )
    assert rebuilt.run_id == first.run_id
    assert rebuilt.event_id == first.event_id


def test_any_content_change_gives_a_new_run_id() -> None:
    base = factories.run_completed().run_id
    assert factories.run_completed(max_concurrency=4).run_id != base
    assert factories.run_completed(results=b'{"ok": false}').run_id != base
    assert factories.run_completed(logs=b"CUDA out of memory\n").run_id != base


def test_event_id_differs_from_run_id() -> None:
    event = factories.run_completed()
    assert event.event_id != event.run_id


def test_tampered_run_id_is_rejected() -> None:
    event = factories.run_completed()
    data = event.model_dump(mode="json")
    data["run_id"] = "0" * 64
    with pytest.raises(ValidationError, match="run_id does not match"):
        RunCompleted.model_validate(data)


def test_unknown_fields_are_rejected() -> None:
    data = factories.run_completed().model_dump(mode="json")
    data["config"]["temperature"] = 0.7
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        RunCompleted.model_validate(data)


def test_naive_timestamps_are_rejected() -> None:
    data = factories.run_completed().model_dump(mode="json")
    data["occurred_at"] = "2026-12-13T10:00:00"
    with pytest.raises(ValidationError):
        RunCompleted.model_validate(data)


def test_message_round_trip_keeps_event_and_sets_routing_attributes() -> None:
    event = factories.run_completed()
    body, attributes = event.to_message()
    assert RunCompleted.from_message(body) == event
    assert attributes == {
        "event_type": "run.completed",
        "schema_version": "1",
        "event_id": event.event_id,
    }


def test_compute_run_id_is_a_pure_function_of_its_inputs() -> None:
    cfg = factories.config()
    assert compute_run_id(cfg, "a" * 64, "b" * 64) == compute_run_id(cfg, "a" * 64, "b" * 64)
