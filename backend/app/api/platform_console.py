"""Platform operator console (SaaS) and partner module.

Operators manage tenants, subscriptions, usage and health. They do NOT browse
customer architecture data from here; access to a workspace requires an
explicit consultant grant from the customer. Partners see commercial data for
their associated customers only.
"""
from __future__ import annotations

import secrets
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from ..core.config import get_settings
from ..core.db import set_tenant_context
from ..core.deps import Ctx, get_ctx, require_platform_admin
from ..core.models import (
    AuditLog, CreditLedger, Entity, Invoice, Membership, Partner, PartnerCustomer, PartnerUser, Plan, Subscription,
    Tenant, UsageEvent, User,
)
from ..core.security import hash_password
from ..services import platform

router = APIRouter(prefix="/api/platform", tags=["platform"])
partners = APIRouter(prefix="/api/partners", tags=["partners"])
STARTED = time.time()


@router.get("/overview")
def overview(ctx: Ctx = Depends(require_platform_admin)):
    db = ctx.db
    tenants = list(db.scalars(select(Tenant)))
    subs = list(db.scalars(select(Subscription)))
    usage = db.execute(select(UsageEvent.tenant_id, func.sum(UsageEvent.credits), func.sum(UsageEvent.input_tokens + UsageEvent.output_tokens), func.count())
                       .group_by(UsageEvent.tenant_id)).all()
    usage_map = {t: {"credits": int(c or 0), "tokens": int(tok or 0), "events": n} for t, c, tok, n in usage}
    entity_counts = dict(db.execute(select(Entity.tenant_id, func.count()).group_by(Entity.tenant_id)).all())
    member_counts = dict(db.execute(select(Membership.tenant_id, func.count()).group_by(Membership.tenant_id)).all())
    revenue = db.scalar(select(func.coalesce(func.sum(Invoice.amount_cents), 0)).where(Invoice.status == "paid")) or 0
    outstanding = db.scalar(select(func.coalesce(func.sum(Invoice.amount_cents), 0)).where(Invoice.status == "open")) or 0
    sub_by_tenant = {s.tenant_id: s for s in subs}
    return {
        "tenants": [{"id": t.id, "name": t.name, "slug": t.slug, "status": t.status, "industry": t.industry,
                     "created_at": t.created_at.isoformat(), "users": member_counts.get(t.id, 0),
                     "records": entity_counts.get(t.id, 0),
                     "plan": sub_by_tenant[t.id].plan.name if t.id in sub_by_tenant else None,
                     "subscription_status": sub_by_tenant[t.id].status if t.id in sub_by_tenant else None,
                     "renews_at": sub_by_tenant[t.id].current_period_end.isoformat() if t.id in sub_by_tenant else None,
                     "credit_balance": platform.balance(db, t.id), "usage": usage_map.get(t.id, {})} for t in tenants],
        "totals": {"tenants": len(tenants), "active": sum(1 for t in tenants if t.status == "active"),
                   "users": db.scalar(select(func.count()).select_from(User)),
                   "revenue": revenue / 100, "outstanding": outstanding / 100,
                   "credits_consumed": sum(u["credits"] for u in usage_map.values()),
                   "tokens": sum(u["tokens"] for u in usage_map.values())},
    }


class TenantStatusIn(BaseModel):
    status: str


@router.post("/tenants/{tenant_id}/status")
def tenant_status(tenant_id: str, body: TenantStatusIn, ctx: Ctx = Depends(require_platform_admin)):
    if body.status not in ("active", "suspended", "read_only", "closed"):
        raise HTTPException(422, "Invalid status")
    t = ctx.db.get(Tenant, tenant_id)
    if not t:
        raise HTTPException(404, "Not found")
    if t.status == "pending_deletion":
        raise HTTPException(409, "The customer closed this workspace; only its owner can reopen it before deletion")
    t.status = body.status
    ctx.db.add(AuditLog(tenant_id=t.id, actor_type="user", actor_id=ctx.user.id, actor_label=f"Platform operator {ctx.user.email}",
                        action="tenant.status", object_type="tenant", object_id=t.id, summary=f"Status → {body.status}"))
    ctx.db.commit()
    return {"ok": True}


class CreditAdjustIn(BaseModel):
    delta: int
    reason: str = Field(min_length=3, max_length=200)


@router.post("/tenants/{tenant_id}/credits")
def adjust_credits(tenant_id: str, body: CreditAdjustIn, ctx: Ctx = Depends(require_platform_admin)):
    if not ctx.db.get(Tenant, tenant_id):
        raise HTTPException(404, "Not found")
    ctx.db.add(CreditLedger(tenant_id=tenant_id, delta=body.delta, kind="adjustment", reference=body.reason))
    ctx.db.add(AuditLog(tenant_id=tenant_id, actor_type="user", actor_id=ctx.user.id, actor_label=f"Platform operator {ctx.user.email}",
                        action="credits.adjust", object_type="tenant", object_id=tenant_id, summary=f"{body.delta:+d} credits: {body.reason}"))
    ctx.db.commit()
    return {"balance": platform.balance(ctx.db, tenant_id)}


