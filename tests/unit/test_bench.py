import json
import shlex
import sys
from pathlib import Path

import pytest

from runmortem import bench
from runmortem.events import RunConfig, compute_cell_key, compute_run_id
from runmortem.run_dir import load_event
from tests import factories

FAKES = Path(__file__).resolve().parents[1] / "fakes"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "guidellm-0.9.0-report.json"
FAKE_GUIDELLM = f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKES / 'fake_guidellm.py'))}"
TARGET = bench.Target(
    url="http://127.0.0.1:8000",
    model="mock-model",
    backend="mock",
    backend_version="0.9.0",
    hardware="cpu",
)


def _cell(**overrides: object) -> RunConfig:
    return factories.config(backend="mock", model="mock-model", **overrides)


def test_parse_report_reads_guidellm_0_9_output() -> None:
    metrics = bench.parse_report(json.loads(FIXTURE.read_text(encoding="utf-8")))
    assert metrics.requests_completed == 5
    assert metrics.requests_failed == 0
    assert metrics.ttft_ms_p50 == pytest.approx(53.74, abs=0.01)
    assert metrics.ttft_ms_p95 == pytest.approx(95.34, abs=0.01)
    # Seconds in the report, milliseconds in RunMetrics.
    assert metrics.request_latency_ms_p50 == pytest.approx(208.9, abs=0.1)
    assert metrics.output_tokens_per_s == pytest.approx(120.2, abs=0.1)


def test_parse_report_gives_none_when_nothing_succeeded() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    metrics_in = data["benchmarks"][0]["metrics"]
    metrics_in["request_totals"] = {"successful": 0, "errored": 5, "incomplete": 0, "total": 5}
    for name in ("time_to_first_token_ms", "inter_token_latency_ms", "request_latency"):
        metrics_in[name]["successful"]["count"] = 0
    metrics_in["output_tokens_per_second"]["successful"]["count"] = 0

    metrics = bench.parse_report(data)
    assert (metrics.requests_completed, metrics.requests_failed) == (0, 5)
    assert metrics.ttft_ms_p50 is None
    assert metrics.output_tokens_per_s is None


def test_attempt_counter_survives_a_restart(tmp_path: Path) -> None:
    """The runner died mid-cell; the resumed sweep must not reuse the attempt number."""
    path = tmp_path / "state.json"
    assert bench.SweepState(path).next_attempt("run-a") == 1
    resumed = bench.SweepState(path)
    assert resumed.next_attempt("run-a") == 2
    assert resumed.next_attempt("run-b") == 1


def test_prompts_are_deterministic_and_ask_for_fixed_output(tmp_path: Path) -> None:
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    bench.write_prompts(a, count=3, prompt_words=7, output_tokens=16)
    bench.write_prompts(b, count=3, prompt_words=7, output_tokens=16)
    assert a.read_bytes() == b.read_bytes()
    rows = [json.loads(line) for line in a.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3
    assert all(len(r["prompt"].split()) == 7 and r["output_tokens_count"] == 16 for r in rows)


def test_command_maps_the_cell_to_guidellm_flags(tmp_path: Path) -> None:
    cmd = bench.guidellm_command(
        "uvx --from guidellm==0.9.0 guidellm",
        target=TARGET,
        config=_cell(max_concurrency=4, max_requests=20),
        prompts=tmp_path / "p.jsonl",
        results=tmp_path / "r.json",
    )
    assert cmd[:4] == ["uvx", "--from", "guidellm==0.9.0", "guidellm"]
    assert "kind=concurrent,streams=4" in cmd
    assert "kind=max_requests,count=20" in cmd
    assert f"kind=openai_http,target={TARGET.url},model=mock-model" in cmd


def test_successful_cell_writes_a_run_directory_the_publisher_accepts(tmp_path: Path) -> None:
    server_log = tmp_path / "server.log"
    server_log.write_text("before the run\n", encoding="utf-8")
    state = bench.SweepState(tmp_path / "state.json")

    run_dir = bench.run_cell(
        out_dir=tmp_path / "sweep",
        sweep_id="sweep-1",
        repeat_index=0,
        target=TARGET,
        config=_cell(),
        state=state,
        guidellm=FAKE_GUIDELLM,
        server_log=server_log,
    )

    event = load_event(run_dir)
    assert event.status == "succeeded"
    assert event.attempt == 1
    assert event.metrics.requests_completed == 5
    assert event.run_id == compute_run_id("sweep-1", compute_cell_key(_cell()), 0)
    # Only what the server wrote during the run belongs to the run.
    assert (run_dir / "server.log").read_text(encoding="utf-8") == ""


def test_failed_cell_is_still_a_run_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_GUIDELLM_EXIT", "2")
    run_dir = bench.run_cell(
        out_dir=tmp_path / "sweep",
        sweep_id="sweep-1",
        repeat_index=0,
        target=TARGET,
        config=_cell(),
        state=bench.SweepState(tmp_path / "state.json"),
        guidellm=FAKE_GUIDELLM,
    )
    event = load_event(run_dir)
    assert event.status == "failed"
    assert event.error_message is not None
    assert "exited with 2" in event.error_message
    assert "connection refused" in event.error_message


def test_resumed_sweep_makes_new_attempts_of_the_same_runs(tmp_path: Path) -> None:
    def sweep() -> list[Path]:
        return bench.run_sweep(
            out_root=tmp_path,
            sweep_id="sweep-1",
            target=TARGET,
            cells=[_cell(max_concurrency=1), _cell(max_concurrency=2)],
            repeats=2,
            guidellm=FAKE_GUIDELLM,
        )

    first = [load_event(d) for d in sweep()]
    second = [load_event(d) for d in sweep()]

    assert len({e.run_id for e in first}) == 4  # 2 cells x 2 repeats
    assert [e.run_id for e in second] == [e.run_id for e in first]
    assert {e.attempt for e in second} == {2}
    assert {e.attempt_id for e in first}.isdisjoint(e.attempt_id for e in second)


def test_run_sweep_reports_each_run_as_it_finishes(tmp_path: Path) -> None:
    seen: list[Path] = []
    dirs = bench.run_sweep(
        out_root=tmp_path,
        sweep_id="s",
        target=TARGET,
        cells=[_cell()],
        repeats=2,
        guidellm=FAKE_GUIDELLM,
        on_run=seen.append,
    )
    assert seen == dirs
