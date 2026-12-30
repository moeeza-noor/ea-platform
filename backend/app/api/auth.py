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
from ..core import crypto, totp
from ..core.models import AuditLog
from ..core.security import (
    create_access_token, create_purpose_token, decode_token, hash_password, permissions_for,
    validate_password_strength, verify_password,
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


def session_payload(db: Session, user: User, tenant_id: str | None, mfa: bool = False) -> dict:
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
        "access_token": create_access_token(user.id, tenant_id, user.token_version or 0, mfa),
        "user": {"id": user.id, "email": user.email, "full_name": user.full_name,
                 "is_platform_admin": user.is_platform_admin, "is_consultant": user.is_consultant,
                 "mfa_enabled": bool(user.mfa_enabled), "sso_linked": bool(user.sso_subject),
                 "has_password": user.password_hash.startswith("scrypt$")},
        "session": {"mfa": mfa},
        "mfa_required_by_workspace": bool(current and _requires_mfa(db, current["id"])) and not mfa,
        "workspaces": ws, "current_workspace": current,
        "permissions": permissions_for(current["role"]) if current else [],
        "deployment": {"profile": s.deployment_profile, "features": s.features, "llm_provider": s.llm_provider},
        "partner": partner,
    }


def _requires_mfa(db: Session, tenant_id: str) -> bool:
    t = db.get(Tenant, tenant_id)
    return bool(t and (t.settings or {}).get("require_mfa"))


def _audit_user(db: Session, user: User, action: str, summary: str, tenant_id: str | None = None):
    """Security events are written to every workspace the user belongs to, so each workspace's admins see them."""
    tids = [tenant_id] if tenant_id else [w["id"] for w in workspaces_for(db, user) if w["via"] == "membership"]
    for tid in tids:
        set_tenant_context(db, tid)
        db.add(AuditLog(tenant_id=tid, actor_type="user", actor_id=user.id, actor_label=user.email, action=action,
                        object_type="user", object_id=user.id, summary=summary))
    db.flush()


def _bump_sessions(user: User):
    user.token_version = (user.token_version or 0) + 1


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
    if user.mfa_enabled:
        # Password is right; the session is only issued after the second factor.
        return {"mfa_required": True,
                "mfa_token": create_purpose_token(user.id, "mfa_challenge", 5, ver=user.token_version or 0,
                                                  tid=body.tenant_id)}
    user.last_login_at = now()
    db.commit()
    return session_payload(db, user, body.tenant_id)


class MfaLoginIn(BaseModel):
    mfa_token: str
    code: str = Field(max_length=40)


def _check_second_factor(db: Session, user: User, code: str) -> str | None:
    """Return "totp" or "recovery" when the code is valid, consuming it so it cannot be replayed."""
    if not user.mfa_enabled or not user.mfa_secret_enc:
        return None
    secret = crypto.decrypt_secret(user.mfa_secret_enc, f"mfa:{user.id}")
    step = totp.verify(secret, code, user.mfa_last_step)
    if step is not None:
        user.mfa_last_step = step
        return "totp"
    h = totp.hash_recovery_code(code)
    hashes = list(user.mfa_recovery_hashes or [])
    if h in hashes:
        hashes.remove(h)
        user.mfa_recovery_hashes = hashes
        return "recovery"
    return None


@router.post("/login/mfa")
def login_mfa(body: MfaLoginIn, request: Request, db: Session = Depends(get_db)):
    try:
        claims = decode_token(body.mfa_token, "mfa_challenge")
    except Exception:
        raise HTTPException(401, "Sign-in expired. Enter your password again.")
    user = db.get(User, claims.get("sub"))
    if not user or not user.is_active or claims.get("ver") != (user.token_version or 0):
        raise HTTPException(401, "Sign-in expired. Enter your password again.")
    if (not limiter.check(f"mfa:{user.id}", 5) or not limiter.check(f"mfa-hour:{user.id}", 20, 3600)
            or not limiter.check(f"mfa-ip:{_client_ip(request)}", 20)):
        raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
    used = _check_second_factor(db, user, body.code)
    if not used:
        db.rollback()
        raise HTTPException(401, "Invalid code")
    user.last_login_at = now()
    if used == "recovery":
        _audit_user(db, user, "mfa.recovery_code_used",
                    f"Signed in with a recovery code ({len(user.mfa_recovery_hashes or [])} left)")
    db.commit()
    return session_payload(db, user, claims.get("tid"), mfa=True)


@router.get("/me")
def me(ctx: Ctx = Depends(get_ctx)):
    return session_payload(ctx.db, ctx.user, ctx.tenant.id if ctx.tenant else None, ctx.mfa)


class SwitchIn(BaseModel):
    tenant_id: str


