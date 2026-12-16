"""Runtime configuration, read from environment variables and an optional `.env` file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql://runmortem:runmortem@localhost:5432/runmortem"

    pubsub_project_id: str = "runmortem-local"
    # When set, the Google client talks to the local emulator instead of the real service.
    pubsub_emulator_host: str | None = "localhost:8085"
    runs_topic: str = "runs"
    ingest_subscription: str = "runs-ingest"
    # Seconds the broker waits for an ack before redelivering. Must exceed the slowest
    # expected processing time, or healthy messages get redelivered while still in progress.
    ingest_ack_deadline_s: int = 60

    # How to start GuideLLM. Pinned and run through uvx so its dependencies stay out of
    # this project's lock file. Point it at a local install if you have one.
    guidellm_command: str = "uvx --from guidellm==0.9.0 guidellm"
    # Upper bound for one benchmark run; a hung server must not hang the sweep.
    bench_timeout_s: float = 1800


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
