# Examples

`run-sample/` is a hand-written run directory with the layout the bench runner produces
(see `src/runmortem/run_dir.py`). It lets you try the pipeline without running a model:

```bash
docker compose up -d --wait
uv run runmortem setup
uv run runmortem publish examples/run-sample
```
