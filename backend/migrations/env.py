"""Alembic migration environment reading PostgreSQL URL with fail-closed test safety guards."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from app.core.config import get_settings
from app.models import Base  # noqa: F401  # register all ORM tables for Alembic metadata
from sqlalchemy import engine_from_config, pool, text

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

existing_url = config.get_main_option("sqlalchemy.url")
if not existing_url or "driver://user:pass@localhost/dbname" in existing_url:
    env_url = os.getenv("DATABASE_URL", "").strip()
    if env_url:
        config.set_main_option("sqlalchemy.url", env_url)
    else:
        settings = get_settings()
        config.set_main_option("sqlalchemy.url", settings.database_url)

target_metadata = Base.metadata


def _verify_safe_target_db(connection: object) -> None:
    """Fail-closed safeguard: refuse test-mode migrations against live 'traceroot' database."""
    db_name = connection.execute(text("SELECT current_database()")).scalar()  # type: ignore[attr-defined]
    env_mode = (os.getenv("ENVIRONMENT") or "").strip().lower()
    if env_mode == "test" and str(db_name) in {"traceroot", "postgres"}:
        raise RuntimeError(
            f"SAFETY ABORT: Refusing to run Alembic migration against non-test database '{db_name}' in ENVIRONMENT=test."
        )
    print(f"[alembic] target_database={db_name} environment={env_mode or 'unset'}")


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode without opening a DB connection."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode with transactional DDL where supported."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        _verify_safe_target_db(connection)
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
