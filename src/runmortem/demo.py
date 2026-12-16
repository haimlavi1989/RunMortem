"""`runmortem demo`: the week 1 definition of done as one command.

Starts the local services, applies migrations, starts a model server and an ingest worker,
runs a short sweep, and waits until every run is a row in Postgres, then prints the rows.
By default the model server is GuideLLM's mock server, so no model download is needed;
`--ollama MODEL` benchmarks a real small model on CPU instead.
"""

import json
import subprocess
import threading
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

import psycopg

from runmortem import bench, db, pubsub, worker
from runmortem.run_dir import load_event
from runmortem.settings import Settings

MOCK_PORT = 8011
OLLAMA_URL = "http://127.0.0.1:11434"


def _compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], check=True)  # noqa: S603, S607 - fixed argv


def _wait_http(url: str, proc: subprocess.Popen[bytes] | None, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            with urllib.request.urlopen(url, timeout=2):  # noqa: S310 - local URL we built
                return
        except OSError:
            if (proc is not None and proc.poll() is not None) or time.monotonic() > deadline:
                raise RuntimeError(f"{url} did not come up") from None
            time.sleep(0.5)


@contextmanager
def _background(command: list[str], log: IO[str]) -> Iterator[subprocess.Popen[bytes]]:
    proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)  # noqa: S603
    try:
        yield proc
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@contextmanager
def _worker_thread(settings: Settings) -> Iterator[None]:
    stop = threading.Event()
    thread = threading.Thread(target=worker.run, args=(settings, stop), daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=40)


def _wait_for_rows(settings: Settings, sweep_id: str, expected: int, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        while True:
            row = conn.execute(
                "SELECT count(*) FROM canonical_runs WHERE sweep_id = %s", (sweep_id,)
            ).fetchone()
            if row is not None and row[0] >= expected:
                return
            if time.monotonic() > deadline:
                raise RuntimeError(f"only {row[0] if row else 0} of {expected} runs were stored")
            time.sleep(0.5)


def _print_rows(settings: Settings, sweep_id: str) -> None:
    query = """
        SELECT left(c.run_id, 12), c.attempt, c.status, c.model,
               (c.config ->> 'max_concurrency')::int, m.requests_completed, m.requests_failed,
               round(m.ttft_ms_p50::numeric, 1), round(m.itl_ms_p50::numeric, 1),
               round(m.output_tokens_per_s::numeric, 1)
        FROM canonical_runs c JOIN run_metrics m USING (attempt_id)
        WHERE c.sweep_id = %s
        ORDER BY 5
    """
    header = ("run", "attempt", "status", "model", "conc", "ok", "failed", "ttft_p50_ms",
              "itl_p50_ms", "out_tok_s")  # fmt: skip
    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(query, (sweep_id,)).fetchall()
    table = [header, *[tuple("" if v is None else str(v) for v in r) for r in rows]]
    widths = [max(len(r[i]) for r in table) for i in range(len(header))]
    for r in table:
        print("  ".join(v.ljust(w) for v, w in zip(r, widths, strict=True)))


def _ollama_version() -> str:
    with urllib.request.urlopen(f"{OLLAMA_URL}/api/version", timeout=5) as resp:  # noqa: S310
        return str(json.load(resp)["version"])


def run_demo(settings: Settings, *, out_root: Path, ollama_model: str | None) -> None:
    sweep_id = datetime.now(UTC).strftime("demo-%Y%m%d-%H%M%S")
    sweep_dir = out_root / sweep_id
    sweep_dir.mkdir(parents=True)
    server_log_path = sweep_dir / "server-all.log"

    print("starting Postgres and the Pub/Sub emulator")
    _compose("up", "-d", "--wait", "postgres", "pubsub")
    db.migrate(settings.database_url)
    pubsub.ensure_topology(settings)

    if ollama_model is None:
        print("starting GuideLLM's mock server (the first run downloads GuideLLM)")
        command = [
            *settings.guidellm_command.split(),
            "mock-server",
            "--host=127.0.0.1",
            f"--port={MOCK_PORT}",
            "--model=mock-model",
            "--ttft-ms=60",
            "--itl-ms=12",
            "--output-tokens=16",
        ]
        target = bench.Target(
            url=f"http://127.0.0.1:{MOCK_PORT}",
            model="mock-model",
            backend="mock",
            backend_version="guidellm-0.9.0",
            hardware="cpu",
        )
        health = f"{target.url}/health"
    else:
        print(f"starting Ollama and pulling {ollama_model} (the first run downloads it)")
        _compose("--profile", "ollama", "up", "-d", "--wait", "ollama")
        _compose("exec", "ollama", "ollama", "pull", ollama_model)
        # Follow the container's log into a file, so each run gets its own slice.
        command = ["docker", "compose", "logs", "--follow", "--no-color", "--since=1s", "ollama"]
        target = bench.Target(
            url=OLLAMA_URL,
            model=ollama_model,
            backend="ollama",
            backend_version=_ollama_version(),
            hardware="cpu",
        )
        health = f"{OLLAMA_URL}/api/version"

    with (
        server_log_path.open("w", encoding="utf-8") as server_log,
        _background(command, server_log) as server,
        _worker_thread(settings),
    ):
        _wait_http(health, server if ollama_model is None else None, timeout_s=180)
        cells = bench.plan_cells(
            target, concurrencies=[1, 2], prompt_tokens=32, output_tokens=16, max_requests=5
        )
        print(f"running sweep {sweep_id}: {len(cells)} cells, 5 requests each")

        def publish(run_dir: Path) -> None:
            event = load_event(run_dir)
            pubsub.publish_run_completed(settings, event)
            print(f"  {run_dir.name}: {event.status}, published")

        bench.run_sweep(
            out_root=out_root,
            sweep_id=sweep_id,
            target=target,
            cells=cells,
            repeats=1,
            guidellm=settings.guidellm_command,
            server_log=server_log_path,
            timeout_s=settings.bench_timeout_s,
            on_run=publish,
        )
        _wait_for_rows(settings, sweep_id, expected=len(cells), timeout_s=60)

    print(f"\nstored in Postgres (canonical_runs, sweep {sweep_id}):")
    _print_rows(settings, sweep_id)
