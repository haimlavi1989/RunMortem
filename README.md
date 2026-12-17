# RunMortem

Root-cause analysis for LLM benchmark runs: each finished run becomes an event, is stored
exactly once, is compared with comparable runs, and is explained by deterministic checks
first and by a bounded agent only for what they cannot explain.

Status: in development. What it does, the requirements and the plan by week are in
[SPEC.md](SPEC.md); decisions are in [docs/adr/](docs/adr/README.md).
