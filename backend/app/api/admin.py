from __future__ import annotations

import io
import json
import secrets
import zipfile
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..core.config import get_settings
from ..core.deps import Ctx, get_ctx, require
from ..core.models import (
    AuditLog, ChangeProposal, ConsultantGrant, Conversation, CreditLedger, Document, Invoice, Membership, Message, Plan,
    Snapshot, UsageEvent, User, now,
)
from ..core.security import ROLES, hash_password
from ..services import platform
from ..services.repository import entity_dict, rel_dict
from .repository import repo_for

router = APIRouter(prefix="/api/admin", tags=["administration"])


@router.get("/users")
def users(ctx: Ctx = Depends(require("users.manage"))):
    rows = ctx.db.execute(select(Membership, User).join(User, User.id == Membership.user_id).where(Membership.tenant_id == ctx.tenant_id)).all()
    grants = ctx.db.execute(select(ConsultantGrant, User).join(User, User.id == ConsultantGrant.consultant_user_id)
                            .where(ConsultantGrant.tenant_id == ctx.tenant_id)).all()
    return {"members": [{"membership_id": m.id, "user_id": u.id, "email": u.email, "full_name": u.full_name, "role": m.role,
                         "active": u.is_active, "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None} for m, u in rows],
            "consultant_grants": [{"id": g.id, "email": u.email, "full_name": u.full_name, "role": g.role, "reason": g.reason,
                                   "expires_at": g.expires_at.isoformat(), "revoked": g.revoked_at is not None} for g, u in grants],
            "roles": ROLES}


class MemberIn(BaseModel):
    email: str
    full_name: str = ""
    role: str = "contributor"


@router.post("/users")
def add_member(body: MemberIn, ctx: Ctx = Depends(require("users.manage"))):
    if body.role not in ROLES or (body.role == "owner" and ctx.role != "owner"):
        raise HTTPException(422, "Invalid role")
    email = body.email.strip().lower()
    user = ctx.db.scalar(select(User).where(User.email == email))
    temp_password = None
    if not user:
        temp_password = secrets.token_urlsafe(9) + "A1"
        user = User(email=email, full_name=body.full_name or email.split("@")[0], password_hash=hash_password(temp_password))
        ctx.db.add(user)
        ctx.db.flush()
    if ctx.db.scalar(select(Membership).where(Membership.tenant_id == ctx.tenant_id, Membership.user_id == user.id)):
        raise HTTPException(409, "User is already a member")
    plan_limit = _user_limit(ctx)
    count = ctx.db.scalar(select(func.count()).select_from(Membership).where(Membership.tenant_id == ctx.tenant_id))
    if plan_limit and count >= plan_limit:
        raise HTTPException(402, f"Your plan allows {plan_limit} users. Upgrade to add more.")
    ctx.db.add(Membership(tenant_id=ctx.tenant_id, user_id=user.id, role=body.role))
    ctx.db.add(AuditLog(tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, actor_label=ctx.user.email,
                        action="member.add", object_type="user", object_id=user.id, summary=f"Added {email} as {body.role}"))
    ctx.db.commit()
    return {"user_id": user.id, "temporary_password": temp_password,
            "note": "Share the temporary password through a secure channel; the user should change it at first sign-in." if temp_password else None}


def _user_limit(ctx: Ctx) -> int | None:
    s = get_settings()
    if s.is_saas:
        sub = platform.active_subscription(ctx.db, ctx.tenant_id)
        return sub.plan.max_users if sub and sub.plan and sub.plan.max_users else None
    lic = platform.license_status(ctx.db)
    return lic.get("max_users")


class RoleIn(BaseModel):
    role: str


@router.patch("/users/{membership_id}")
def change_role(membership_id: str, body: RoleIn, ctx: Ctx = Depends(require("users.manage"))):
    m = ctx.db.scalar(select(Membership).where(Membership.tenant_id == ctx.tenant_id, Membership.id == membership_id))
    if not m or body.role not in ROLES:
        raise HTTPException(404, "Not found")
    if (body.role == "owner" or m.role == "owner") and ctx.role != "owner":
        raise HTTPException(403, "Only owners can change ownership")
    if m.role == "owner" and body.role != "owner":
        owners = ctx.db.scalar(select(func.count()).select_from(Membership).where(Membership.tenant_id == ctx.tenant_id, Membership.role == "owner"))
        if owners <= 1:
            raise HTTPException(422, "A workspace needs at least one owner")
    old = m.role
    m.role = body.role
    ctx.db.add(AuditLog(tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, actor_label=ctx.user.email,
                        action="member.role", object_type="user", object_id=m.user_id, summary=f"Role {old} → {body.role}"))
    ctx.db.commit()
    return {"ok": True}


@router.delete("/users/{membership_id}")
def remove_member(membership_id: str, ctx: Ctx = Depends(require("users.manage"))):
    m = ctx.db.scalar(select(Membership).where(Membership.tenant_id == ctx.tenant_id, Membership.id == membership_id))
    if not m:
        raise HTTPException(404, "Not found")
    if m.role == "owner":
        raise HTTPException(422, "Transfer ownership before removing an owner")
    ctx.db.delete(m)
    ctx.db.add(AuditLog(tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, actor_label=ctx.user.email,
                        action="member.remove", object_type="user", object_id=m.user_id, summary="Member removed"))
    ctx.db.commit()
    return {"ok": True}


class GrantIn(BaseModel):
    consultant_email: str
    role: str = "architect"
    days: int = Field(14, ge=1, le=180)
    reason: str = Field("", max_length=500)


@router.post("/consultants")
def grant_consultant(body: GrantIn, ctx: Ctx = Depends(require("consultants.manage"))):
    """Explicit, expiring customer authorisation for an expert consultant."""
    user = ctx.db.scalar(select(User).where(User.email == body.consultant_email.strip().lower(), User.is_consultant.is_(True)))
    if not user:
        raise HTTPException(404, "No registered expert consultant with that email")
    if body.role not in ("architect", "viewer", "contributor"):
        raise HTTPException(422, "Consultants can be granted architect, contributor or viewer access")
    g = ConsultantGrant(tenant_id=ctx.tenant_id, consultant_user_id=user.id, role=body.role, granted_by=ctx.user.id,
                        reason=body.reason, expires_at=now() + timedelta(days=body.days))
    ctx.db.add(g)
    ctx.db.add(AuditLog(tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, actor_label=ctx.user.email,
                        action="consultant.grant", object_type="consultant_grant", object_id=g.id,
                        summary=f"Granted {user.email} {body.role} access for {body.days} days"))
    ctx.db.commit()
    return {"id": g.id, "expires_at": g.expires_at.isoformat()}


@router.delete("/consultants/{grant_id}")
def revoke_consultant(grant_id: str, ctx: Ctx = Depends(require("consultants.manage"))):
    g = ctx.db.scalar(select(ConsultantGrant).where(ConsultantGrant.tenant_id == ctx.tenant_id, ConsultantGrant.id == grant_id))
    if not g:
        raise HTTPException(404, "Not found")
    g.revoked_at = now()
    ctx.db.add(AuditLog(tenant_id=ctx.tenant_id, actor_type="user", actor_id=ctx.user.id, actor_label=ctx.user.email,
                        action="consultant.revoke", object_type="consultant_grant", object_id=g.id, summary="Consultant access revoked"))
    ctx.db.commit()
    return {"ok": True}


class WorkspaceSettingsIn(BaseModel):
    name: str | None = None
    industry: str | None = None
    llm: dict | None = None  # {"provider": "none"|"openai_compatible"} — per-tenant override within deployment policy
    require_mfa: bool | None = None


@router.get("/workspace")
def workspace(ctx: Ctx = Depends(require("repo.read"))):
    t = ctx.tenant
    return {"id": t.id, "name": t.name, "slug": t.slug, "industry": t.industry, "status": t.status,
            "settings": t.settings or {}, "deployment_profile": get_settings().deployment_profile, "your_role": ctx.role}


@router.patch("/workspace")
def update_workspace(body: WorkspaceSettingsIn, ctx: Ctx = Depends(require("workspace.manage"))):
    from ..ea.knowledge import INDUSTRY_PACKS
    t = ctx.tenant
    if body.name:
        t.name = body.name.strip()[:200]
    if body.industry is not None:
        if body.industry and body.industry not in INDUSTRY_PACKS:
            raise HTTPException(422, "Unknown industry")
        t.industry = body.industry or None
    if body.llm is not None:
        provider = body.llm.get("provider", "none")
        if provider not in ("none", "default", "openai_compatible", "anthropic"):
            raise HTTPException(422, "Unknown provider")
        if provider not in ("none", "default"):
            from ..agents.llm import LLMError, get_provider
            try:
                get_provider(override={"provider": provider})  # enforces the deployment's outbound-network policy
            except LLMError as exc:
                raise HTTPException(422, f"Not allowed in this deployment: {exc}")
        settings = dict(t.settings or {})
        settings["llm"] = {} if provider == "default" else {"provider": provider}
        t.settings = settings
    if body.require_mfa is not None:
        if body.require_mfa and not ctx.mfa:
            # Prevents an owner locking themselves (and everyone) out with a policy they cannot meet.
            raise HTTPException(422, "Turn on multi-factor authentication for your own account and sign in with it first")
        settings = dict(t.settings or {})
        settings["require_mfa"] = body.require_mfa
        t.settings = settings
        ctx.db.add(AuditLog(tenant_id=t.id, actor_type="user", actor_id=ctx.user.id, actor_label=ctx.user.email,
                            action="workspace.mfa_policy", object_type="tenant", object_id=t.id,
                            summary="Multi-factor authentication " + ("required" if body.require_mfa else "no longer required")))
    ctx.db.add(AuditLog(tenant_id=t.id, actor_type="user", actor_id=ctx.user.id, actor_label=ctx.user.email,
                        action="workspace.update", object_type="tenant", object_id=t.id, summary="Workspace settings updated"))
    ctx.db.commit()
    return workspace(ctx)


@router.get("/workspace/security")
def workspace_security(ctx: Ctx = Depends(require("users.manage"))):
    """Who has MFA on, for admins enforcing the policy."""
    rows = ctx.db.execute(select(Membership, User).join(User, User.id == Membership.user_id)
                          .where(Membership.tenant_id == ctx.tenant_id)).all()
    return {"require_mfa": bool((ctx.tenant.settings or {}).get("require_mfa")),
            "members": [{"email": u.email, "role": m.role, "mfa_enabled": bool(u.mfa_enabled), "sso": bool(u.sso_subject)}
                        for m, u in rows],
            "encryption": {"files": "AES-256-GCM, per-workspace key", "key_created": bool(ctx.tenant.data_key_enc)},
            "closure": (ctx.tenant.settings or {}).get("closure")}


class CloseIn(BaseModel):
    confirm_slug: str
    password: str = ""


@router.post("/workspace/close")
def close_workspace(body: CloseIn, ctx: Ctx = Depends(get_ctx)):
    """Owner-only. Starts the deletion grace period; the workspace becomes read-only and stays exportable."""
    from ..core.security import verify_password
    from ..services import lifecycle
    if not ctx.tenant or ctx.role != "owner" or ctx.via_consultant_grant:
        raise HTTPException(403, "Only a workspace owner can close the workspace")
    if (ctx.tenant.settings or {}).get("require_mfa") and not ctx.mfa:
        raise HTTPException(403, "MFA_REQUIRED: sign in with multi-factor authentication first")
    if ctx.tenant.status == "pending_deletion":
        raise HTTPException(409, "Already scheduled for deletion")
    if body.confirm_slug.strip() != ctx.tenant.slug:
        raise HTTPException(422, f"Type the workspace ID ({ctx.tenant.slug}) to confirm")
    if ctx.user.password_hash.startswith("scrypt$") and not verify_password(body.password, ctx.user.password_hash):
        raise HTTPException(400, "Password is incorrect")
    closure = lifecycle.close_workspace(ctx.db, ctx.tenant, ctx.user.email)
    ctx.db.commit()
    return {"status": ctx.tenant.status, "closure": closure}


@router.post("/workspace/reopen")
def reopen_workspace(ctx: Ctx = Depends(get_ctx)):
    from ..services import lifecycle
    if not ctx.tenant or ctx.role != "owner" or ctx.via_consultant_grant:
        raise HTTPException(403, "Only a workspace owner can reopen the workspace")
    if (ctx.tenant.settings or {}).get("require_mfa") and not ctx.mfa:
        raise HTTPException(403, "MFA_REQUIRED: sign in with multi-factor authentication first")
    if ctx.tenant.status != "pending_deletion":
        raise HTTPException(409, "Workspace is not scheduled for deletion")
    lifecycle.reopen_workspace(ctx.db, ctx.tenant, ctx.user.email)
    ctx.db.commit()
    return {"status": ctx.tenant.status}


@router.get("/export")
def full_export(ctx: Ctx = Depends(require("data.export"))):
    """Complete customer data export (exit / offboarding / backup). Always available, even when read-only."""
    repo = repo_for(ctx)
    db, tid = ctx.db, ctx.tenant_id

    def rows(model):
        return [{c.name: (getattr(r, c.name).isoformat() if hasattr(getattr(r, c.name), "isoformat") else getattr(r, c.name))
                 for c in model.__table__.columns} for r in db.scalars(select(model).where(model.tenant_id == tid))]

    payload = {
        "format": "ea-platform-export/1", "exported_at": now().isoformat(),
        "workspace": {"id": ctx.tenant.id, "name": ctx.tenant.name, "industry": ctx.tenant.industry},
        "entities": [entity_dict(e, False) for e in repo.find(include_inactive=True)],
        "relationships": [rel_dict(r) for r in repo.relationships(include_inactive=True)],
        "proposals": rows(ChangeProposal), "conversations": rows(Conversation), "messages": rows(Message),
        "snapshots": rows(Snapshot), "audit_log": rows(AuditLog), "documents": rows(Document), "usage": rows(UsageEvent),
        "invoices": rows(Invoice),
    }
    for d in payload["documents"]:
        d.pop("extracted_text", None)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("export.json", json.dumps(payload, default=str, indent=1))
        from ..core import crypto
        for d in db.scalars(select(Document).where(Document.tenant_id == tid)):
            p = Path(d.storage_path)
            if p.exists():  # files are encrypted at rest; the export contains the originals
                z.writestr(f"documents/{d.id}_{d.filename}", crypto.decrypt_file_bytes(db, ctx.tenant, p.read_bytes(), p.name))
    repo.audit("data.export", "tenant", tid, "Full data export downloaded")
    db.commit()
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{ctx.tenant.slug}-export.zip"'})


# ------------------------------------------------------------------ billing (customer view)

def _require_billing():
    if not get_settings().features["billing"]:
        raise HTTPException(404, "Billing is not used in this deployment")


@router.get("/billing")
def billing(ctx: Ctx = Depends(require("billing.read"))):
    _require_billing()
    sub = platform.active_subscription(ctx.db, ctx.tenant_id)
    usage = ctx.db.execute(select(func.date(UsageEvent.created_at), func.sum(UsageEvent.credits), func.count())
                           .where(UsageEvent.tenant_id == ctx.tenant_id).group_by(func.date(UsageEvent.created_at))
                           .order_by(func.date(UsageEvent.created_at))).all()
    by_kind = ctx.db.execute(select(UsageEvent.kind, func.sum(UsageEvent.credits), func.count())
                             .where(UsageEvent.tenant_id == ctx.tenant_id).group_by(UsageEvent.kind)).all()
    invoices = ctx.db.scalars(select(Invoice).where(Invoice.tenant_id == ctx.tenant_id).order_by(Invoice.created_at.desc()))
    ledger = ctx.db.scalars(select(CreditLedger).where(CreditLedger.tenant_id == ctx.tenant_id).order_by(CreditLedger.created_at.desc()).limit(50))
    return {
        "subscription": {"plan": sub.plan.name, "plan_code": sub.plan.code, "status": sub.status, "auto_renew": sub.auto_renew,
                         "current_period_end": sub.current_period_end.isoformat(), "max_users": sub.plan.max_users} if sub else None,
        "credit_balance": platform.balance(ctx.db, ctx.tenant_id),
        "usage_by_day": [{"date": str(d), "credits": int(c or 0), "events": n} for d, c, n in usage],
        "usage_by_kind": [{"kind": k, "credits": int(c or 0), "events": n} for k, c, n in by_kind],
        "invoices": [{"id": i.id, "number": i.number, "description": i.description, "amount": i.amount_cents / 100, "currency": i.currency,
                      "status": i.status, "created_at": i.created_at.isoformat()} for i in invoices],
        "ledger": [{"delta": l.delta, "kind": l.kind, "reference": l.reference, "created_at": l.created_at.isoformat()} for l in ledger],
        "plans": [{"code": p.code, "name": p.name, "billing_model": p.billing_model, "price": p.price_cents / 100, "currency": p.currency,
                   "included_credits": p.included_credits, "max_users": p.max_users, "features": p.features}
                  for p in ctx.db.scalars(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_cents))],
        "payment_note": "Invoices are settled by bank transfer or the configured payment provider; credits from packs are added when the invoice is paid.",
    }


class PlanIn(BaseModel):
    plan_code: str


@router.post("/billing/subscription")
def change_subscription(body: PlanIn, ctx: Ctx = Depends(require("billing.manage"))):
    _require_billing()
    try:
        platform.change_plan(ctx.db, ctx.tenant, body.plan_code, ctx.user)
    except platform.BillingError as exc:
        raise HTTPException(422, str(exc))
    ctx.db.commit()
    return billing(ctx)


class RenewIn(BaseModel):
    auto_renew: bool


@router.post("/billing/auto-renew")
def auto_renew(body: RenewIn, ctx: Ctx = Depends(require("billing.manage"))):
    _require_billing()
    sub = platform.active_subscription(ctx.db, ctx.tenant_id)
    if not sub:
        raise HTTPException(404, "No subscription")
    sub.auto_renew = body.auto_renew
    ctx.db.commit()
    return {"auto_renew": sub.auto_renew}


class CreditsIn(BaseModel):
    pack_code: str


@router.post("/billing/credits")
def buy_credits(body: CreditsIn, ctx: Ctx = Depends(require("billing.manage"))):
    _require_billing()
    try:
        inv = platform.purchase_credits(ctx.db, ctx.tenant, body.pack_code, ctx.user)
    except platform.BillingError as exc:
        raise HTTPException(422, str(exc))
    ctx.db.commit()
    return {"invoice": inv.number, "status": inv.status, "amount": inv.amount_cents / 100}


# ------------------------------------------------------------------ licence (dedicated)

@router.get("/license")
def license_info(ctx: Ctx = Depends(get_ctx)):
    return platform.license_status(ctx.db)


@router.post("/license")
def upload_license(blob: dict, ctx: Ctx = Depends(require("workspace.manage"))):
    if not get_settings().is_dedicated:
        raise HTTPException(404, "Licences apply to dedicated deployments")
    try:
        platform.install_license(ctx.db, blob)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    ctx.db.commit()
    return platform.license_status(ctx.db)
