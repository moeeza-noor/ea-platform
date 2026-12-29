"""Schema migrations: the migrated schema must match the models, old installs must be adopted, and on
PostgreSQL every tenant table must be behind forced row-level security."""
import os

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from conftest import _configure


def _fresh_engine(tmp_path):
    _configure(tmp_path)
    from app.core.db import get_engine
    eng = get_engine()
    if eng.dialect.name == "postgresql":
        with eng.begin() as c:
            c.exec_driver_sql("DROP OWNED BY CURRENT_USER")  # keeps extensions the superuser installed (pgvector)
    return eng


def _diff(eng):
    from app.core import models  # noqa: F401
    from app.core.db import Base
    with eng.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        return compare_metadata(ctx, Base.metadata)


def test_migrated_schema_matches_models(tmp_path):
    """Fails when a model changes without a migration. Fix: alembic revision --autogenerate (see README)."""
    from app.core.migrations import current_revision, head_revision, upgrade_database
    eng = _fresh_engine(tmp_path)
    upgrade_database(eng)
    assert current_revision(eng) == head_revision()
    assert _diff(eng) == []
    upgrade_database(eng)  # idempotent: a second start is a no-op
    assert current_revision(eng) == head_revision()


def test_database_created_before_migrations_is_adopted(tmp_path):
    """Installs from before migrations had the baseline schema (built by create_all) and no alembic_version."""
    from app.core import models
    from app.core.migrations import BASELINE_REVISION, alembic_config, current_revision, head_revision, upgrade_database
    eng = _fresh_engine(tmp_path)
    with eng.connect() as conn:
        cfg = alembic_config()
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, BASELINE_REVISION)
        conn.exec_driver_sql("DROP TABLE alembic_version")
        conn.commit()
    from app.core.db import new_session, set_tenant_context
    s = new_session()
    set_tenant_context(s, None, bypass=True)
    s.add(models.Plan(id="p1", code="legacy", name="Legacy", billing_model="monthly"))
    s.commit()
    s.close()
    upgrade_database(eng)
    assert current_revision(eng) == head_revision()
    with eng.connect() as c:
        assert c.execute(text("SELECT name FROM plans WHERE id = 'p1'")).scalar() == "Legacy"


def test_downgrade_then_upgrade(tmp_path):
    from app.core.migrations import alembic_config, head_revision, current_revision, upgrade_database
    eng = _fresh_engine(tmp_path)
    upgrade_database(eng)
    with eng.connect() as conn:
        cfg = alembic_config()
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "base")
        conn.commit()
        assert set(inspect(conn).get_table_names()) <= {"alembic_version"}
    upgrade_database(eng)
    assert current_revision(eng) == head_revision()
    assert _diff(eng) == []


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL only")
def test_every_tenant_table_has_forced_rls(tmp_path):
    from app.core.migrations import upgrade_database
    eng = _fresh_engine(tmp_path)
    upgrade_database(eng)
    with eng.connect() as c:
        tenant_tables = {r[0] for r in c.execute(text(
            "SELECT table_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND column_name = 'tenant_id'"))}
        tenant_tables.discard("tenants")
        protected = {r[0] for r in c.execute(text(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relrowsecurity AND c.relforcerowsecurity "
            "AND EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid)"))}
    assert tenant_tables, "expected tenant tables"
    assert tenant_tables - protected == set(), "tenant tables without forced RLS and a policy"


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL only")
def test_concurrent_startup_is_serialised(tmp_path):
    """The API and the worker start together: migrating, seeding and bootstrapping must not race."""
    from concurrent.futures import ThreadPoolExecutor
    _fresh_engine(tmp_path)
    from app.main import init_database
    with ThreadPoolExecutor(max_workers=6) as pool:
        for f in [pool.submit(init_database) for _ in range(6)]:
            f.result()  # re-raises any start-up failure
    from app.core.db import get_engine
    with get_engine().connect() as c:
        codes = [r[0] for r in c.execute(text("SELECT code FROM plans"))]
    assert codes and len(codes) == len(set(codes))
