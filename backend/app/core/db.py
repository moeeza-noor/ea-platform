"""Database engine, sessions and PostgreSQL row-level security.

Tenant isolation is enforced in three places:
1. The service layer always filters by tenant (``TenantScope``).
2. On PostgreSQL every tenant table has RLS with FORCE enabled; the session
   sets ``app.tenant_id`` at the start of every transaction.
3. Tests assert cross-tenant access fails at the API level.
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal = None


def _make_engine(url: str):
    if url.startswith("sqlite"):
        path = url.replace("sqlite:///", "")
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        eng = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(eng, "connect")
        def _fk_on(dbapi_conn, _):  # pragma: no cover - driver hook
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

        return eng
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=20)


def get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        _engine = _make_engine(get_settings().database_url)
        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
        _install_rls_hook()
    return _engine


def reset_engine() -> None:
    """Used by tests to rebuild the engine after changing DATABASE_URL."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None


def is_postgres() -> bool:
    return get_engine().dialect.name == "postgresql"


def new_session() -> Session:
    get_engine()
    assert _SessionLocal is not None
    return _SessionLocal()


def get_db():
    db = new_session()
    try:
        yield db
    finally:
        db.close()


def set_tenant_context(db: Session, tenant_id: str | None, bypass: bool = False) -> None:
    """Bind the session to a tenant. Applies to every subsequent transaction."""
    db.info["tenant_id"] = tenant_id
    db.info["rls_bypass"] = bypass
    if is_postgres() and db.in_transaction():
        _apply_pg_context(db.connection(), tenant_id, bypass)


def _apply_pg_context(conn, tenant_id, bypass):
    conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id or ""})
    conn.execute(text("SELECT set_config('app.rls_bypass', :b, true)"), {"b": "on" if bypass else "off"})


def _install_rls_hook():
    if _engine.dialect.name != "postgresql":
        return

    @event.listens_for(Session, "after_begin")
    def _after_begin(session, transaction, connection):  # pragma: no cover - pg only
        if "tenant_id" in session.info or session.info.get("rls_bypass"):
            _apply_pg_context(connection, session.info.get("tenant_id"), session.info.get("rls_bypass", False))
        else:
            # Unbound sessions (auth, startup) may only touch platform tables.
            _apply_pg_context(connection, None, False)


TENANT_TABLES = [
    "memberships", "consultant_grants", "subscriptions", "credit_ledger", "usage_events",
    "invoices", "ea_entities", "ea_entity_versions", "ea_relationships", "change_proposals",
    "conversations", "messages", "documents", "snapshots", "audit_log", "partner_customers",
]


def enable_row_level_security(engine) -> None:
    """Create RLS policies (idempotent). PostgreSQL only."""
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        for table in TENANT_TABLES:
            conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            conn.execute(text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
            conn.execute(text(f"DROP POLICY IF EXISTS tenant_isolation ON {table}"))
            conn.execute(text(
                f"CREATE POLICY tenant_isolation ON {table} USING ("
                f" current_setting('app.rls_bypass', true) = 'on'"
                f" OR tenant_id = NULLIF(current_setting('app.tenant_id', true), '')"
                f") WITH CHECK ("
                f" current_setting('app.rls_bypass', true) = 'on'"
                f" OR tenant_id = NULLIF(current_setting('app.tenant_id', true), ''))"
            ))
