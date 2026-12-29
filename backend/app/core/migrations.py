"""Schema migrations (Alembic), applied automatically when the API or the worker starts.

* Migrations live in ``app/migrations/versions``. Every model change needs one: the test suite fails when the
  models and the migrated schema differ (``tests/test_migrations.py``).
* On PostgreSQL the upgrade holds a transaction-level advisory lock, and the application's whole start-up
  (migrate, seed, bootstrap) runs under ``startup_lock``, so the API and the worker can start together. DDL is transactional there: a failed upgrade leaves the schema as
  it was.
* A database created before migrations existed (tables present, no ``alembic_version``) is adopted by marking
  it as the baseline revision, then upgraded normally.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"
BASELINE_REVISION = "0001_baseline"
_LOCK_KEY = 4_211_337_001  # arbitrary, constant: identifies "schema migration" among advisory locks
_STARTUP_LOCK_KEY = 4_211_337_002  # serialises the whole start-up (migrate + seed + bootstrap)


def alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return cfg


def head_revision() -> str:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def upgrade_database(engine) -> None:
    with engine.connect() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
        cfg = alembic_config()
        cfg.attributes["connection"] = conn
        tables = set(inspect(conn).get_table_names())
        if "alembic_version" not in tables and "tenants" in tables:
            command.stamp(cfg, BASELINE_REVISION)
        command.upgrade(cfg, "head")
        conn.commit()


@contextmanager
def startup_lock(engine):
    """Run start-up work in one process at a time (PostgreSQL), e.g. when the API and the worker start together.

    Uses its own connection and a session-level advisory lock, so it can wrap work done on other connections.
    """
    if engine.dialect.name != "postgresql":
        yield
        return
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _STARTUP_LOCK_KEY})
        conn.commit()
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _STARTUP_LOCK_KEY})
            conn.commit()


def current_revision(engine) -> str | None:
    with engine.connect() as conn:
        if "alembic_version" not in inspect(conn).get_table_names():
            return None
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
