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


def test_same_run_in_another_directory_has_the_same_run_id(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    shutil.copytree(SAMPLE, a)
    shutil.copytree(SAMPLE, b)
    assert load_event(a).run_id == load_event(b).run_id


def test_changed_log_changes_run_id(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    shutil.copytree(SAMPLE, run_dir)
    before = load_event(run_dir).run_id
    with (run_dir / "server.log").open("a", encoding="utf-8") as log:
        log.write("one more line\n")
    assert load_event(run_dir).run_id != before


def test_sample_manifest_is_valid_json() -> None:
    json.loads((SAMPLE / "run.json").read_text(encoding="utf-8"))
