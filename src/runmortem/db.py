"""Database helpers. The hot path uses psycopg directly; SQLAlchemy is only for Alembic."""

from pathlib import Path

from alembic import command
from alembic.config import Config

REPO_ROOT = Path(__file__).resolve().parents[2]


def sqlalchemy_url(database_url: str) -> str:
    """`postgresql://...` (what psycopg and humans use) to SQLAlchemy's psycopg 3 dialect."""
    scheme, sep, rest = database_url.partition("://")
    if not sep or scheme not in {"postgresql", "postgres"}:
        raise ValueError("DATABASE_URL must start with postgresql://")
    return f"postgresql+psycopg://{rest}"


def migrate(database_url: str) -> None:
    """Apply all migrations up to the latest revision."""
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
