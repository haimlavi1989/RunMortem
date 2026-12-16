from collections.abc import Iterator

import psycopg
import pytest

from runmortem import db
from runmortem.settings import Settings


@pytest.fixture(scope="session")
def migrated_settings() -> Settings:
    settings = Settings()
    db.migrate(settings.database_url)
    return settings


@pytest.fixture
def conn(migrated_settings: Settings) -> Iterator[psycopg.Connection]:
    """A connection to a database with empty tables, so counts in a test are exact."""
    with psycopg.connect(migrated_settings.database_url, autocommit=True) as connection:
        connection.execute("TRUNCATE processed_messages, run_attempts, run_metrics")
        yield connection


def count(conn: psycopg.Connection, table: str) -> int:
    row = conn.execute(f"SELECT count(*) FROM {table}").fetchone()  # noqa: S608 - fixed names
    assert row is not None
    return int(row[0])