class PlanAssignIn(BaseModel):
    plan_code: str


@router.post("/tenants/{tenant_id}/plan")
def assign_plan(tenant_id: str, body: PlanAssignIn, ctx: Ctx = Depends(require_platform_admin)):
    t = ctx.db.get(Tenant, tenant_id)
    if not t:
        raise HTTPException(404, "Not found")
    try:
        platform.change_plan(ctx.db, t, body.plan_code, ctx.user)
    except platform.BillingError as exc:
        raise HTTPException(422, str(exc))
    ctx.db.commit()
    return {"ok": True}


@router.get("/invoices")
def invoices(ctx: Ctx = Depends(require_platform_admin)):
    names = {t.id: t.name for t in ctx.db.scalars(select(Tenant))}
    return [{"id": i.id, "number": i.number, "tenant": names.get(i.tenant_id), "tenant_id": i.tenant_id, "description": i.description,
             "amount": i.amount_cents / 100, "currency": i.currency, "status": i.status, "created_at": i.created_at.isoformat()}
            for i in ctx.db.scalars(select(Invoice).order_by(Invoice.created_at.desc()).limit(500))]


@router.post("/invoices/{invoice_id}/paid")
def invoice_paid(invoice_id: str, ctx: Ctx = Depends(require_platform_admin)):
    inv = ctx.db.get(Invoice, invoice_id)
    if not inv:
        raise HTTPException(404, "Not found")
    platform.mark_invoice_paid(ctx.db, inv, f"Platform operator {ctx.user.email}")
    ctx.db.commit()
    return {"ok": True}


@router.post("/renewals/run")
def renewals(ctx: Ctx = Depends(require_platform_admin)):
    return platform.run_renewals(ctx.db)


@router.get("/plans")
def plans(ctx: Ctx = Depends(require_platform_admin)):
    return [{"id": p.id, "code": p.code, "name": p.name, "billing_model": p.billing_model, "price": p.price_cents / 100,
             "included_credits": p.included_credits, "max_users": p.max_users, "features": p.features, "is_active": p.is_active}
            for p in ctx.db.scalars(select(Plan).order_by(Plan.price_cents))]


class PlanPatch(BaseModel):
    name: str | None = None
    price: float | None = None
    included_credits: int | None = None
    max_users: int | None = None
    is_active: bool | None = None


@router.patch("/plans/{code}")
def patch_plan(code: str, body: PlanPatch, ctx: Ctx = Depends(require_platform_admin)):
    p = ctx.db.scalar(select(Plan).where(Plan.code == code))
    if not p:
        raise HTTPException(404, "Not found")
    if body.name is not None:
        p.name = body.name
    if body.price is not None:
        p.price_cents = int(round(body.price * 100))
    for f in ("included_credits", "max_users", "is_active"):
        v = getattr(body, f)
        if v is not None:
            setattr(p, f, v)
    ctx.db.commit()
    return {"ok": True}


@router.get("/health")
def health(ctx: Ctx = Depends(require_platform_admin)):
    s = get_settings()
    db_ok = True
    try:
        ctx.db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    from ..agents.llm import LLMError, get_provider
    try:
        prov = get_provider()
        llm = {"provider": prov.name, "model": getattr(prov, "model", ""), "configured": prov.available or prov.name == "none"}
    except LLMError as exc:
        llm = {"provider": s.llm_provider, "error": str(exc)}
    return {"database": "ok" if db_ok else "error", "uptime_seconds": int(time.time() - STARTED), "llm": llm,
            "profile": s.deployment_profile, "environment": s.environment, "storage": str(s.storage_dir)}


class ConsultantIn(BaseModel):
    email: str
    full_name: str
    is_consultant: bool = True


@router.post("/consultants")
def register_consultant(body: ConsultantIn, ctx: Ctx = Depends(require_platform_admin)):
    """Mark (or create) an internal expert consultant. Workspace access still requires a customer grant."""
    email = body.email.strip().lower()
    u = ctx.db.scalar(select(User).where(User.email == email))
    temp = None
    if not u:
        temp = secrets.token_urlsafe(9) + "A1"
        u = User(email=email, full_name=body.full_name, password_hash=hash_password(temp))
        ctx.db.add(u)
    u.is_consultant = body.is_consultant
    ctx.db.commit()
    return {"user_id": u.id, "temporary_password": temp}


# ------------------------------------------------------------------ partners

class PartnerIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    kind: str = "consulting"
    region: str = ""


