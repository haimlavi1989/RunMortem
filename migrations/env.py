"""Alembic environment. Migrations are written by hand with `op` calls; there is no ORM."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine

from runmortem.db import sqlalchemy_url
from runmortem.settings import get_settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)


def run_migrations_online() -> None:
    url = config.attributes.get("database_url") or get_settings().database_url
    engine = create_engine(sqlalchemy_url(url))
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations_online()
