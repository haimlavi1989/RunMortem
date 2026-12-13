# Constraints

The quality bar for this repository. Every row in "Enforced" names the command that gives the
verdict. A rule with no command is a goal, and is listed under "Not yet enforced".

Last reviewed: 2026-12-13.

## Floor (always, no exceptions without an entry below)

- No new suppression comments (`# noqa`, `# type: ignore`) without a reason on the same line.
- No skipped, deleted or loosened tests without a reason in the commit message.
- No secrets in source or history.
- No unimplemented stubs left in merged code (`raise NotImplementedError` on a live path,
  empty `except` blocks).
- This file, the ruff config and the mypy config are not weakened to make a change pass.
  Changing them is its own PR, with the reason in the description.

The floor is checked in review. The secrets rule is also checked by CI.

## Enforced

| Dimension | Rule | Checked by | Runs at |
|---|---|---|---|
| Lint | Zero errors with the configured rule set (includes bugbear and bandit rules) | `uv run ruff check .` | pre-commit, CI |
| Format | No formatting diff | `uv run ruff format --check .` | pre-commit, CI |
| Types | Zero errors in strict mode | `uv run mypy` | pre-commit, CI |
| Unit tests | All pass | `uv run pytest -m "not integration"` | CI |
| Secrets | No findings | gitleaks (pre-commit hook and CI job) | pre-commit, CI |
| Large files | Nothing over 500 KB | pre-commit `check-added-large-files` | pre-commit |

The commands come from `pyproject.toml`, `.pre-commit-config.yaml` and
`.github/workflows/ci.yml`. If those change, update this table in the same PR.

## Not yet enforced

| Goal | What is missing |
|---|---|
| Changed lines at least 80% covered by tests | `pytest-cov` and a diff-coverage check in CI |
| Integration tests in CI | A CI job with the Docker services (Postgres, Pub/Sub emulator) |
| Agent quality does not regress | The eval on the golden set (planned for week 3) with a pass threshold |

## Exceptions

| ID | Rule | Path | Reason | Expires |
|---|---|---|---|---|
| (none) | | | | |
