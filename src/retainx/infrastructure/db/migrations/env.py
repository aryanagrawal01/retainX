"""Alembic environment: wires migrations to RetainX metadata and settings."""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import engine_from_config, pool

# Importing the entities package populates Base.metadata for autogeneration.
from retainx.domain.entities import Base

config = context.config

# Resolution order: explicit config override (tests) -> DATABASE_URL (runtime).
if not config.get_main_option("sqlalchemy.url"):
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError(
            "No database URL: set DATABASE_URL or provide sqlalchemy.url in alembic config"
        )
    config.set_main_option("sqlalchemy.url", database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Emit SQL to stdout without a live database connection."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live database connection."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
