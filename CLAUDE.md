# RunMortem: rules for coding agents

Read this file and [CONSTRAINTS.md](CONSTRAINTS.md) before changing anything. Do not weaken
either one to make a change pass.

## What this is

Root-cause analysis for LLM benchmark runs: finished runs arrive as events, are stored exactly
once, compared with comparable runs, explained by deterministic rules first and by a bounded
agent only for what the rules cannot explain. The design is in
[docs/design.md](docs/design.md) and the decisions are in [docs/adr/](docs/adr/README.md).

## Stack and commands

Python 3.12, managed with `uv`. From the repository root:

- Install: `uv sync --locked`
- Lint: `uv run ruff check .`
- Format check: `uv run ruff format --check .`
- Types: `uv run mypy` (strict)
- Unit tests: `uv run pytest -m "not integration"`
- Integration tests (need Docker services): `uv run pytest -m integration`

Run lint, format check, types and unit tests before every commit. CI runs the same steps
plus a secrets scan.

## Boundaries

Always:
- Work on a branch and open a pull request. Keep each PR to one logical change, about 300
  changed lines or fewer.
- Start a non-trivial change from a requirement in the design doc, with a number where one
  applies. If no requirement covers it, propose one before writing code.
- Write an ADR for a decision that is hard to reverse, using the structure in
  [docs/adr/README.md](docs/adr/README.md), including "when this decision would flip".
- Add a test that fails without the change and passes with it.
- In the PR description, say what was verified and how (command and result), and what was not.

Ask the owner first:
- Before adding a dependency, a new service, or a new datastore.
- Before changing the `run.completed` event schema, run identity, or delivery semantics
  (design doc sections 4 and 6). These are the decisions with the largest blast radius.
- Before opening a third PR while two are open.

Never:
- Push to `main`, or merge any PR. The owner merges.
- Commit secrets, tokens or real credentials. Use `.env` (ignored) and `.env.example`.
- Add code, names or design details from any current or former employer.
- Skip, delete or weaken a test, a lint rule or a type check to make CI pass.
