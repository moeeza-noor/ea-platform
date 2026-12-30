"""Tenant provisioning, subscriptions, credits, invoices and dedicated-deployment licensing."""
from __future__ import annotations

import base64
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import set_tenant_context
from ..core.models import (
    AuditLog, CreditLedger, Invoice, License, Membership, Plan, Subscription, Tenant, UsageEvent, User, now,
)

# Product catalog configuration (operators can edit plans in the platform console).
DEFAULT_PLANS = [
    {"code": "trial", "name": "Trial", "billing_model": "monthly", "price_cents": 0, "included_credits": 200, "max_users": 3,
     "features": {"reports": True, "analysis": True, "consultant_reviews": False, "trial_days": 14}},
    {"code": "payg", "name": "Pay as you go", "billing_model": "payg", "price_cents": 0, "included_credits": 0, "max_users": 5,
     "features": {"reports": True, "analysis": True}},
    {"code": "starter_monthly", "name": "Starter (monthly)", "billing_model": "monthly", "price_cents": 9900, "included_credits": 600, "max_users": 5,
     "features": {"reports": True, "analysis": True}},
    {"code": "professional_monthly", "name": "Professional (monthly)", "billing_model": "monthly", "price_cents": 39900, "included_credits": 3000, "max_users": 25,
     "features": {"reports": True, "analysis": True, "consultant_reviews": True}},
    {"code": "professional_annual", "name": "Professional (annual)", "billing_model": "annual", "price_cents": 399000, "included_credits": 40000, "max_users": 25,
     "features": {"reports": True, "analysis": True, "consultant_reviews": True}},
    {"code": "enterprise_annual", "name": "Enterprise (annual)", "billing_model": "annual", "price_cents": 1200000, "included_credits": 150000, "max_users": 500,
     "features": {"reports": True, "analysis": True, "consultant_reviews": True, "sso": True}},
    {"code": "credits_1000", "name": "1,000 AI credits", "billing_model": "credit_pack", "price_cents": 4900, "included_credits": 1000, "max_users": 0, "features": {}},
    {"code": "credits_5000", "name": "5,000 AI credits", "billing_model": "credit_pack", "price_cents": 19900, "included_credits": 5000, "max_users": 0, "features": {}},
    {"code": "expert_review", "name": "Expert architecture review (consultant day)", "billing_model": "credit_pack", "price_cents": 120000, "included_credits": 0, "max_users": 0,
     "features": {"premium_service": True}},
]


class BillingError(ValueError):
    pass


def seed_plans(db: Session) -> None:
    for p in DEFAULT_PLANS:
        if not db.scalar(select(Plan).where(Plan.code == p["code"])):
            db.add(Plan(**p))
    db.commit()


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "workspace"
    return s


def provision_tenant(db: Session, name: str, owner: User, industry: str | None = None, plan_code: str = "trial") -> Tenant:
    s = get_settings()
    base = slugify(name)
    slug, i = base, 1
    set_tenant_context(db, None, bypass=True)
    while db.scalar(select(Tenant).where(Tenant.slug == slug)):
        i += 1
        slug = f"{base}-{i}"
    t = Tenant(name=name.strip()[:200], slug=slug, industry=industry, deployment_profile=s.deployment_profile)
    db.add(t)
    db.flush()
    from ..core import crypto
    crypto.tenant_key(db, t)  # the workspace's data key exists from the start
    set_tenant_context(db, t.id)
    db.add(Membership(tenant_id=t.id, user_id=owner.id, role="owner"))
    if s.is_saas:
        plan = db.scalar(select(Plan).where(Plan.code == plan_code))
        if plan:
            days = (plan.features or {}).get("trial_days", 30)
            db.add(Subscription(tenant_id=t.id, plan_id=plan.id, status="trialing" if plan.code == "trial" else "active",
                                current_period_end=now() + timedelta(days=days)))
            grant = s.trial_credits if plan.code == "trial" else plan.included_credits
            if grant:
                db.add(CreditLedger(tenant_id=t.id, delta=grant, kind="grant", reference=f"plan:{plan.code}"))
    db.add(AuditLog(tenant_id=t.id, actor_type="user", actor_id=owner.id, actor_label=owner.email, action="tenant.create",
                    object_type="tenant", object_id=t.id, summary=f"Workspace '{t.name}' created"))
    db.flush()
    return t


def balance(db: Session, tenant_id: str) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(CreditLedger.delta), 0)).where(CreditLedger.tenant_id == tenant_id)) or 0)


