"""Read a finished run from disk and turn it into a `run.completed` event.

A run directory is what the bench runner leaves behind:

    run.json      manifest written by the runner: the run's place in the sweep plan (sweep_id,
                  repeat_index, attempt), status, finished_at, config, metrics
    results.json  raw output of the benchmark client, kept verbatim
    server.log    log of the inference server during the run

The raw files are hashed, not parsed here, so the event proves which exact artifacts it
describes.
"""

from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

from runmortem.events import Artifacts, RunCompleted, RunConfig, RunMetrics, sha256_hex

MANIFEST = "run.json"
RESULTS = "results.json"
SERVER_LOG = "server.log"


class RunManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The sweep runner owns these and persists the attempt counter before starting a cell.
    sweep_id: str
    repeat_index: int
    attempt: int
    status: Literal["succeeded", "failed"]
    finished_at: AwareDatetime
    error_message: str | None = None
    config: RunConfig
    metrics: RunMetrics


def _sha256_file(path: Path) -> str:
    # Benchmark artifacts are small (KBs to a few MB); reading at once keeps this obvious.
    return sha256_hex(path.read_bytes())


def load_event(run_dir: Path) -> RunCompleted:
    manifest = RunManifest.model_validate_json((run_dir / MANIFEST).read_text(encoding="utf-8"))
    results = run_dir / RESULTS
    return RunCompleted.build(
        sweep_id=manifest.sweep_id,
        repeat_index=manifest.repeat_index,
        attempt=manifest.attempt,
        occurred_at=manifest.finished_at,
        status=manifest.status,
        error_message=manifest.error_message,
        config=manifest.config,
        metrics=manifest.metrics,
        artifacts=Artifacts(
            results_sha256=_sha256_file(results),
            logs_sha256=_sha256_file(run_dir / SERVER_LOG),
            results_uri=results.resolve().as_uri(),
        ),
    )


def write_manifest(run_dir: Path, manifest: RunManifest) -> None:
    (run_dir / MANIFEST).write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
