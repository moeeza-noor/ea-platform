"""Background worker: subscription renewals (SaaS), licence enforcement (dedicated) and search indexing.

Run with ``python -m app.worker``. It is idempotent and safe to run as a single replica; the interval is
configurable with WORKER_INTERVAL_SECONDS (default one hour).
"""
from __future__ import annotations

import logging
import os
import signal
import time

from .core.config import get_settings
from sqlalchemy import select

from .core.db import new_session, set_tenant_context
from .core.models import Tenant
from .main import init_database
from .retrieval import service as retrieval
from .retrieval.embeddings import EmbeddingError
from .services import lifecycle, platform

log = logging.getLogger("ea.worker")
_stop = False


def _handle(_sig, _frm):
    global _stop
    _stop = True


def run_once() -> dict:
    s = get_settings()
    db = new_session()
    try:
        set_tenant_context(db, None, bypass=True)
        if s.is_saas:
            result = platform.run_renewals(db)
        else:
            platform.load_license_file(db)
            platform.enforce_license(db)
            result = platform.license_status(db)
        db.commit()
        result = dict(result or {})
        result["deletions"] = lifecycle.purge_due(db)
        set_tenant_context(db, None, bypass=True)
        tenant_ids = list(db.scalars(select(Tenant.id).where(Tenant.status != "pending_deletion")))
    finally:
        db.close()
    result["search_index"] = refresh_search_indexes(tenant_ids)
    return result


def refresh_search_indexes(tenant_ids: list[str]) -> dict:
    """Catch-up indexing (new embedding model, documents whose indexing failed, records changed in bulk).

    Each tenant is processed in its own session bound to that tenant, so row-level security applies here too.
    """
    summary = {"tenants": 0, "records": 0, "document_passages": 0, "errors": 0}
    for tid in tenant_ids:
        db = new_session()
        try:
            set_tenant_context(db, tid)
            r = retrieval.refresh(db, tid)
            db.commit()
            summary["tenants"] += 1
            summary["records"] += r["records"]["indexed"]
            summary["document_passages"] += r["document_passages"]
        except EmbeddingError as exc:
            db.rollback()
            summary["errors"] += 1
            log.warning("search indexing skipped for a workspace: %s", exc)
        except Exception:
            db.rollback()
            summary["errors"] += 1
            log.exception("search indexing failed for a workspace")
        finally:
            db.close()
    return summary


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    init_database()
    interval = int(os.environ.get("WORKER_INTERVAL_SECONDS", "3600"))
    while not _stop:
        try:
            log.info("cycle: %s", run_once())
        except Exception:  # keep the worker alive; the next cycle retries
            log.exception("worker cycle failed")
        for _ in range(interval):
            if _stop:
                break
            time.sleep(1)


if __name__ == "__main__":
    main()
