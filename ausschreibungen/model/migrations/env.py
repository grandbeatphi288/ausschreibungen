"""Alembic-Umgebung: liest die URL aus der Konfiguration (CLI/Tests) oder aus
AUSSCHREIBUNGEN_DB_URL (direkter Aufruf von ``alembic``), nutzt die Metadaten der Tabellen aus
ausschreibungen.model.tabellen und den Batch-Modus für SQLite."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from ausschreibungen.model.tabellen import Basis

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

url_aus_umgebung = os.environ.get("AUSSCHREIBUNGEN_DB_URL")
if url_aus_umgebung and not config.get_main_option("sqlalchemy.url"):
    config.set_main_option("sqlalchemy.url", url_aus_umgebung.replace("%", "%%"))

target_metadata = Basis.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
