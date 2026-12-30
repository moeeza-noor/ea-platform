"""Request context: authentication, tenant resolution, RBAC and rate limiting."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db, set_tenant_context
from .models import ConsultantGrant, Membership, Tenant, User
from .security import decode_token, role_has


@dataclass
class Ctx:
    db: Session
    user: User
    tenant: Tenant | None
    role: str | None
    via_consultant_grant: bool = False
    mfa: bool = False  # the session was established with a second factor

    @property
    def tenant_id(self) -> str:
        if not self.tenant:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "No workspace selected")
        return self.tenant.id

    def can(self, permission: str) -> bool:
        return bool(self.role) and role_has(self.role, permission)


class RateLimiter:
    """Sliding-window limiter. In-process; put a shared limiter (nginx/Redis) in front for multi-instance."""

    def __init__(self):
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window: float = 60.0) -> bool:
        t = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and t - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(t)
            return True

    def reset(self):
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    return authorization.split(" ", 1)[1].strip()


def resolve_role(db: Session, user: User, tenant_id: str) -> tuple[str | None, bool]:
    """Return (role, via_consultant_grant). Bypasses RLS only for this membership check."""
    set_tenant_context(db, tenant_id)
    m = db.scalar(select(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == user.id))
    if m:
        return m.role, False
    if user.is_consultant:
        g = db.scalar(select(ConsultantGrant).where(
            ConsultantGrant.tenant_id == tenant_id,
            ConsultantGrant.consultant_user_id == user.id,
            ConsultantGrant.revoked_at.is_(None),
        ))
        if g and _aware(g.expires_at) > datetime.now(timezone.utc):
            return g.role, True
    return None, False


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def get_ctx(
    request: Request,
    authorization: str | None = Header(default=None),
    x_tenant_id: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Ctx:
    token = _bearer(authorization)
    try:
        claims = decode_token(token)
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    user = db.get(User, claims.get("sub"))
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account disabled")
    if claims.get("ver", 0) != (user.token_version or 0):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session ended (password or security settings changed). Sign in again.")

    s = get_settings()
    if not limiter.check(f"user:{user.id}", s.rate_limit_per_minute):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Rate limit exceeded")

    tenant_id = x_tenant_id or claims.get("tid")
    tenant, role, via = None, None, False
    if tenant_id:
        tenant = db.get(Tenant, tenant_id)
        if not tenant:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Workspace not accessible")
        role, via = resolve_role(db, user, tenant_id)
        if not role:
            # Same message as not-found: never confirm another tenant exists.
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Workspace not accessible")
        if tenant.status in ("suspended", "closed") and not user.is_platform_admin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Workspace is {tenant.status}")
        set_tenant_context(db, tenant.id)
    else:
        set_tenant_context(db, None)
    return Ctx(db=db, user=user, tenant=tenant, role=role, via_consultant_grant=via, mfa=bool(claims.get("mfa")))


MFA_REQUIRED = ("MFA_REQUIRED: this workspace requires multi-factor authentication. Set up an authenticator app "
                "under Security, then sign in again.")

WRITE_PERMS = {"repo.write", "repo.approve", "repo.delete", "agent.chat", "import.run",
               "analysis.run", "roadmap.approve", "users.manage", "consultants.manage"}


def require(permission: str):
    def dep(ctx: Ctx = Depends(get_ctx)) -> Ctx:
        if not ctx.tenant:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "No workspace selected")
        if not ctx.can(permission):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {permission}")
        if (ctx.tenant.settings or {}).get("require_mfa") and not ctx.mfa:
            raise HTTPException(status.HTTP_403_FORBIDDEN, MFA_REQUIRED)
        if permission in WRITE_PERMS and ctx.tenant.status == "read_only":
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Workspace is read-only (subscription or licence expired). Export remains available.")
        if permission in WRITE_PERMS and ctx.tenant.status == "pending_deletion":
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Workspace is closed and scheduled for deletion. Export remains available until then.")
        return ctx
    return dep


def require_platform_admin(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    if not get_settings().is_saas:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not available in this deployment")
    if not ctx.user.is_platform_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Platform operator access required")
    set_tenant_context(ctx.db, None, bypass=True)
    return ctx
