from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from runmortem.events import (
    RunCompleted,
    canonical_json,
    compute_attempt_id,
    compute_cell_key,
    compute_run_id,
)
from tests import factories


def test_canonical_json_ignores_key_order() -> None:
    assert canonical_json({"b": 1, "a": 2}) == canonical_json({"a": 2, "b": 1}) == '{"a":2,"b":1}'


def test_republishing_the_same_upload_keeps_every_id() -> None:
    """A re-upload, a publisher retry or a redelivery must be recognisable as a duplicate."""
    first = factories.run_completed()
    later = factories.run_completed(occurred_at=datetime(2027, 1, 1, tzinfo=UTC))
    assert (later.run_id, later.attempt_id, later.event_id) == (
        first.run_id,
        first.attempt_id,
        first.event_id,
    )


def test_re_execution_is_a_new_attempt_of_the_same_run() -> None:
    """A worker died and the cell ran again: new results, same planned run."""
    first = factories.run_completed(attempt=1, results=b'{"ttft": 120}')
    second = factories.run_completed(attempt=2, results=b'{"ttft": 131}')
    assert second.run_id == first.run_id
    assert second.cell_key == first.cell_key
    assert second.attempt_id != first.attempt_id
    assert second.event_id != first.event_id


def test_repeats_with_identical_artifacts_stay_separate_runs() -> None:
    """A deterministic mock server can produce byte-identical files for two repeats."""
    r0 = factories.run_completed(repeat_index=0)
    r1 = factories.run_completed(repeat_index=1)
    assert r0.run_id != r1.run_id
    assert r0.attempt_id != r1.attempt_id


def test_same_attempt_number_with_new_content_is_a_new_attempt() -> None:
    """A worker that lost its state re-runs without raising the counter."""
    a = factories.run_completed(attempt=1, logs=b"first\n")
    b = factories.run_completed(attempt=1, logs=b"second\n")
    assert a.run_id == b.run_id
    assert a.attempt_id != b.attempt_id


def test_config_change_is_another_cell_and_another_run() -> None:
    base = factories.run_completed()
    other = factories.run_completed(max_concurrency=4)
    assert other.cell_key != base.cell_key
    assert other.run_id != base.run_id


def test_another_sweep_is_another_run() -> None:
    assert factories.run_completed(sweep_id="s2").run_id != factories.run_completed().run_id


def test_ids_are_all_distinct() -> None:
    event = factories.run_completed()
    ids = {event.event_id, event.run_id, event.attempt_id, event.cell_key}
    assert len(ids) == 4


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("run_id", "run_id does not match"),
        ("attempt_id", "attempt_id does not match"),
        ("event_id", "event_id does not match"),
        ("cell_key", "cell_key does not match"),
    ],
)
def test_tampered_ids_are_rejected(field: str, message: str) -> None:
    data = factories.run_completed().model_dump(mode="json")
    data[field] = "0" * 64
    with pytest.raises(ValidationError, match=message):
        RunCompleted.model_validate(data)


def test_tampered_plan_position_is_rejected() -> None:
    """Changing repeat_index or attempt without recomputing the ids must not pass."""
    for field, value in (("repeat_index", 3), ("attempt", 2), ("sweep_id", "other")):
        data = factories.run_completed().model_dump(mode="json")
        data[field] = value
        with pytest.raises(ValidationError, match="does not match"):
            RunCompleted.model_validate(data)


@pytest.mark.parametrize(
    ("field", "value"),
    [("attempt", 0), ("repeat_index", -1), ("sweep_id", ""), ("sweep_id", "has space")],
)
def test_invalid_plan_position_is_rejected(field: str, value: object) -> None:
    data = factories.run_completed().model_dump(mode="json")
    data[field] = value
    with pytest.raises(ValidationError):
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


def test_id_functions_are_pure() -> None:
    cfg = factories.config()
    assert compute_cell_key(cfg) == compute_cell_key(factories.config())
    run_id = compute_run_id("s", compute_cell_key(cfg), 0)
    assert run_id == compute_run_id("s", compute_cell_key(cfg), 0)
    assert compute_attempt_id(run_id, 1, "a" * 64, "b" * 64) == compute_attempt_id(
        run_id, 1, "a" * 64, "b" * 64
    )


def test_run_id_parts_cannot_run_together() -> None:
    """("ab", key, 1) and ("a", key, 1) with "b" shifted elsewhere must not collide."""
    key = "c" * 64
    assert compute_run_id("ab", key, 1) != compute_run_id("a", "b" + key, 1)
