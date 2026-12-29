"""Alembic environment. Used both by the application at startup (``app.core.migrations``), which passes
an open connection, and by the ``alembic`` command line for developers, which connects with DATABASE_URL."""
from __future__ import annotations

from alembic import context

from app.core import models  # noqa: F401  (registers every table on Base.metadata)
from app.core.db import Base, _make_engine
from app.core.config import get_settings

target_metadata = Base.metadata


def _run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=connection.dialect.name == "sqlite",  # SQLite needs table rebuilds for most ALTERs
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    _run(connection)
else:
    engine = _make_engine(get_settings().database_url)
    with engine.connect() as conn:
        _run(conn)
        conn.commit()
