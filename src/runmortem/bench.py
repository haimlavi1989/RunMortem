"""The bench runner: run a sweep with GuideLLM and leave one run directory per attempt.

A sweep is a list of cells (configs) times a number of repeats. For each planned run the
runner takes the next attempt number, persists it, runs GuideLLM against an
OpenAI-compatible server, and writes the run directory that `run_dir.load_event` reads.
Publishing is the caller's choice, so a run directory can also be re-uploaded later.

GuideLLM runs as a separate process (by default through `uvx`, pinned), so its large
dependency tree stays out of this project's lock file.
"""

import json
import os
import shlex
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from runmortem.events import RunConfig, RunMetrics, compute_cell_key, compute_run_id
from runmortem.run_dir import RESULTS, SERVER_LOG, RunManifest, write_manifest

PROMPTS = "prompts.jsonl"
CLIENT_LOG = "guidellm.log"
STATE = "sweep-state.json"
ERROR_TAIL_CHARS = 2000

# A fixed, plain vocabulary keeps prompts deterministic and free of any real data.
_WORDS = [
    "benchmark",
    "latency",
    "token",
    "server",
    "request",
    "model",
    "cache",
    "batch",
    "memory",
    "queue",
    "stream",
    "throughput",
    "window",
    "prompt",
    "result",
    "config",
    "sweep",
    "worker",
    "metric",
    "baseline",
]


@dataclass(frozen=True)
class Target:
    """The server under test and what it is."""

    url: str
    model: str
    backend: Literal["ollama", "vllm", "mock"]
    backend_version: str
    hardware: str


class SweepState:
    """Attempt counters per planned run, persisted before a cell starts (ADR 0002).

    If the runner dies mid-cell and the sweep is resumed, the cell gets a higher attempt
    number, so the new upload is a new attempt of the same run and never a second run.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._attempts: dict[str, int] = (
            json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        )

    def next_attempt(self, run_id: str) -> int:
        attempt = self._attempts.get(run_id, 0) + 1
        self._attempts[run_id] = attempt
        self._save()
        return attempt

    def _save(self) -> None:
        # Write, flush to disk, then rename: a crash leaves the old file or the new one.
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(self._attempts, f, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.path)


def write_prompts(path: Path, *, count: int, prompt_words: int, output_tokens: int) -> None:
    """Deterministic prompts. Length is in words; the measured token counts are in results.

    `output_tokens_count` makes GuideLLM send `max_completion_tokens` with `ignore_eos`, so
    every request asks for the same number of output tokens.
    """
    with path.open("w", encoding="utf-8") as f:
        for i in range(count):
            words = [_WORDS[(i + j) % len(_WORDS)] for j in range(prompt_words)]
            row = {"prompt": " ".join(words), "output_tokens_count": output_tokens}
            f.write(json.dumps(row) + "\n")


def guidellm_command(
    base: str, *, target: Target, config: RunConfig, prompts: Path, results: Path
) -> list[str]:
    return [
        *shlex.split(base),
        "run",
        "--backend",
        f"kind=openai_http,target={target.url},model={target.model}",
        "--profile",
        f"kind=concurrent,streams={config.max_concurrency}",
        "--constraint",
        f"kind=max_requests,count={config.max_requests}",
        "--data",
        f"kind=json_file,path={prompts}",
        "--output",
        f"kind=json,path={results}",
        "--disable-console-interactive",
    ]


def _percentile(metric: dict[str, Any], name: str, scale: float = 1.0) -> float | None:
    dist = metric["successful"]
    if not dist or dist.get("count", 0) == 0:
        return None
    return float(dist["percentiles"][name]) * scale


def parse_report(data: dict[str, Any]) -> RunMetrics:
    """Normalize a GuideLLM 0.9 JSON report (one benchmark) into RunMetrics."""
    m = data["benchmarks"][0]["metrics"]
    totals = m["request_totals"]
    throughput = m["output_tokens_per_second"]["successful"]
    return RunMetrics(
        requests_completed=int(totals["successful"]),
        requests_failed=int(totals["errored"]) + int(totals["incomplete"]),
        ttft_ms_p50=_percentile(m["time_to_first_token_ms"], "p50"),
        ttft_ms_p95=_percentile(m["time_to_first_token_ms"], "p95"),
        itl_ms_p50=_percentile(m["inter_token_latency_ms"], "p50"),
        itl_ms_p95=_percentile(m["inter_token_latency_ms"], "p95"),
        # GuideLLM reports request latency in seconds.
        request_latency_ms_p50=_percentile(m["request_latency"], "p50", 1000.0),
        request_latency_ms_p95=_percentile(m["request_latency"], "p95", 1000.0),
        output_tokens_per_s=float(throughput["mean"]) if throughput.get("count") else None,
    )


class ServerLog:
    """The part of a growing server log file written during one run."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.start = path.stat().st_size if path and path.exists() else 0

    def slice(self) -> bytes:
        if self.path is None or not self.path.exists():
            return b""
        with self.path.open("rb") as f:
            f.seek(self.start)
            return f.read()


