"""Builders for valid test objects, so each test states only what it cares about."""

from datetime import UTC, datetime
from typing import Any

from runmortem.events import Artifacts, RunCompleted, RunConfig, RunMetrics, sha256_hex

FINISHED_AT = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)


def config(**overrides: Any) -> RunConfig:
    values: dict[str, Any] = {
        "model": "qwen2.5:0.5b",
        "backend": "ollama",
        "backend_version": "0.0.0-test",
        "hardware": "cpu",
        "max_concurrency": 1,
        "prompt_tokens": 128,
        "output_tokens": 64,
        "max_requests": 10,
    }
    values.update(overrides)
    return RunConfig(**values)


def metrics(**overrides: Any) -> RunMetrics:
    values: dict[str, Any] = {
        "requests_completed": 10,
        "requests_failed": 0,
        "ttft_ms_p50": 120.0,
        "ttft_ms_p95": 180.0,
        "output_tokens_per_s": 42.5,
    }
    values.update(overrides)
    return RunMetrics(**values)


def run_completed(
    *,
    sweep_id: str = "sweep-1",
    repeat_index: int = 0,
    attempt: int = 1,
    occurred_at: datetime = FINISHED_AT,
    results: bytes = b'{"ok": true}',
    logs: bytes = b"server started\n",
    **cfg: Any,
) -> RunCompleted:
    return RunCompleted.build(
        sweep_id=sweep_id,
        repeat_index=repeat_index,
        attempt=attempt,
        occurred_at=occurred_at,
        status="succeeded",
        config=config(**cfg),
        metrics=metrics(),
        artifacts=Artifacts(
            results_sha256=sha256_hex(results),
            logs_sha256=sha256_hex(logs),
            results_uri="file:///tmp/results.json",
        ),
    )
