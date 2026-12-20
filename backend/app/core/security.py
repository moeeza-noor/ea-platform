"""Password hashing, tokens and the role/permission matrix."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone

import jwt

from .config import get_settings

_SCRYPT = dict(n=2**14, r=8, p=1, dklen=64)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def validate_password_strength(password: str) -> None:
    if len(password) < 10:
        raise ValueError("Password must be at least 10 characters")
    if password.lower() == password or not any(c.isdigit() for c in password):
        raise ValueError("Password must include an uppercase letter and a digit")


def create_access_token(user_id: str, tenant_id: str | None) -> str:
    s = get_settings()
    issued = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "tid": tenant_id,
        "iat": issued,
        "exp": issued + timedelta(minutes=s.access_token_minutes),
        "typ": "access",
    }
    return jwt.encode(payload, s.secret_key, algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])


# --------------------------------------------------------------------------- RBAC

ROLES = ["owner", "admin", "architect", "contributor", "viewer"]

PERMISSIONS: dict[str, set[str]] = {
    "repo.read": {"owner", "admin", "architect", "contributor", "viewer"},
    "repo.write": {"owner", "admin", "architect", "contributor"},
    "repo.approve": {"owner", "admin", "architect"},
    "repo.delete": {"owner", "admin", "architect"},
    "agent.chat": {"owner", "admin", "architect", "contributor"},
    "import.run": {"owner", "admin", "architect", "contributor"},
    "analysis.run": {"owner", "admin", "architect"},
    "roadmap.approve": {"owner", "admin"},
    "reports.export": {"owner", "admin", "architect", "contributor", "viewer"},
    "audit.read": {"owner", "admin", "architect"},
    "users.manage": {"owner", "admin"},
    "billing.read": {"owner", "admin"},
    "billing.manage": {"owner"},
    "consultants.manage": {"owner", "admin"},
    "workspace.manage": {"owner"},
    "data.export": {"owner", "admin"},
}


def role_has(role: str, permission: str) -> bool:
    return role in PERMISSIONS.get(permission, set())


def permissions_for(role: str) -> list[str]:
    return sorted(p for p, roles in PERMISSIONS.items() if role in roles)