def run_cell(
    *,
    out_dir: Path,
    sweep_id: str,
    repeat_index: int,
    target: Target,
    config: RunConfig,
    state: SweepState,
    guidellm: str,
    server_log: Path | None = None,
    timeout_s: float = 1800,
) -> Path:
    """Run one attempt of one planned run and return its run directory."""
    run_id = compute_run_id(sweep_id, compute_cell_key(config), repeat_index)
    attempt = state.next_attempt(run_id)
    run_dir = out_dir / f"{run_id[:12]}-r{repeat_index}-a{attempt}"
    run_dir.mkdir(parents=True)

    prompts = run_dir / PROMPTS
    write_prompts(
        prompts,
        count=config.max_requests,
        prompt_words=config.prompt_tokens,
        output_tokens=config.output_tokens,
    )
    results = run_dir / RESULTS
    command = guidellm_command(
        guidellm, target=target, config=config, prompts=prompts, results=results
    )
    log = ServerLog(server_log)

    status: Literal["succeeded", "failed"] = "failed"
    error: str | None = None
    metrics = RunMetrics(requests_completed=0, requests_failed=0)
    with (run_dir / CLIENT_LOG).open("w", encoding="utf-8") as client_log:
        try:
            proc = subprocess.run(  # noqa: S603 - argv list, no shell; base is operator config
                command, stdout=client_log, stderr=subprocess.STDOUT, timeout=timeout_s, check=False
            )
            exit_code: int | None = proc.returncode
        except subprocess.TimeoutExpired:
            exit_code = None
            error = f"guidellm timed out after {timeout_s:.0f} s"

    if exit_code == 0 and results.exists():
        metrics = parse_report(json.loads(results.read_text(encoding="utf-8")))
        if metrics.requests_completed > 0:
            status = "succeeded"
        else:
            error = "no request succeeded"
    elif error is None:
        tail = (run_dir / CLIENT_LOG).read_text(encoding="utf-8", errors="replace")
        error = f"guidellm exited with {exit_code}: {tail[-ERROR_TAIL_CHARS:]}"

    if not results.exists():
        # The event hashes results.json, so a failed run still needs the file.
        results.write_text("{}\n", encoding="utf-8")
    (run_dir / SERVER_LOG).write_bytes(log.slice())

    write_manifest(
        run_dir,
        RunManifest(
            sweep_id=sweep_id,
            repeat_index=repeat_index,
            attempt=attempt,
            status=status,
            finished_at=datetime.now(UTC),
            error_message=error,
            config=config,
            metrics=metrics,
        ),
    )
    return run_dir


def plan_cells(
    target: Target,
    *,
    concurrencies: Sequence[int],
    prompt_tokens: int,
    output_tokens: int,
    max_requests: int,
) -> list[RunConfig]:
    return [
        RunConfig(
            model=target.model,
            backend=target.backend,
            backend_version=target.backend_version,
            hardware=target.hardware,
            max_concurrency=c,
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            max_requests=max_requests,
        )
        for c in concurrencies
    ]


def run_sweep(
    *,
    out_root: Path,
    sweep_id: str,
    target: Target,
    cells: Sequence[RunConfig],
    repeats: int,
    guidellm: str,
    server_log: Path | None = None,
    timeout_s: float = 1800,
    on_run: Callable[[Path], None] | None = None,
) -> list[Path]:
    """Run every planned run once. `on_run` sees each run directory as soon as it exists,
    so results can be published while the rest of the sweep is still running."""
    out_dir = out_root / sweep_id
    out_dir.mkdir(parents=True, exist_ok=True)
    state = SweepState(out_dir / STATE)
    run_dirs: list[Path] = []
    for cfg in cells:
        for r in range(repeats):
            run_dir = run_cell(
                out_dir=out_dir,
                sweep_id=sweep_id,
                repeat_index=r,
                target=target,
                config=cfg,
                state=state,
                guidellm=guidellm,
                server_log=server_log,
                timeout_s=timeout_s,
            )
            run_dirs.append(run_dir)
            if on_run is not None:
                on_run(run_dir)
    return run_dirs
