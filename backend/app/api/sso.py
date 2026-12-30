"""Single sign-on with OpenID Connect.

Flow: /start sets a short-lived signed cookie (state, nonce, PKCE verifier) and redirects to the identity
provider. /callback checks state, exchanges the code, verifies the ID token, maps the identity to an account and
redirects back to the app with a one-time hand-off token in the URL *fragment* (never sent to servers or logs).
The app redeems it once at /exchange for a normal session.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core import oidc
from ..core.config import get_settings
from ..core.db import get_db, set_tenant_context
from ..core.deps import limiter
from ..core.models import AuditLog, Membership, Tenant, UsedToken, User, now
from ..core.security import ROLES, create_purpose_token, decode_token
from .auth import _client_ip, session_payload

router = APIRouter(prefix="/api/auth/oidc", tags=["single sign-on"])
COOKIE = "ea_oidc"
COOKIE_PATH = "/api/auth/oidc"


def _enabled():
    if not get_settings().sso_enabled:
        raise HTTPException(404, "Single sign-on is not configured")


def _app_url(request: Request) -> str:
    s = get_settings()
    if s.public_url:
        return s.public_url
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    return f"{proto}://{request.headers.get('host', request.url.netloc)}"


def _fail(request: Request, message: str) -> RedirectResponse:
    r = RedirectResponse(f"{_app_url(request)}/#sso_error={quote(message)}", status_code=302)
    r.delete_cookie(COOKIE, path=COOKIE_PATH)
    return r


@router.get("/start")
def start(request: Request, tenant_id: str | None = None):
    _enabled()
    if not limiter.check(f"sso-start:{_client_ip(request)}", 30):
        raise HTTPException(429, "Too many attempts")
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    verifier, challenge = oidc.pkce_pair()
    try:
        url = oidc.authorization_url(state, nonce, challenge)
    except oidc.OIDCError as exc:
        return _fail(request, str(exc))
    cookie = create_purpose_token("oidc", "oidc_state", 10, state=state, nonce=nonce, pkce=verifier, tid=tenant_id)
    r = RedirectResponse(url, status_code=302)
    secure = _app_url(request).startswith("https://")
    r.set_cookie(COOKIE, cookie, max_age=600, httponly=True, secure=secure, samesite="lax", path=COOKIE_PATH)
    return r


def _identity(claims: dict, info: dict) -> tuple[str, str, str, bool]:
    merged = {**info, **claims}  # the signed ID token wins
    if info.get("sub") and info["sub"] != claims["sub"]:
        raise oidc.OIDCError("User info does not belong to the signed-in user")
    email = (merged.get("email") or merged.get("preferred_username") or "").strip().lower()
    if "@" not in email:
        raise oidc.OIDCError("The identity provider did not return an email address")
    verified = merged.get("email_verified")
    verified = verified is True or str(verified).lower() == "true"
    name = merged.get("name") or " ".join(x for x in (merged.get("given_name"), merged.get("family_name")) if x) or email.split("@")[0]
    return claims["sub"], email, name[:200], verified


def _account(db: Session, issuer: str, sub: str, email: str, name: str, verified: bool) -> User:
    s = get_settings()
    subject = f"{issuer}|{sub}"
    domain = email.rsplit("@", 1)[1]
    if s.oidc_allowed_domains and domain not in s.oidc_allowed_domains:
        raise oidc.OIDCError(f"Accounts from {domain} cannot sign in here")
    user = db.scalar(select(User).where(User.sso_subject == subject))
    if user:
        return user
    user = db.scalar(select(User).where(User.email == email))
    if user:
        # Linking an existing account by email needs a provider-verified address (else anyone could claim it).
        if not verified:
            raise oidc.OIDCError("Your email address is not verified by the identity provider, so it cannot be "
                                 "linked to an existing account")
        if user.sso_subject and user.sso_subject != subject:
            raise oidc.OIDCError("This account is linked to a different single sign-on identity")
        user.sso_subject = subject
        return user
    if not s.oidc_auto_provision:
        raise oidc.OIDCError("No account exists for this identity. Ask an administrator to add you.")
    user = User(email=email, full_name=name, password_hash="sso-only", sso_subject=subject)
    db.add(user)
    db.flush()
    if s.is_dedicated:
        # In a dedicated deployment the organisation is the customer: new staff join its workspace(s).
        set_tenant_context(db, None, bypass=True)
        tenants = list(db.scalars(select(Tenant).where(Tenant.status == "active")))
        role = s.oidc_default_role if s.oidc_default_role in ROLES and s.oidc_default_role != "owner" else "viewer"
        for t in tenants[:1] if len(tenants) == 1 else []:
            set_tenant_context(db, t.id)
            db.add(Membership(tenant_id=t.id, user_id=user.id, role=role))
            db.add(AuditLog(tenant_id=t.id, actor_type="system", actor_id=None, actor_label="sso",
                            action="member.add", object_type="user", object_id=user.id,
                            summary=f"{email} joined as {role} on first single sign-on"))
        set_tenant_context(db, None)
    return user


@router.get("/callback")
def callback(request: Request, code: str = "", state: str = "", error: str = "", error_description: str = "",
             db: Session = Depends(get_db)):
    _enabled()
    if error:
        return _fail(request, f"Sign-in was cancelled or refused: {error_description or error}"[:300])
    try:
        st = decode_token(request.cookies.get(COOKIE, ""), "oidc_state")
    except Exception:
        return _fail(request, "Sign-in session expired. Start again.")
    if not state or not secrets.compare_digest(state, st.get("state", "")):
        return _fail(request, "Sign-in state mismatch. Start again.")
    try:
        tokens = oidc.exchange_code(code, st["pkce"])
        claims = oidc.verify_id_token(tokens.get("id_token", ""), st["nonce"])
        sub, email, name, verified = _identity(claims, oidc.userinfo(tokens.get("access_token", "")))
        user = _account(db, get_settings().oidc_issuer, sub, email, name, verified)
        if not user.is_active:
            raise oidc.OIDCError("This account is disabled")
        db.commit()
    except IntegrityError:
        db.rollback()
        return _fail(request, "This identity is already linked to another account")
    except oidc.OIDCError as exc:
        db.rollback()
        return _fail(request, str(exc))
    handoff = create_purpose_token(user.id, "sso_handoff", 2, jti=secrets.token_urlsafe(24), tid=st.get("tid"),
                                   ver=user.token_version or 0)
    r = RedirectResponse(f"{_app_url(request)}/#sso={handoff}", status_code=302)
    r.delete_cookie(COOKIE, path=COOKIE_PATH)
    return r


class ExchangeIn(BaseModel):
    token: str


@router.post("/exchange")
def exchange(body: ExchangeIn, request: Request, db: Session = Depends(get_db)):
    _enabled()
    if not limiter.check(f"sso-exchange:{_client_ip(request)}", 30):
        raise HTTPException(429, "Too many attempts")
    try:
        claims = decode_token(body.token, "sso_handoff")
    except Exception:
        raise HTTPException(401, "Sign-in link expired. Start again.")
    user = db.get(User, claims["sub"])
    if not user or not user.is_active or claims.get("ver") != (user.token_version or 0):
        raise HTTPException(401, "Sign-in link expired. Start again.")
    db.query(UsedToken).filter(UsedToken.expires_at < now()).delete()
    db.add(UsedToken(jti=claims["jti"], expires_at=datetime.fromtimestamp(claims["exp"], timezone.utc)))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(401, "This sign-in link was already used")
    user.last_login_at = now()
    db.commit()
    tid = claims.get("tid")
    try:
        return session_payload(db, user, tid, mfa=get_settings().oidc_satisfies_mfa)
    except HTTPException:
        return session_payload(db, user, None, mfa=get_settings().oidc_satisfies_mfa)