@partners.post("/register")
def partner_register(body: PartnerIn, ctx: Ctx = Depends(get_ctx)):
    if not get_settings().features["partners"]:
        raise HTTPException(404, "Not available")
    if body.kind not in ("consulting", "reseller", "independent", "advisory"):
        raise HTTPException(422, "Invalid partner type")
    set_tenant_context(ctx.db, None, bypass=True)
    if ctx.db.scalar(select(PartnerUser).where(PartnerUser.user_id == ctx.user.id)):
        raise HTTPException(409, "You already belong to a partner organisation")
    p = Partner(name=body.name, kind=body.kind, region=body.region, referral_code=secrets.token_hex(4).upper(), status="pending")
    ctx.db.add(p)
    ctx.db.flush()
    ctx.db.add(PartnerUser(partner_id=p.id, user_id=ctx.user.id, role="manager"))
    ctx.db.commit()
    return {"id": p.id, "status": p.status, "referral_code": p.referral_code}


def _partner(ctx: Ctx) -> Partner:
    set_tenant_context(ctx.db, None, bypass=True)
    pu = ctx.db.scalar(select(PartnerUser).where(PartnerUser.user_id == ctx.user.id))
    p = ctx.db.get(Partner, pu.partner_id) if pu else None
    if not p:
        raise HTTPException(404, "You are not a member of a partner organisation")
    return p


@partners.get("/me")
def partner_dashboard(ctx: Ctx = Depends(get_ctx)):
    """Commercial view only: subscriptions, usage totals, commissions. No architecture data."""
    p = _partner(ctx)
    db = ctx.db
    links = list(db.scalars(select(PartnerCustomer).where(PartnerCustomer.partner_id == p.id)))
    customers, commission_base = [], 0
    for l in links:
        t = db.get(Tenant, l.tenant_id)
        sub = platform.active_subscription(db, l.tenant_id)
        paid = db.scalar(select(func.coalesce(func.sum(Invoice.amount_cents), 0)).where(Invoice.tenant_id == l.tenant_id, Invoice.status == "paid")) or 0
        commission_base += paid
        customers.append({"tenant_id": t.id, "name": t.name, "status": t.status, "relationship": l.relationship_kind,
                          "plan": sub.plan.name if sub else None, "subscription_status": sub.status if sub else None,
                          "renews_at": sub.current_period_end.isoformat() if sub else None, "paid_revenue": paid / 100})
    return {"partner": {"id": p.id, "name": p.name, "kind": p.kind, "region": p.region, "status": p.status,
                        "referral_code": p.referral_code, "commission_pct": p.commission_pct, "discount_pct": p.discount_pct},
            "customers": customers, "commission_earned": round(commission_base / 100 * p.commission_pct / 100, 2)}


class ProvisionIn(BaseModel):
    organization: str = Field(min_length=2, max_length=200)
    owner_email: str
    owner_name: str
    plan_code: str = "starter_monthly"
    industry: str | None = None


@partners.post("/customers")
def partner_provision(body: ProvisionIn, ctx: Ctx = Depends(get_ctx)):
    p = _partner(ctx)
    if p.status != "active":
        raise HTTPException(403, "Partner account awaiting approval")
    db = ctx.db
    email = body.owner_email.strip().lower()
    owner = db.scalar(select(User).where(User.email == email))
    temp = None
    if not owner:
        temp = secrets.token_urlsafe(9) + "A1"
        owner = User(email=email, full_name=body.owner_name, password_hash=hash_password(temp))
        db.add(owner)
        db.flush()
    t = platform.provision_tenant(db, body.organization, owner, body.industry, plan_code="trial")
    try:
        platform.change_plan(db, t, body.plan_code, ctx.user, partner_id=p.id)
    except platform.BillingError as exc:
        db.rollback()
        raise HTTPException(422, str(exc))
    db.add(PartnerCustomer(partner_id=p.id, tenant_id=t.id, relationship_kind="resale"))
    db.commit()
    # the partner user is NOT added to the customer's workspace: architecture data stays with the customer
    return {"tenant_id": t.id, "owner_temporary_password": temp}


@router.get("/partners")
def list_partners(ctx: Ctx = Depends(require_platform_admin)):
    return [{"id": p.id, "name": p.name, "kind": p.kind, "region": p.region, "status": p.status, "referral_code": p.referral_code,
             "commission_pct": p.commission_pct, "discount_pct": p.discount_pct,
             "customers": ctx.db.scalar(select(func.count()).select_from(PartnerCustomer).where(PartnerCustomer.partner_id == p.id))}
            for p in ctx.db.scalars(select(Partner))]


class PartnerPatch(BaseModel):
    status: str | None = None
    commission_pct: float | None = None
    discount_pct: float | None = None


@router.patch("/partners/{partner_id}")
def patch_partner(partner_id: str, body: PartnerPatch, ctx: Ctx = Depends(require_platform_admin)):
    p = ctx.db.get(Partner, partner_id)
    if not p:
        raise HTTPException(404, "Not found")
    if body.status:
        if body.status not in ("pending", "active", "suspended"):
            raise HTTPException(422, "Invalid status")
        p.status = body.status
    if body.commission_pct is not None:
        p.commission_pct = max(0, min(60, body.commission_pct))
    if body.discount_pct is not None:
        p.discount_pct = max(0, min(50, body.discount_pct))
    ctx.db.commit()
    return {"ok": True}
