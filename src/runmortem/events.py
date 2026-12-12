"""The `run.completed` event (schema v1) and its content-derived ids.

See docs/design.md section 4 and docs/adr/0002-content-hash-ids-and-idempotent-consumer.md.
"""

import hashlib
import json
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION: Literal[1] = 1
RUN_COMPLETED: Literal["run.completed"] = "run.completed"

Sha256Hex = Field(pattern=r"^[0-9a-f]{64}$")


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
    backend: Literal["ollama", "vllm"]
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


def compute_run_id(config: RunConfig, results_sha256: str, logs_sha256: str) -> str:
    """Identity of a run: what was run plus what it produced.

    Deliberately excludes timestamps and anything about publishing, so the same run gets the
    same id no matter when or how many times it is published. The two digests are fixed-length
    hex, so plain concatenation after the JSON cannot be ambiguous.
    """
    payload = canonical_json(config.model_dump(mode="json")) + results_sha256 + logs_sha256
    return sha256_hex(payload.encode("utf-8"))


def compute_event_id(event_type: str, run_id: str) -> str:
    return sha256_hex(f"{event_type}:{run_id}".encode())


class RunCompleted(_Strict):
    schema_version: Literal[1] = 1
    event_type: Literal["run.completed"] = "run.completed"
    event_id: str = Sha256Hex
    run_id: str = Sha256Hex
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
        occurred_at: datetime,
        status: Literal["succeeded", "failed"],
        config: RunConfig,
        metrics: RunMetrics,
        artifacts: Artifacts,
        error_message: str | None = None,
    ) -> Self:
        run_id = compute_run_id(config, artifacts.results_sha256, artifacts.logs_sha256)
        return cls(
            event_id=compute_event_id(RUN_COMPLETED, run_id),
            run_id=run_id,
            occurred_at=occurred_at,
            status=status,
            error_message=error_message,
            config=config,
            metrics=metrics,
            artifacts=artifacts,
        )

    @model_validator(mode="after")
    def _ids_match_content(self) -> Self:
        # A consumer must not trust ids it cannot reproduce: a wrong run_id would either
        # merge two different runs or split one run in two.
        expected_run = compute_run_id(
            self.config, self.artifacts.results_sha256, self.artifacts.logs_sha256
        )
        if self.run_id != expected_run:
            raise ValueError("run_id does not match config and artifact digests")
        if self.event_id != compute_event_id(self.event_type, self.run_id):
            raise ValueError("event_id does not match event_type and run_id")
        return self

    def to_message(self) -> tuple[bytes, dict[str, str]]:
        """Body and attributes for Pub/Sub. Routing data goes in attributes (see ADR 0005)."""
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
