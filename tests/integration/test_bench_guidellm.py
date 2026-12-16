"""The bench runner against real GuideLLM and its mock server, no model needed.

Needs network on first use (uvx fetches the pinned GuideLLM). The mock server's request
latency is fixed, so the numbers are checked loosely; this test is about the wiring.
"""

import socket
import subprocess
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from runmortem import bench
from runmortem.run_dir import load_event
from runmortem.settings import Settings

pytestmark = pytest.mark.integration


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def mock_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, Path]]:
    port = _free_port()
    log_path = tmp_path_factory.mktemp("mock") / "server.log"
    command = [
        *Settings().guidellm_command.split(),
        "mock-server",
        "--host=127.0.0.1",
        f"--port={port}",
        "--model=mock-model",
        "--ttft-ms=40",
        "--itl-ms=5",
        "--output-tokens=16",
    ]
    with log_path.open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)  # noqa: S603
        url = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + 120  # first use downloads GuideLLM
            while True:
                try:
                    with urllib.request.urlopen(f"{url}/health", timeout=2):  # noqa: S310
                        break
                except OSError:
                    if proc.poll() is not None or time.monotonic() > deadline:
                        raise AssertionError("mock server did not start") from None
                    time.sleep(0.5)
            yield url, log_path
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def test_short_sweep_against_the_mock_server(mock_server: tuple[str, Path], tmp_path: Path) -> None:
    url, log_path = mock_server
    target = bench.Target(
        url=url, model="mock-model", backend="mock", backend_version="0.9.0", hardware="cpu"
    )
    cells = bench.plan_cells(
        target, concurrencies=[1, 2], prompt_tokens=8, output_tokens=16, max_requests=3
    )

    run_dirs = bench.run_sweep(
        out_root=tmp_path,
        sweep_id="it-sweep",
        target=target,
        cells=cells,
        repeats=1,
        guidellm=Settings().guidellm_command,
        server_log=log_path,
        timeout_s=300,
    )

    events = [load_event(d) for d in run_dirs]
    assert [e.status for e in events] == ["succeeded", "succeeded"]
    for event, run_dir in zip(events, run_dirs, strict=True):
        assert event.metrics.requests_completed == 3
        assert event.metrics.ttft_ms_p50 is not None
        assert event.metrics.ttft_ms_p50 >= 40
        assert b"/v1/chat/completions" in (run_dir / "server.log").read_bytes()


def test_unreachable_server_gives_a_failed_run(tmp_path: Path) -> None:
    target = bench.Target(
        url=f"http://127.0.0.1:{_free_port()}",
        model="mock-model",
        backend="mock",
        backend_version="0.9.0",
        hardware="cpu",
    )
    (run_dir,) = bench.run_sweep(
        out_root=tmp_path,
        sweep_id="it-down",
        target=target,
        cells=bench.plan_cells(
            target, concurrencies=[1], prompt_tokens=8, output_tokens=16, max_requests=2
        ),
        repeats=1,
        guidellm=Settings().guidellm_command,
        timeout_s=300,
    )
    event = load_event(run_dir)
    assert event.status == "failed"
    assert event.error_message
