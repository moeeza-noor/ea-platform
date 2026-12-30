"""Workspace closure and verifiable deletion.

close -> status ``pending_deletion``: read and export only, for ``DELETION_GRACE_DAYS``; an owner can reopen.
purge (worker, after the grace period): every row of the workspace in every table is deleted, its files are
removed, and its data key is destroyed, so any copy of its encrypted files left elsewhere (old volume snapshots,
backup archives) can no longer be read. A ``deletion_records`` row with counts is kept as evidence.

Database backups made before the purge still contain the workspace's rows until they age out of the backup
rotation; the README states this, and the retention period is the operator's to set.
"""
from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import Base, set_tenant_context
from ..core.models import AuditLog, DeletionRecord, Subscription, Tenant, now

log = logging.getLogger("ea.lifecycle")


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def close_workspace(db: Session, tenant: Tenant, actor_email: str) -> dict:
    s = get_settings()
    when = now()
    purge_after = when + timedelta(days=s.deletion_grace_days)
    settings = dict(tenant.settings or {})
    settings["closure"] = {"requested_at": when.isoformat(), "requested_by": actor_email,
                           "previous_status": tenant.status, "purge_after": purge_after.isoformat()}
    tenant.settings = settings
    tenant.status = "pending_deletion"
    set_tenant_context(db, tenant.id)
    for sub in db.scalars(select(Subscription).where(Subscription.tenant_id == tenant.id)):
        sub.auto_renew = False
    db.add(AuditLog(tenant_id=tenant.id, actor_type="user", actor_label=actor_email, action="workspace.close",
                    object_type="tenant", object_id=tenant.id,
                    summary=f"Workspace closed; all data will be deleted after {purge_after.date().isoformat()}"))
    db.flush()
    return settings["closure"]


def reopen_workspace(db: Session, tenant: Tenant, actor_email: str):
    settings = dict(tenant.settings or {})
    closure = settings.pop("closure", {}) or {}
    tenant.status = closure.get("previous_status") or "active"
    if tenant.status == "pending_deletion":
        tenant.status = "active"
    tenant.settings = settings
    set_tenant_context(db, tenant.id)
    db.add(AuditLog(tenant_id=tenant.id, actor_type="user", actor_label=actor_email, action="workspace.reopen",
                    object_type="tenant", object_id=tenant.id, summary="Workspace reopened; deletion cancelled"))
    db.flush()


def tenant_tables() -> list:
    """Every table with a tenant_id column, children before parents."""
    return [t for t in reversed(Base.metadata.sorted_tables) if "tenant_id" in t.c]


def purge_workspace(db: Session, tenant_id: str) -> DeletionRecord:
    s = get_settings()
    set_tenant_context(db, None, bypass=True)
    tenant = db.get(Tenant, tenant_id)
    closure = (tenant.settings or {}).get("closure", {})
    counts = {}
    for table in tenant_tables():
        n = db.scalar(select(func.count()).select_from(table).where(table.c.tenant_id == tenant_id)) or 0
        if n:
            db.execute(delete(table).where(table.c.tenant_id == tenant_id))
            counts[table.name] = n
    folder = s.storage_dir / tenant_id
    files = sum(1 for p in folder.rglob("*") if p.is_file()) if folder.exists() else 0
    record = DeletionRecord(deleted_tenant_id=tenant_id, tenant_name=tenant.name,
                            requested_by=closure.get("requested_by"),
                            requested_at=datetime.fromisoformat(closure["requested_at"]) if closure.get("requested_at") else None,
                            summary={"rows": counts, "files": files, "data_key_destroyed": bool(tenant.data_key_enc)})
    db.add(record)
    tenant.data_key_enc = None
    db.flush()
    db.delete(tenant)
    db.flush()
    # Files last: if the transaction fails the database still describes them; a leftover folder is unreadable
    # anyway once the data key is gone, and the next run removes it.
    db.commit()
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    log.info("purged workspace %s (%s rows, %s files)", tenant_id, sum(counts.values()), files)
    return record


def purge_due(db: Session) -> dict:
    set_tenant_context(db, None, bypass=True)
    due = []
    for t in db.scalars(select(Tenant).where(Tenant.status == "pending_deletion")):
        after = (t.settings or {}).get("closure", {}).get("purge_after")
        if after and _aware(datetime.fromisoformat(after)) <= now():
            due.append(t.id)
    purged = []
    for tid in due:
        try:
            purge_workspace(db, tid)
            purged.append(tid)
        except Exception:  # one failing workspace must not stop the others
            db.rollback()
            log.exception("purge failed for %s", tid)
    return {"purged": len(purged), "due": len(due)}
