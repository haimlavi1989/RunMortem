# RunMortem
## Development

Code style and lint checks use [Ruff](https://docs.astral.sh/ruff/) (config in `ruff.toml`), run on every commit by [pre-commit](https://pre-commit.com/).

One-time setup after cloning:

```bash
pip install pre-commit   # or: uv tool install pre-commit
pre-commit install
```

Run all checks by hand with `pre-commit run --all-files`.