@router.post("/switch")
def switch(body: SwitchIn, ctx: Ctx = Depends(get_ctx)):
    role, _ = resolve_role(ctx.db, ctx.user, body.tenant_id)
    if not role:
        raise HTTPException(403, "Workspace not accessible")
    return session_payload(ctx.db, ctx.user, body.tenant_id, ctx.mfa)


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
    return session_payload(ctx.db, ctx.user, t.id, ctx.mfa)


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
    _bump_sessions(ctx.user)  # signs out every other session
    _audit_user(ctx.db, ctx.user, "user.password_change", "Password changed; other sessions signed out")
    ctx.db.commit()
    return session_payload(ctx.db, ctx.user, ctx.tenant.id if ctx.tenant else None, ctx.mfa)


@router.post("/logout-everywhere")
def logout_everywhere(ctx: Ctx = Depends(get_ctx)):
    _bump_sessions(ctx.user)
    _audit_user(ctx.db, ctx.user, "user.sessions_revoked", "All sessions signed out")
    ctx.db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ multi-factor authentication (TOTP)

@router.post("/mfa/setup")
def mfa_setup(ctx: Ctx = Depends(get_ctx)):
    """Start enrolment: a new secret is stored (encrypted) but MFA stays off until a code confirms it."""
    if ctx.user.mfa_enabled:
        raise HTTPException(409, "Multi-factor authentication is already on. Turn it off first to re-enrol.")
    secret = totp.new_secret()
    ctx.user.mfa_secret_enc = crypto.encrypt_secret(secret, f"mfa:{ctx.user.id}")
    ctx.user.mfa_last_step = None
    ctx.db.commit()
    issuer = get_settings().mfa_issuer
    return {"secret": secret, "otpauth_uri": totp.provisioning_uri(secret, ctx.user.email, issuer), "issuer": issuer}


class MfaCodeIn(BaseModel):
    code: str = Field(max_length=40)


@router.post("/mfa/enable")
def mfa_enable(body: MfaCodeIn, ctx: Ctx = Depends(get_ctx)):
    u = ctx.user
    if u.mfa_enabled:
        raise HTTPException(409, "Already enabled")
    if not u.mfa_secret_enc:
        raise HTTPException(422, "Start set-up first")
    if not limiter.check(f"mfa:{u.id}", 5):
        raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
    step = totp.verify(crypto.decrypt_secret(u.mfa_secret_enc, f"mfa:{u.id}"), body.code, None)
    if step is None:
        raise HTTPException(422, "That code is not valid. Check the time on your device and try again.")
    codes = totp.new_recovery_codes()
    u.mfa_enabled, u.mfa_last_step = True, step
    u.mfa_recovery_hashes = [totp.hash_recovery_code(c) for c in codes]
    _bump_sessions(u)  # sessions created without MFA end now
    _audit_user(ctx.db, u, "mfa.enable", "Multi-factor authentication turned on")
    ctx.db.commit()
    out = session_payload(ctx.db, u, ctx.tenant.id if ctx.tenant else None, mfa=True)
    out["recovery_codes"] = codes
    return out


class MfaDisableIn(BaseModel):
    code: str = Field(max_length=40)
    password: str = ""


@router.post("/mfa/disable")
def mfa_disable(body: MfaDisableIn, ctx: Ctx = Depends(get_ctx)):
    u = ctx.user
    if not u.mfa_enabled:
        raise HTTPException(409, "Multi-factor authentication is not on")
    if u.password_hash.startswith("scrypt$") and not verify_password(body.password, u.password_hash):
        raise HTTPException(400, "Password is incorrect")
    if not limiter.check(f"mfa:{u.id}", 5):
        raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
    if not _check_second_factor(ctx.db, u, body.code):
        ctx.db.rollback()
        raise HTTPException(422, "Invalid code")
    blocking = [w["name"] for w in workspaces_for(ctx.db, u) if _requires_mfa(ctx.db, w["id"])]
    if blocking:
        raise HTTPException(409, "These workspaces require multi-factor authentication: " + ", ".join(blocking))
    u.mfa_enabled, u.mfa_secret_enc, u.mfa_last_step, u.mfa_recovery_hashes = False, None, None, []
    _bump_sessions(u)
    _audit_user(ctx.db, u, "mfa.disable", "Multi-factor authentication turned off")
    ctx.db.commit()
    return session_payload(ctx.db, u, ctx.tenant.id if ctx.tenant else None, mfa=False)


@router.post("/mfa/recovery-codes")
def mfa_new_recovery_codes(body: MfaCodeIn, ctx: Ctx = Depends(get_ctx)):
    u = ctx.user
    if not u.mfa_enabled:
        raise HTTPException(409, "Multi-factor authentication is not on")
    if not limiter.check(f"mfa:{u.id}", 5):
        raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
    if _check_second_factor(ctx.db, u, body.code) != "totp":
        ctx.db.rollback()
        raise HTTPException(422, "Enter a current code from your authenticator app")
    codes = totp.new_recovery_codes()
    u.mfa_recovery_hashes = [totp.hash_recovery_code(c) for c in codes]
    _audit_user(ctx.db, u, "mfa.recovery_codes", "Recovery codes regenerated")
    ctx.db.commit()
    return {"recovery_codes": codes}