def active_subscription(db: Session, tenant_id: str) -> Subscription | None:
    return db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id).order_by(Subscription.created_at.desc()))


def ensure_credits(db: Session, tenant: Tenant, needed: int) -> None:
    if not get_settings().is_saas or needed <= 0:
        return
    sub = active_subscription(db, tenant.id)
    if sub and _aware(sub.current_period_end) < now() and not sub.auto_renew:
        raise BillingError("Your subscription has expired. Renew it to continue using the Architecture Agent; your data remains accessible.")
    if balance(db, tenant.id) < needed:
        raise BillingError("Your AI credit balance is exhausted. Purchase credits or upgrade your plan to continue.")


def record_usage(db: Session, tenant: Tenant, user_id: str | None, kind: str, credits: int, provider: str = "none",
                 model: str = "", input_tokens: int = 0, output_tokens: int = 0) -> None:
    db.add(UsageEvent(tenant_id=tenant.id, user_id=user_id, kind=kind, provider=provider, model=model,
                      input_tokens=input_tokens, output_tokens=output_tokens,
                      credits=credits if get_settings().is_saas else 0))
    if get_settings().is_saas and credits:
        db.add(CreditLedger(tenant_id=tenant.id, delta=-credits, kind="consumption", reference=kind))


def _invoice_number(db: Session) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m")
    return f"INV-{stamp}-{secrets.token_hex(3).upper()}"


def create_invoice(db: Session, tenant_id: str, description: str, amount_cents: int, period=None, status="open") -> Invoice:
    inv = Invoice(tenant_id=tenant_id, number=_invoice_number(db), description=description, amount_cents=amount_cents,
                  status=status if amount_cents else "paid", period_start=period[0] if period else None,
                  period_end=period[1] if period else None, paid_at=None if amount_cents else now())
    db.add(inv)
    db.flush()
    return inv


def change_plan(db: Session, tenant: Tenant, plan_code: str, actor: User, partner_id: str | None = None) -> Subscription:
    plan = db.scalar(select(Plan).where(Plan.code == plan_code, Plan.is_active.is_(True)))
    if not plan or plan.billing_model == "credit_pack":
        raise BillingError("Unknown subscription plan")
    start = now()
    end = start + (timedelta(days=365) if plan.billing_model == "annual" else timedelta(days=30))
    sub = active_subscription(db, tenant.id)
    if sub:
        sub.plan_id, sub.status, sub.current_period_start, sub.current_period_end = plan.id, "active", start, end
        if partner_id:
            sub.partner_id = partner_id
    else:
        sub = Subscription(tenant_id=tenant.id, plan_id=plan.id, status="active", current_period_start=start,
                           current_period_end=end, partner_id=partner_id)
        db.add(sub)
    price = plan.price_cents
    if partner_id:
        from ..core.models import Partner
        partner = db.get(Partner, partner_id)
        if partner and partner.discount_pct:
            price = int(price * (1 - partner.discount_pct / 100))
    create_invoice(db, tenant.id, f"{plan.name} subscription", price, (start, end))
    if plan.included_credits:
        db.add(CreditLedger(tenant_id=tenant.id, delta=plan.included_credits, kind="grant", reference=f"plan:{plan.code}"))
    if tenant.status == "read_only":
        tenant.status = "active"
    db.add(AuditLog(tenant_id=tenant.id, actor_type="user", actor_id=actor.id, actor_label=actor.email, action="subscription.change",
                    object_type="subscription", object_id=sub.id, summary=f"Plan changed to {plan.name}"))
    db.flush()
    return sub


def purchase_credits(db: Session, tenant: Tenant, pack_code: str, actor: User) -> Invoice:
    plan = db.scalar(select(Plan).where(Plan.code == pack_code, Plan.billing_model == "credit_pack", Plan.is_active.is_(True)))
    if not plan or not plan.included_credits:
        raise BillingError("Unknown credit package")
    inv = create_invoice(db, tenant.id, plan.name, plan.price_cents)
    # credits are granted when the invoice is paid (payment webhook or operator confirmation)
    db.add(AuditLog(tenant_id=tenant.id, actor_type="user", actor_id=actor.id, actor_label=actor.email, action="credits.purchase",
                    object_type="invoice", object_id=inv.id, summary=f"Ordered {plan.name} ({inv.number})"))
    db.flush()
    return inv


