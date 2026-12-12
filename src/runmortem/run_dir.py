"""Read a finished run from disk and turn it into a `run.completed` event.

A run directory is what the bench runner leaves behind:

    run.json      manifest written by the runner: status, finished_at, config, metrics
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
