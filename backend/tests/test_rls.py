"""Database-level isolation: PostgreSQL row-level security must hide other tenants' rows
even from a query that forgets its tenant filter. Runs only with TEST_DATABASE_URL (PostgreSQL)."""
import os

import pytest
from sqlalchemy import select, text

from conftest import make_client, register, say

pytestmark = pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL only")


def test_rls_blocks_unfiltered_queries(tmp_path):
    with make_client(tmp_path) as client:
        ha, da = register(client, "a@one.test", "One")
        hb, db_ = register(client, "b@two.test", "Two")
        for h in (ha, hb):
            conv = client.post("/api/conversations", json={}, headers=h).json()["id"]
            say(client, h, conv, "We use Salesforce for CRM.")
        from app.core.db import new_session, set_tenant_context
        from app.core.models import Entity
        a_id, b_id = da["current_workspace"]["id"], db_["current_workspace"]["id"]
        s = new_session()
        try:
            set_tenant_context(s, a_id)
            rows = s.scalars(select(Entity)).all()  # deliberately no tenant filter
            assert rows and {r.tenant_id for r in rows} == {a_id}
            s.rollback()
            set_tenant_context(s, None)
            assert s.scalars(select(Entity)).all() == []
            s.rollback()
            set_tenant_context(s, a_id)
            with pytest.raises(Exception):
                s.execute(text("UPDATE ea_entities SET tenant_id = :b"), {"b": b_id})
                s.flush()
            s.rollback()
            set_tenant_context(s, a_id)
            assert s.execute(text("DELETE FROM ea_entities WHERE tenant_id = :b"), {"b": b_id}).rowcount == 0
            s.rollback()
            set_tenant_context(s, None, bypass=True)
            assert {r.tenant_id for r in s.scalars(select(Entity))} == {a_id, b_id}
        finally:
            s.close()
