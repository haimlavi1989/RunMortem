"""The `run.completed` event (schema v1) and its ids.

Two ids answer two questions (docs/design.md section 4, ADR 0002):

- `run_id`: which planned run is this? From the sweep plan, so a re-executed cell keeps it.
- `attempt_id`: have I stored this upload already? From the run and its artifacts, so a
  re-upload, a publisher retry or a broker redelivery keeps it.
"""

import hashlib
import json
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION: Literal[1] = 1
RUN_COMPLETED: Literal["run.completed"] = "run.completed"

Sha256Hex = Field(pattern=r"^[0-9a-f]{64}$")
SweepId = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def canonical_json(value: Any) -> str:
    """Serialize deterministically: sorted keys, no whitespace, UTF-8 kept as is.

    Two dicts with the same content always produce the same string, whatever their key order,
    which is what makes the hash of a config stable.
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _Strict(BaseModel):
    # Unknown fields are a contract violation, not something to silently drop.
    model_config = ConfigDict(extra="forbid", frozen=True)


class RunConfig(_Strict):
    """What was benchmarked and how. Anything that can change the numbers belongs here."""

    model: str
    backend: Literal["ollama", "vllm", "mock"]
    backend_version: str
    hardware: str = Field(description="e.g. 'cpu', '1x T4', '2x T4'")
    max_concurrency: int = Field(ge=1)
    prompt_tokens: int = Field(ge=1)
    output_tokens: int = Field(ge=1)
    max_requests: int = Field(ge=1)


class RunMetrics(_Strict):
    """Normalized results. Fields are optional because a failed run may have produced none."""

    requests_completed: int = Field(ge=0)
    requests_failed: int = Field(ge=0)
    ttft_ms_p50: float | None = None
    ttft_ms_p95: float | None = None
    itl_ms_p50: float | None = None
    itl_ms_p95: float | None = None
    request_latency_ms_p50: float | None = None
    request_latency_ms_p95: float | None = None
    output_tokens_per_s: float | None = None


class Artifacts(_Strict):
    results_sha256: str = Sha256Hex
    logs_sha256: str = Sha256Hex
    results_uri: str


def compute_cell_key(config: RunConfig) -> str:
    """The cell of a sweep: everything that was benchmarked and how."""
    return sha256_hex(canonical_json(config.model_dump(mode="json")).encode("utf-8"))


def compute_run_id(sweep_id: str, cell_key: str, repeat_index: int) -> str:
    """Which planned run this is: the same for every attempt at it.

    Hashing a JSON array keeps the parts unambiguous whatever characters they hold.
    """
    return sha256_hex(canonical_json([sweep_id, cell_key, repeat_index]).encode("utf-8"))


def compute_attempt_id(run_id: str, attempt: int, results_sha256: str, logs_sha256: str) -> str:
    """One stored upload of one attempt.

    Deliberately excludes timestamps and anything about publishing, so re-uploading the same
    files gives the same id. `run_id` is included so two repeats whose artifacts happen to be
    byte-identical (a deterministic mock server) stay two attempts of two runs, not one.
    """
    payload = canonical_json([run_id, attempt, results_sha256, logs_sha256])
    return sha256_hex(payload.encode("utf-8"))


def compute_event_id(event_type: str, attempt_id: str) -> str:
    return sha256_hex(f"{event_type}:{attempt_id}".encode())


class RunCompleted(_Strict):
    schema_version: Literal[1] = 1
    event_type: Literal["run.completed"] = "run.completed"
    event_id: str = Sha256Hex
    run_id: str = Sha256Hex
    attempt_id: str = Sha256Hex
    sweep_id: str = SweepId
    cell_key: str = Sha256Hex
    repeat_index: int = Field(ge=0)
    attempt: int = Field(ge=1)
    occurred_at: AwareDatetime
    status: Literal["succeeded", "failed"]
    error_message: str | None = None
    config: RunConfig
    metrics: RunMetrics
    artifacts: Artifacts

    @classmethod
    def build(
        cls,
        *,
        sweep_id: str,
        repeat_index: int,
        attempt: int,
        occurred_at: datetime,
        status: Literal["succeeded", "failed"],
        config: RunConfig,
        metrics: RunMetrics,
        artifacts: Artifacts,
        error_message: str | None = None,
    ) -> Self:
        cell_key = compute_cell_key(config)
        run_id = compute_run_id(sweep_id, cell_key, repeat_index)
        attempt_id = compute_attempt_id(
            run_id, attempt, artifacts.results_sha256, artifacts.logs_sha256
        )
        return cls(
            event_id=compute_event_id(RUN_COMPLETED, attempt_id),
            run_id=run_id,
            attempt_id=attempt_id,
            sweep_id=sweep_id,
            cell_key=cell_key,
            repeat_index=repeat_index,
            attempt=attempt,
            occurred_at=occurred_at,
            status=status,
            error_message=error_message,
            config=config,
            metrics=metrics,
            artifacts=artifacts,
        )

    @model_validator(mode="after")
    def _ids_match_content(self) -> Self:
        # A consumer must not trust ids it cannot reproduce: a wrong id would either merge two
        # different runs or split one run in two.
        if self.cell_key != compute_cell_key(self.config):
            raise ValueError("cell_key does not match config")
        if self.run_id != compute_run_id(self.sweep_id, self.cell_key, self.repeat_index):
            raise ValueError("run_id does not match sweep_id, cell_key and repeat_index")
        expected_attempt = compute_attempt_id(
            self.run_id, self.attempt, self.artifacts.results_sha256, self.artifacts.logs_sha256
        )
        if self.attempt_id != expected_attempt:
            raise ValueError("attempt_id does not match run, attempt and artifact digests")
        if self.event_id != compute_event_id(self.event_type, self.attempt_id):
            raise ValueError("event_id does not match event_type and attempt_id")
        return self

    def to_message(self) -> tuple[bytes, dict[str, str]]:
        """Body and attributes for Pub/Sub. Routing data goes in attributes (see ADR 0006)."""
        body = self.model_dump_json().encode("utf-8")
        attributes = {
            "event_type": self.event_type,
            "schema_version": str(self.schema_version),
            "event_id": self.event_id,
        }
        return body, attributes

    @classmethod
    def from_message(cls, data: bytes) -> Self:
        return cls.model_validate_json(data)