def mark_invoice_paid(db: Session, invoice: Invoice, actor_label: str) -> Invoice:
    if invoice.status == "paid":
        return invoice
    invoice.status, invoice.paid_at = "paid", now()
    pack = db.scalar(select(Plan).where(Plan.name == invoice.description, Plan.billing_model == "credit_pack"))
    if pack and pack.included_credits:
        db.add(CreditLedger(tenant_id=invoice.tenant_id, delta=pack.included_credits, kind="purchase", reference=invoice.number))
    sub = active_subscription(db, invoice.tenant_id)
    if sub and sub.status == "past_due":
        sub.status = "active"
    db.add(AuditLog(tenant_id=invoice.tenant_id, actor_type="system", actor_label=actor_label, action="invoice.paid",
                    object_type="invoice", object_id=invoice.id, summary=f"Invoice {invoice.number} marked paid"))
    db.flush()
    return invoice


def run_renewals(db: Session) -> dict:
    """Renew due subscriptions; expire those without auto-renew (workspace becomes read-only, data stays exportable)."""
    set_tenant_context(db, None, bypass=True)
    renewed = expired = 0
    for sub in db.scalars(select(Subscription)):
        if _aware(sub.current_period_end) > now():
            continue
        tenant = db.get(Tenant, sub.tenant_id)
        plan = db.get(Plan, sub.plan_id)
        if sub.auto_renew and plan and plan.code not in ("trial",):
            start = _aware(sub.current_period_end)
            sub.current_period_start = start
            sub.current_period_end = start + (timedelta(days=365) if plan.billing_model == "annual" else timedelta(days=30))
            create_invoice(db, sub.tenant_id, f"{plan.name} renewal", plan.price_cents, (start, sub.current_period_end))
            if plan.included_credits:
                db.add(CreditLedger(tenant_id=sub.tenant_id, delta=plan.included_credits, kind="renewal", reference=f"plan:{plan.code}"))
            renewed += 1
        else:
            sub.status = "expired"
            if tenant and tenant.status == "active":
                tenant.status = "read_only"
            expired += 1
    db.commit()
    return {"renewed": renewed, "expired": expired}


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ============================================================================ licensing (dedicated)

def canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def verify_license_blob(blob: dict, public_key_b64: str) -> dict:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        payload, signature = blob["payload"], base64.b64decode(blob["signature"])
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64))
        key.verify(signature, canonical(payload))
    except (KeyError, ValueError, InvalidSignature) as exc:
        raise ValueError(f"Invalid licence: {exc.__class__.__name__}")
    return payload


def license_status(db: Session) -> dict:
    s = get_settings()
    if not s.is_dedicated:
        return {"mode": "saas"}
    lic = db.scalar(select(License).order_by(License.installed_at.desc()))
    if not lic:
        return {"mode": "evaluation", "valid": False, "message": "No licence installed — running in evaluation mode."}
    expires = _aware(lic.expires_at)
    return {"mode": "licensed", "valid": expires > now(), "customer": lic.customer, "expires_at": expires.isoformat(),
            "features": lic.payload.get("features", {}), "max_users": lic.payload.get("max_users"),
            "days_remaining": max(0, (expires - now()).days)}


def install_license(db: Session, blob: dict) -> License:
    s = get_settings()
    if not s.license_public_key:
        raise ValueError("LICENSE_PUBLIC_KEY is not configured")
    payload = verify_license_blob(blob, s.license_public_key)
    expires = datetime.fromisoformat(payload["expires_at"].replace("Z", "+00:00"))
    lic = License(customer=payload.get("customer", ""), payload=payload, signature=blob["signature"], expires_at=expires)
    db.add(lic)
    db.flush()
    enforce_license(db)
    return lic


def load_license_file(db: Session) -> None:
    s = get_settings()
    if not s.is_dedicated or not s.license_file:
        return
    path = Path(s.license_file)
    if path.exists():
        try:
            blob = json.loads(path.read_text())
            existing = db.scalar(select(License).where(License.signature == blob.get("signature")))
            if not existing:
                install_license(db, blob)
                db.commit()
        except (ValueError, KeyError, json.JSONDecodeError):
            pass
    enforce_license(db)
    db.commit()


def enforce_license(db: Session) -> None:
    """Expired licence → read-only workspaces. Export, backup and reports always remain available."""
    st = license_status(db)
    if st.get("mode") != "licensed":
        return
    set_tenant_context(db, None, bypass=True)
    for t in db.scalars(select(Tenant)):
        if not st["valid"] and t.status == "active":
            t.status = "read_only"
        elif st["valid"] and t.status == "read_only":
            t.status = "active"
