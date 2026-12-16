import json
import shutil
from pathlib import Path

from runmortem.events import sha256_hex
from runmortem.run_dir import load_event

SAMPLE = Path(__file__).resolve().parents[2] / "examples" / "run-sample"


def test_load_event_hashes_raw_artifacts(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    shutil.copytree(SAMPLE, run_dir)

    event = load_event(run_dir)

    assert event.artifacts.results_sha256 == sha256_hex((run_dir / "results.json").read_bytes())
    assert event.artifacts.logs_sha256 == sha256_hex((run_dir / "server.log").read_bytes())
    assert event.artifacts.results_uri.startswith("file://")


def test_load_event_reads_the_plan_position(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    shutil.copytree(SAMPLE, run_dir)
    event = load_event(run_dir)
    assert (event.sweep_id, event.repeat_index, event.attempt) == ("example-sweep", 0, 1)


def test_same_upload_from_another_directory_has_the_same_ids(tmp_path: Path) -> None:
    """The file location is not part of identity; only the plan and the bytes are."""
    a, b = tmp_path / "a", tmp_path / "b"
    shutil.copytree(SAMPLE, a)
    shutil.copytree(SAMPLE, b)
    assert load_event(a).attempt_id == load_event(b).attempt_id
    assert load_event(a).run_id == load_event(b).run_id


def test_changed_log_is_a_new_attempt_of_the_same_run(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    shutil.copytree(SAMPLE, run_dir)
    before = load_event(run_dir)
    with (run_dir / "server.log").open("a", encoding="utf-8") as log:
        log.write("one more line\n")
    after = load_event(run_dir)
    assert after.attempt_id != before.attempt_id
    assert after.run_id == before.run_id


def test_sample_manifest_is_valid_json() -> None:
    json.loads((SAMPLE / "run.json").read_text(encoding="utf-8"))
