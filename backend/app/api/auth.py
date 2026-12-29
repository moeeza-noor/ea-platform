from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import get_db, set_tenant_context
from ..core.deps import Ctx, get_ctx, limiter, resolve_role
from ..core.models import ConsultantGrant, Membership, Partner, PartnerUser, Tenant, User, now
from ..core.security import (
    create_access_token, hash_password, permissions_for, validate_password_strength, verify_password,
)
from ..services.platform import provision_tenant

router = APIRouter(prefix="/api/auth", tags=["auth"])
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: str = Field(max_length=255)
    password: str = Field(max_length=200)
    organization: str = Field(min_length=2, max_length=200)
    industry: str | None = None
    referral_code: str | None = None


class LoginIn(BaseModel):
    email: str
    password: str
    tenant_id: str | None = None


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def workspaces_for(db: Session, user: User) -> list[dict]:
    set_tenant_context(db, None, bypass=True)
    rows = db.execute(select(Tenant, Membership.role).join(Membership, Membership.tenant_id == Tenant.id)
                      .where(Membership.user_id == user.id)).all()
    out = [{"id": t.id, "name": t.name, "slug": t.slug, "role": role, "status": t.status, "industry": t.industry, "via": "membership"}
           for t, role in rows]
    if user.is_consultant:
        for g, t in db.execute(select(ConsultantGrant, Tenant).join(Tenant, Tenant.id == ConsultantGrant.tenant_id)
                               .where(ConsultantGrant.consultant_user_id == user.id, ConsultantGrant.revoked_at.is_(None))).all():
            exp = g.expires_at if g.expires_at.tzinfo else g.expires_at.replace(tzinfo=now().tzinfo)
            if exp > now():
                out.append({"id": t.id, "name": t.name, "slug": t.slug, "role": g.role, "status": t.status,
                            "industry": t.industry, "via": "consultant_grant", "expires_at": exp.isoformat()})
    set_tenant_context(db, None)
    return out


def session_payload(db: Session, user: User, tenant_id: str | None) -> dict:
    ws = workspaces_for(db, user)
    if tenant_id and not any(w["id"] == tenant_id for w in ws):
        raise HTTPException(403, "Workspace not accessible")
    if not tenant_id and ws:
        tenant_id = ws[0]["id"]
    current = next((w for w in ws if w["id"] == tenant_id), None)
    s = get_settings()
    partner = None
    if s.features["partners"]:
        pu = db.scalar(select(PartnerUser).where(PartnerUser.user_id == user.id))
        if pu:
            p = db.get(Partner, pu.partner_id)
            partner = {"id": p.id, "name": p.name, "status": p.status} if p else None
    return {
        "access_token": create_access_token(user.id, tenant_id),
        "user": {"id": user.id, "email": user.email, "full_name": user.full_name,
                 "is_platform_admin": user.is_platform_admin, "is_consultant": user.is_consultant},
        "workspaces": ws, "current_workspace": current,
        "permissions": permissions_for(current["role"]) if current else [],
        "deployment": {"profile": s.deployment_profile, "features": s.features, "llm_provider": s.llm_provider},
        "partner": partner,
    }


@router.post("/register")
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    s = get_settings()
    if not s.allow_registration:
        raise HTTPException(403, "Self-registration is disabled in this deployment. Ask your administrator for an account.")
    if not limiter.check(f"register:{_client_ip(request)}", 10):
        raise HTTPException(429, "Too many attempts")
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Invalid email address")
    try:
        validate_password_strength(body.password)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists")
    user = User(email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    from ..ea.knowledge import INDUSTRY_PACKS
    industry = body.industry if body.industry in INDUSTRY_PACKS else None
    tenant = provision_tenant(db, body.organization, user, industry)
    if body.referral_code and s.features["partners"]:
        from ..core.models import PartnerCustomer
        partner = db.scalar(select(Partner).where(Partner.referral_code == body.referral_code.strip(), Partner.status == "active"))
        if partner:
            set_tenant_context(db, tenant.id)
            db.add(PartnerCustomer(partner_id=partner.id, tenant_id=tenant.id, relationship_kind="referral"))
    db.commit()
    return session_payload(db, user, tenant.id)


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    if not limiter.check(f"login:{_client_ip(request)}", 20) or not limiter.check(f"login:{body.email.lower()}", 10):
        raise HTTPException(429, "Too many login attempts. Try again in a minute.")
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if not user or not verify_password(body.password, user.password_hash) or not user.is_active:
        raise HTTPException(401, "Invalid email or password")
    user.last_login_at = now()
    db.commit()
    return session_payload(db, user, body.tenant_id)


@router.get("/me")
def me(ctx: Ctx = Depends(get_ctx)):
    return session_payload(ctx.db, ctx.user, ctx.tenant.id if ctx.tenant else None)


class SwitchIn(BaseModel):
    tenant_id: str


@router.post("/switch")
def switch(body: SwitchIn, ctx: Ctx = Depends(get_ctx)):
    role, _ = resolve_role(ctx.db, ctx.user, body.tenant_id)
    if not role:
        raise HTTPException(403, "Workspace not accessible")
    return session_payload(ctx.db, ctx.user, body.tenant_id)


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    industry: str | None = None


@router.post("/workspaces")
def create_workspace(body: WorkspaceIn, ctx: Ctx = Depends(get_ctx)):
    s = get_settings()
    if s.is_dedicated and not ctx.user.is_platform_admin and not any(w["role"] == "owner" for w in workspaces_for(ctx.db, ctx.user)):
        raise HTTPException(403, "Only administrators can create workspaces in this deployment")
    t = provision_tenant(ctx.db, body.name, ctx.user, body.industry)
    ctx.db.commit()
    return session_payload(ctx.db, ctx.user, t.id)


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/password")
def change_password(body: PasswordIn, ctx: Ctx = Depends(get_ctx)):
    if not verify_password(body.current_password, ctx.user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    try:
        validate_password_strength(body.new_password)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    ctx.user.password_hash = hash_password(body.new_password)
    ctx.db.commit()
    return {"ok": True}
